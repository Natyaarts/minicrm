import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import api from '../api/axios';
import { Phone, Mail, FileText, Calendar, Settings, Plus, X, Trash2, UserCircle } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

// Cards loaded per column per request (backend default 50, max 100)
const BOARD_PAGE_SIZE = 50;
const FILTER_DEBOUNCE_MS = 500;
const UNRESOLVED_KEY = 'unresolved';
const EMPTY_COLUMN = { count: 0, cards: [] };
const EMPTY_BOARD = { stages: {}, unresolved: EMPTY_COLUMN };

const isCanceled = (err) => err?.code === 'ERR_CANCELED' || err?.name === 'CanceledError';

// Cards come back newest first (-id), as in the leads list
const insertByIdDesc = (cards, card) => {
    const index = cards.findIndex(c => c.id < card.id);
    return index === -1 ? [...cards, card] : [...cards.slice(0, index), card, ...cards.slice(index)];
};

const KanbanBoard = ({
    program,
    subProgram,
    course,
    campaignId,
    stageFilter,
    assigneeFilter,
    contactedFilter,
    isTrashView,
    startDate,
    endDate,
    searchTerm,
    hideConverted,
    salesSection,
}) => {
    const { user: authUser } = useAuth();
    const [stages, setStages] = useState([]);
    const [board, setBoard] = useState(EMPTY_BOARD);
    const [loading, setLoading] = useState(true);
    const [loadingMore, setLoadingMore] = useState({});

    // Latest board request: older responses are ignored and older requests aborted
    const requestRef = useRef({ id: 0, controller: null });
    const hasLoadedRef = useRef(false);

    // Settings Modal State
    const [isSettingsOpen, setIsSettingsOpen] = useState(false);
    const [newStageName, setNewStageName] = useState('');
    const [newStageColor, setNewStageColor] = useState('#e2e8f0');
    const [isSaving, setIsSaving] = useState(false);

    useEffect(() => {
        // First load is immediate; later filter/search changes are debounced
        if (!hasLoadedRef.current) {
            hasLoadedRef.current = true;
            fetchStagesAndLeads();
            return undefined;
        }
        const timer = setTimeout(() => fetchStagesAndLeads(), FILTER_DEBOUNCE_MS);
        return () => clearTimeout(timer);
    }, [
        program,
        subProgram,
        course,
        campaignId,
        stageFilter,
        assigneeFilter,
        contactedFilter,
        isTrashView,
        startDate,
        endDate,
        searchTerm,
        hideConverted,
        salesSection,
    ]);

    // Abort whatever is in flight when the board unmounts
    useEffect(() => () => requestRef.current.controller?.abort(), []);

    const buildFilterParams = () => {
        const params = new URLSearchParams({
            is_active: (!isTrashView).toString(),
        });
        if (program) params.append('program', program);
        if (subProgram) params.append('sub_program', subProgram);
        if (course) params.append('course', course);
        if (campaignId) params.append('campaign_id', campaignId);
        if (stageFilter) params.append('lead_status', stageFilter);
        if (assigneeFilter && stageFilter !== 'DUPLICATE') params.append('assigned_to', assigneeFilter);
        if (contactedFilter) params.append('contacted', contactedFilter);
        if (searchTerm) params.append('search', searchTerm);
        if (hideConverted && !stageFilter) params.append('hide_converted', 'true');
        if (salesSection && salesSection !== 'ALL') params.append('sales_section', salesSection);
        if (startDate) params.append('start_date', startDate);
        if (endDate) params.append('end_date', endDate);
        params.append('limit', String(BOARD_PAGE_SIZE));
        return params;
    };

    const startBoardRequest = () => {
        requestRef.current.controller?.abort();
        const controller = new AbortController();
        requestRef.current = { id: requestRef.current.id + 1, controller };
        return { id: requestRef.current.id, signal: controller.signal };
    };

    const isCurrentRequest = (id) => requestRef.current.id === id;

    const normalizeBoard = (data) => ({
        stages: data?.stages || {},
        unresolved: data?.unresolved || EMPTY_COLUMN,
    });

    const fetchStagesAndLeads = async () => {
        const { id, signal } = startBoardRequest();
        setLoading(true);
        try {
            const [stageRes, boardRes] = await Promise.all([
                api.get('crm/stages/', { signal }).catch((err) => {
                    if (isCanceled(err)) throw err;
                    return { data: [] };
                }),
                api.get(`students/board/?${buildFilterParams().toString()}`, { signal }),
            ]);
            if (!isCurrentRequest(id)) return;

            let stageData = stageRes.data.results || stageRes.data;

            if (!Array.isArray(stageData) || stageData.length === 0) {
                stageData = [
                    { id: 'NEW', name: 'New Lead', color: '#e2e8f0' },
                    { id: 'FOLLOW_UP', name: 'Follow-up', color: '#fef08a' },
                    { id: 'PAYMENT_PENDING', name: 'Payment Pending', color: '#fed7aa' },
                    { id: 'CONVERTED', name: 'Converted', color: '#bbf7d0' },
                    { id: 'DROPPED', name: 'Dropped', color: '#fecaca' },
                ];
            } else {
                stageData = stageData.sort((a, b) => a.order - b.order);
            }
            setStages(stageData);
            setBoard(normalizeBoard(boardRes.data));
            setLoadingMore({});
        } catch (err) {
            if (isCanceled(err) || !isCurrentRequest(id)) return;
            console.error("Failed to fetch Kanban data", err);
        } finally {
            if (isCurrentRequest(id)) setLoading(false);
        }
    };

    // Background refresh after a drag: update counts and the first page of each
    // column, keeping cards already loaded with "Load more".
    const refreshBoardQuietly = async () => {
        const { id, signal } = startBoardRequest();
        try {
            const res = await api.get(`students/board/?${buildFilterParams().toString()}`, { signal });
            if (!isCurrentRequest(id)) return;
            const fresh = normalizeBoard(res.data);
            setBoard(prev => {
                const merge = (freshColumn, prevColumn) => {
                    const freshCards = freshColumn.cards || [];
                    const prevCards = prevColumn?.cards || [];
                    if (freshCards.length < BOARD_PAGE_SIZE || prevCards.length <= freshCards.length) {
                        return freshColumn;
                    }
                    const freshIds = new Set(freshCards.map(c => c.id));
                    const lastFreshId = freshCards[freshCards.length - 1].id;
                    const extra = prevCards.filter(c => !freshIds.has(c.id) && c.id < lastFreshId);
                    return { ...freshColumn, cards: [...freshCards, ...extra] };
                };
                const mergedStages = {};
                Object.keys(fresh.stages).forEach(key => {
                    mergedStages[key] = merge(fresh.stages[key], prev.stages[key]);
                });
                return { stages: mergedStages, unresolved: merge(fresh.unresolved, prev.unresolved) };
            });
            setLoadingMore({});
        } catch (err) {
            if (isCanceled(err) || !isCurrentRequest(id)) return;
            console.error("Failed to refresh Kanban data", err);
        }
    };

    const getColumn = (key) => (
        key === UNRESOLVED_KEY ? board.unresolved : board.stages[key]
    ) || EMPTY_COLUMN;

    const handleLoadMore = async (key) => {
        const column = getColumn(key);
        if (loadingMore[key] || column.cards.length >= column.count) return;

        const { id, controller } = requestRef.current;
        setLoadingMore(prev => ({ ...prev, [key]: true }));
        try {
            const params = buildFilterParams();
            params.append('stage', key);
            params.append('offset', String(column.cards.length));
            const res = await api.get(`students/board/?${params.toString()}`, { signal: controller?.signal });
            if (!isCurrentRequest(id)) return;
            const newCards = res.data?.cards || [];
            const count = res.data?.count ?? column.count;
            setBoard(prev => {
                const prevColumn = (key === UNRESOLVED_KEY ? prev.unresolved : prev.stages[key]) || EMPTY_COLUMN;
                const seen = new Set(prevColumn.cards.map(c => c.id));
                const updated = { count, cards: [...prevColumn.cards, ...newCards.filter(c => !seen.has(c.id))] };
                return key === UNRESOLVED_KEY
                    ? { ...prev, unresolved: updated }
                    : { ...prev, stages: { ...prev.stages, [key]: updated } };
            });
        } catch (err) {
            if (isCanceled(err) || !isCurrentRequest(id)) return;
            console.error("Failed to load more leads", err);
        } finally {
            if (isCurrentRequest(id)) setLoadingMore(prev => ({ ...prev, [key]: false }));
        }
    };

    const handleDragStart = (e, leadId) => {
        e.dataTransfer.setData('leadId', leadId);
    };

    const handleDrop = async (e, targetStage) => {
        e.preventDefault();
        const leadId = e.dataTransfer.getData('leadId');
        if (!leadId || !targetStage || targetStage.id == null) return;

        const stageIdVal = targetStage.id.toString();
        const originalBoard = board;

        // Find the card's current column
        const columnKeys = [...Object.keys(board.stages), UNRESOLVED_KEY];
        const sourceKey = columnKeys.find(key =>
            getColumn(key).cards.some(c => c.id.toString() === leadId.toString())
        );

        if (sourceKey && sourceKey !== stageIdVal) {
            const sourceColumn = getColumn(sourceKey);
            const card = sourceColumn.cards.find(c => c.id.toString() === leadId.toString());
            const movedCard = {
                ...card,
                lead_status: stageIdVal,
                lead_stage_id: targetStage.id,
                lead_status_display: targetStage.name,
                is_lead_status_resolved: true
            };
            const targetColumn = getColumn(stageIdVal);
            // Show the card only where it falls inside the loaded slice, so "Load more"
            // offsets stay aligned with the server's ordering.
            const lastLoaded = targetColumn.cards[targetColumn.cards.length - 1];
            const fullyLoaded = targetColumn.cards.length >= targetColumn.count;
            const showInTarget = fullyLoaded || (lastLoaded && movedCard.id > lastLoaded.id);

            const updatedSource = {
                count: Math.max(0, sourceColumn.count - 1),
                cards: sourceColumn.cards.filter(c => c.id !== card.id),
            };
            const updatedTarget = {
                count: targetColumn.count + 1,
                cards: showInTarget ? insertByIdDesc(targetColumn.cards, movedCard) : targetColumn.cards,
            };

            setBoard(prev => {
                const next = { stages: { ...prev.stages }, unresolved: prev.unresolved };
                if (sourceKey === UNRESOLVED_KEY) next.unresolved = updatedSource;
                else next.stages[sourceKey] = updatedSource;
                next.stages[stageIdVal] = updatedTarget;
                return next;
            });
        }

        try {
            await api.patch(`students/${leadId}/`, { lead_status: stageIdVal });
            refreshBoardQuietly();
        } catch (error) {
            console.error("Failed to update lead status", error);
            setBoard(originalBoard);
        }
    };

    const handleDragOver = (e) => {
        e.preventDefault();
    };

    const handleAddStage = async (e) => {
        e.preventDefault();
        if (!newStageName.trim()) return;
        setIsSaving(true);
        try {
            const res = await api.post('crm/stages/', {
                name: newStageName,
                color: newStageColor,
                order: stages.length
            });
            setStages([...stages, res.data]);
            setNewStageName('');
        } catch (err) {
            console.error("Failed to add stage", err);
        } finally {
            setIsSaving(false);
        }
    };

    const handleDeleteStage = async (stageId) => {
        // Don't delete static fallback stages
        if (typeof stageId === 'string') return;

        try {
            await api.delete(`crm/stages/${stageId}/`);
            setStages(stages.filter(s => s.id !== stageId));
        } catch (err) {
            console.error("Failed to delete stage", err);
        }
    };

    if (loading) {
        return <div className="flex justify-center p-12 text-slate-400">Loading pipeline...</div>;
    }

    // Columns, counts and cards come from GET /api/students/board/ (grouped server-side
    // with the same stage resolver that sets lead_stage_id / lead_status_display).
    const unresolvedColumn = board.unresolved || EMPTY_COLUMN;
    const unresolvedLeads = unresolvedColumn.cards;
    const unresolvedCount = unresolvedColumn.count;

    const renderLoadMore = (key, column, tone = 'slate') => (
        column.cards.length < column.count && (
            <button
                type="button"
                onClick={() => handleLoadMore(key)}
                disabled={!!loadingMore[key]}
                className={tone === 'amber'
                    ? "w-full py-2 text-xs font-semibold text-amber-800 bg-amber-100/70 border border-amber-200 rounded-lg hover:bg-amber-100 disabled:opacity-50 transition-colors"
                    : "w-full py-2 text-xs font-semibold text-slate-600 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors"}
            >
                {loadingMore[key] ? 'Loading...' : `Load more (${column.count - column.cards.length} remaining)`}
            </button>
        )
    );

    return (
        <div className="relative">
            {/* Unresolved Diagnostic Alert Banner */}
            {unresolvedCount > 0 && (
                <div className="mb-4 p-3 bg-amber-50 border border-amber-200 rounded-xl flex items-center justify-between text-amber-800 text-xs shadow-sm">
                    <div className="flex items-center gap-2">
                        <span className="font-bold text-amber-700 bg-amber-100 px-2 py-0.5 rounded-full border border-amber-300">
                            {unresolvedCount} Unresolved Lead{unresolvedCount > 1 ? 's' : ''}
                        </span>
                        <span>
                            These leads have unmapped stage IDs or legacy enum values that do not match the current pipeline stages. Drag them to any valid column below to reclassify them.
                        </span>
                    </div>
                </div>
            )}

            {/* Header Actions */}
            {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.add) && (
                <div className="flex justify-end mb-4">
                    <button 
                        onClick={() => setIsSettingsOpen(true)}
                        className="flex items-center gap-2 px-3 py-1.5 bg-white border border-slate-200 text-slate-600 rounded-lg text-xs font-semibold hover:bg-slate-50 transition-colors shadow-sm"
                    >
                        <Settings size={14} />
                        Manage Stages
                    </button>
                </div>
            )}

            {/* Kanban Board */}
            <div className="flex gap-4 overflow-x-auto pb-4 h-[calc(100vh-250px)]">
                {stages.map(stage => {
                    const stageKey = String(stage.id);
                    const stageColumn = getColumn(stageKey);
                    const stageLeads = stageColumn.cards;

                    return (
                        <div 
                            key={stage.id} 
                            className="flex-shrink-0 w-80 bg-slate-100 rounded-xl flex flex-col border border-slate-200"
                            onDrop={(e) => handleDrop(e, stage)}
                            onDragOver={handleDragOver}
                        >
                            <div className="p-3 border-b border-slate-200 flex justify-between items-center bg-slate-50/50 rounded-t-xl" style={{ borderTop: `4px solid ${stage.color || '#94a3b8'}`}}>
                                <h4 className="font-bold text-sm text-slate-800">{stage.name}</h4>
                                <span className="text-xs font-semibold text-slate-500 bg-white px-2 py-0.5 rounded-full shadow-sm">{stageColumn.count}</span>
                            </div>
                            
                            <div className="p-3 flex-1 overflow-y-auto space-y-3 custom-scrollbar">
                                {stageLeads.map(lead => (
                                    <motion.div
                                        layoutId={lead.id.toString()}
                                        key={lead.id}
                                        draggable
                                        onDragStart={(e) => handleDragStart(e, lead.id.toString())}
                                        className="bg-white p-3 rounded-lg shadow-sm border border-slate-200 cursor-grab active:cursor-grabbing hover:border-indigo-300 transition-colors"
                                    >
                                        <div className="flex justify-between items-start mb-2">
                                            <div className="font-semibold text-sm text-slate-900 truncate pr-2">
                                                {lead.first_name} {lead.last_name}
                                            </div>
                                            <span className="text-[10px] text-slate-400 font-medium">#{lead.crm_student_id || lead.id}</span>
                                        </div>
                                        <div className="text-xs text-slate-500 mb-2 truncate">
                                            {lead.program_name} {lead.course_name ? `- ${lead.course_name}` : ''}
                                        </div>
                                        <div className="text-[10px] text-slate-500 mb-1.5 truncate">
                                            Available time: {lead.preferred_contact_time || '—'}
                                        </div>

                                        {lead.campaign_name && (
                                            <div className="mb-1.5">
                                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-purple-50 text-purple-700 rounded text-[10px] font-semibold border border-purple-200 max-w-full truncate">
                                                    {lead.campaign_name}
                                                </span>
                                            </div>
                                        )}
                                        
                                        {lead.assigned_to_name && (
                                             <div className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-indigo-50 text-indigo-700 rounded text-[10px] font-semibold border border-indigo-100 mb-2">
                                                <UserCircle size={10} />
                                                {lead.assigned_to_name}
                                            </div>
                                        )}
                                        
                                        <div className="flex items-center justify-between border-t border-slate-50 pt-2 mt-2">
                                            <div className="flex gap-2">
                                                <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Call">
                                                    <Phone size={12} />
                                                </button>
                                                <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Email">
                                                    <Mail size={12} />
                                                </button>
                                                <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Notes">
                                                    <FileText size={12} />
                                                </button>
                                            </div>
                                            <div className="text-[10px] font-medium text-slate-400 flex items-center gap-1">
                                                <Calendar size={10} />
                                                {new Date(lead.created_at || Date.now()).toLocaleDateString()}
                                            </div>
                                        </div>
                                    </motion.div>
                                ))}
                                {renderLoadMore(stageKey, stageColumn)}
                            </div>
                        </div>
                    );
                })}

                {/* Unresolved Leads Column */}
                {unresolvedCount > 0 && (
                    <div
                        className="flex-shrink-0 w-80 bg-amber-50/50 rounded-xl flex flex-col border border-dashed border-amber-300"
                        onDrop={(e) => {
                            e.preventDefault();
                            // Prevent dropping into unresolved bucket to avoid assigning arbitrary stage
                        }}
                        onDragOver={handleDragOver}
                    >
                        <div className="p-3 border-b border-amber-200 flex justify-between items-center bg-amber-100/60 rounded-t-xl" style={{ borderTop: '4px solid #f59e0b'}}>
                            <div>
                                <h4 className="font-bold text-sm text-amber-900">Unresolved / Needs Action</h4>
                                <p className="text-[10px] text-amber-700">Drag to a stage column to resolve</p>
                            </div>
                            <span className="text-xs font-semibold text-amber-800 bg-amber-200/70 px-2 py-0.5 rounded-full shadow-sm">{unresolvedCount}</span>
                        </div>

                        <div className="p-3 flex-1 overflow-y-auto space-y-3 custom-scrollbar">
                            {unresolvedLeads.map(lead => (
                                <motion.div
                                    layoutId={lead.id.toString()}
                                    key={lead.id}
                                    draggable
                                    onDragStart={(e) => handleDragStart(e, lead.id.toString())}
                                    className="bg-white p-3 rounded-lg shadow-sm border border-amber-200 cursor-grab active:cursor-grabbing hover:border-amber-400 transition-colors"
                                >
                                    <div className="flex justify-between items-start mb-2">
                                        <div className="font-semibold text-sm text-slate-900 truncate pr-2">
                                            {lead.first_name} {lead.last_name}
                                        </div>
                                        <span className="text-[10px] text-amber-800 bg-amber-100 px-1.5 py-0.5 rounded font-mono border border-amber-200">
                                            {lead.lead_status ? `Raw: ${lead.lead_status}` : 'No Status'}
                                        </span>
                                    </div>
                                    <div className="text-xs text-slate-500 mb-2 truncate">
                                        {lead.program_name} {lead.course_name ? `- ${lead.course_name}` : ''}
                                    </div>
                                    <div className="text-[10px] text-slate-500 mb-1.5 truncate">
                                        Available time: {lead.preferred_contact_time || '—'}
                                    </div>

                                    {lead.assigned_to_name && (
                                        <div className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-indigo-50 text-indigo-700 rounded text-[10px] font-semibold border border-indigo-100 mb-2">
                                            <UserCircle size={10} />
                                            {lead.assigned_to_name}
                                        </div>
                                    )}

                                    <div className="flex items-center justify-between border-t border-slate-50 pt-2 mt-2">
                                        <div className="flex gap-2">
                                            <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Call">
                                                <Phone size={12} />
                                            </button>
                                            <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Email">
                                                <Mail size={12} />
                                            </button>
                                            <button className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors" title="Notes">
                                                <FileText size={12} />
                                            </button>
                                        </div>
                                        <div className="text-[10px] font-medium text-slate-400 flex items-center gap-1">
                                            <Calendar size={10} />
                                            {new Date(lead.created_at || Date.now()).toLocaleDateString()}
                                        </div>
                                    </div>
                                </motion.div>
                            ))}
                            {renderLoadMore(UNRESOLVED_KEY, unresolvedColumn, 'amber')}
                        </div>
                    </div>
                )}
            </div>

            {/* Stage Manager Modal */}
            <AnimatePresence>
                {isSettingsOpen && (
                    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm z-50 flex items-center justify-center p-4">
                        <motion.div
                            initial={{ opacity: 0, scale: 0.95 }}
                            animate={{ opacity: 1, scale: 1 }}
                            exit={{ opacity: 0, scale: 0.95 }}
                            className="bg-white rounded-xl shadow-xl w-full max-w-md overflow-hidden"
                        >
                            <div className="px-6 py-4 border-b border-slate-100 flex justify-between items-center">
                                <h3 className="text-lg font-bold text-slate-800">Pipeline Stages</h3>
                                <button onClick={() => setIsSettingsOpen(false)} className="text-slate-400 hover:text-slate-600">
                                    <X size={20} />
                                </button>
                            </div>
                            
                            <div className="p-6">
                                <div className="space-y-3 mb-6 max-h-[40vh] overflow-y-auto pr-2 custom-scrollbar">
                                    {stages.map((stage, idx) => (
                                        <div key={stage.id} className="flex items-center justify-between p-3 bg-slate-50 border border-slate-200 rounded-lg">
                                            <div className="flex items-center gap-3">
                                                <div className="w-4 h-4 rounded-full" style={{ backgroundColor: stage.color || '#94a3b8' }}></div>
                                                <span className="font-semibold text-sm text-slate-700">{stage.name}</span>
                                            </div>
                                            {typeof stage.id === 'number' && (
                                                <button 
                                                    onClick={() => handleDeleteStage(stage.id)}
                                                    className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded transition-colors"
                                                >
                                                    <Trash2 size={14} />
                                                </button>
                                            )}
                                        </div>
                                    ))}
                                    {stages.length > 0 && typeof stages[0].id === 'string' && (
                                        <p className="text-xs text-amber-600 bg-amber-50 p-2 rounded border border-amber-200 mt-2">
                                            You are currently viewing default fallback stages. Add a new stage below to create your custom pipeline database.
                                        </p>
                                    )}
                                </div>

                                <form onSubmit={handleAddStage} className="bg-slate-50 p-4 rounded-xl border border-slate-200">
                                    <h4 className="text-xs font-bold text-slate-800 uppercase tracking-wider mb-3">Add New Stage</h4>
                                    <div className="flex gap-3">
                                        <input 
                                            type="color" 
                                            value={newStageColor}
                                            onChange={(e) => setNewStageColor(e.target.value)}
                                            className="w-10 h-10 rounded cursor-pointer shrink-0 p-1 bg-white border border-slate-200"
                                            title="Choose stage color"
                                        />
                                        <div className="flex-1 flex gap-2">
                                            <input 
                                                type="text"
                                                value={newStageName}
                                                onChange={(e) => setNewStageName(e.target.value)}
                                                placeholder="Stage Name (e.g. Needs Follow-up)"
                                                className="flex-1 border border-slate-200 rounded-lg px-3 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                                                required
                                            />
                                            <button 
                                                type="submit"
                                                disabled={isSaving || !newStageName.trim()}
                                                className="bg-indigo-600 text-white p-2.5 rounded-lg hover:bg-indigo-700 disabled:opacity-50 transition-colors shrink-0"
                                            >
                                                <Plus size={18} />
                                            </button>
                                        </div>
                                    </div>
                                </form>
                            </div>
                        </motion.div>
                    </div>
                )}
            </AnimatePresence>
        </div>
    );
};

export default KanbanBoard;
