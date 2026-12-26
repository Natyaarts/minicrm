import React, { useState, useEffect } from 'react';
import { useSearchParams, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import api from '../api/axios';
import { motion, AnimatePresence } from 'framer-motion';
import { Copy, Check, Search, FileText, User, Trash2, Edit2, RotateCcw, Trash, X, UserCircle, Download, CheckSquare, AlertCircle, Plus, Upload, SlidersHorizontal } from 'lucide-react';
import { copyToClipboard } from '../utils/clipboard';
import { compressImage } from '../utils/fileCompressor';
import KanbanBoard from '../components/KanbanBoard';
import CRMDashboard from '../components/CRMDashboard';
import BDEReport from '../components/BDEReport';
import TeamReports from '../components/TeamReports';
import CallAnalyticsDashboard from '../components/CallAnalyticsDashboard';
import CRMTasks from '../components/CRMTasks';
import LeadTasksManagement from '../components/LeadTasksManagement';
import CRMCampaigns from '../components/CRMCampaigns';
import StatLeadsModal from '../components/StatLeadsModal';
import SmartfloCallButton from '../components/SmartfloCallButton';
import SmartfloInteractionBadge, { SmartfloRecordingPlayer } from '../components/SmartfloInteractionBadge';
import TransferOwnershipOption from '../components/TransferOwnershipOption';
import { canTransferLeadOwnership, confirmOwnershipTransfer } from '../utils/leadOwnership';
import { istToday, shiftDays, presetRange } from '../components/mentor/mcaFormat';


// UI Components
    const InputField = ({ label, name, type = "text", required = false, value, onChange, className }) => (
        <div className={`flex flex-col ${className}`}>
            <label className="text-xs font-semibold text-slate-600 mb-1.5">{label} {required && <span className="text-red-500">*</span>}</label>
            <input
                type={type}
                name={name}
                value={value}
                onChange={onChange}
                required={required}
                className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm placeholder:text-slate-400"
            />
        </div>
    );

    const SelectField = ({ label, value, onChange, options, required = false, defaultText = "-- Select --" }) => (
        <div className="flex flex-col">
            <label className="text-xs font-semibold text-slate-600 mb-1.5">{label} {required && <span className="text-red-500">*</span>}</label>
            <div className="relative">
                <select
                    value={value}
                    onChange={onChange}
                    required={required}
                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm appearance-none"
                >
                    <option value="">{defaultText}</option>
                    {options.map(opt => (
                        <option key={opt.id || opt} value={opt.id || opt}>{opt.name || opt}</option>
                    ))}
                </select>
                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                </div>
            </div>
        </div>
    );
    
const TB_BTN = "inline-flex items-center justify-center gap-1.5 h-9 px-3.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-colors";
const TB_SELECT = "h-9 w-full sm:w-[150px] min-w-0 truncate bg-white border border-slate-200 rounded-lg text-xs font-medium text-slate-700 pl-3 pr-8 outline-none hover:border-slate-300 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 cursor-pointer transition-colors";
const TB_SELECT_ACTIVE = "!border-indigo-300 !bg-indigo-50 !text-indigo-700";
const TB_CHIP = "inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border text-xs font-medium whitespace-nowrap transition-colors";
const TB_DATE = "h-9 px-2 bg-white border border-slate-200 rounded-lg text-xs font-medium text-slate-700 outline-none hover:border-slate-300 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100";

// "Created date" presets for the leads table; the range is stored in the URL as start_date / end_date (IST days)
const LEAD_DATE_PRESETS = [
    { value: '', label: 'Any time' },
    { value: 'today', label: 'Today' },
    { value: 'yesterday', label: 'Yesterday' },
    { value: 'last_7_days', label: 'Last 7 days' },
    { value: 'this_month', label: 'This month' },
    { value: 'last_month', label: 'Last month' },
    { value: 'custom', label: 'Custom' },
];

const leadDatePresetRange = (preset) => {
    const today = istToday();
    switch (preset) {
        case 'today': return presetRange('today');
        case 'yesterday': { const y = shiftDays(today, -1); return { start_date: y, end_date: y }; }
        case 'last_7_days': return presetRange('7d');
        case 'this_month': return presetRange('month');
        case 'last_month': {
            const end = shiftDays(`${today.slice(0, 8)}01`, -1);
            return { start_date: `${end.slice(0, 8)}01`, end_date: end };
        }
        default: return null;
    }
};

// The preset whose range equals the URL dates, else 'custom' ('' when no dates)
const leadDatePresetFor = (start, end) => {
    if (!start && !end) return '';
    const match = LEAD_DATE_PRESETS.find(p => {
        const r = leadDatePresetRange(p.value);
        return r && r.start_date === start && r.end_date === end;
    });
    return match ? match.value : 'custom';
};

const SalesModule = () => {
    const { user: authUser } = useAuth();
    const canAssignTasks = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager;
    // Same check as LeadTasksManagement / CRMCampaigns (the backend enforces it too: 403 for anyone else)
    const canTransferOwnership = canTransferLeadOwnership(authUser);

    // URL Params
    const [searchParams, setSearchParams] = useSearchParams();
    const location = useLocation();
    const isPublicView = location.pathname === '/apply';

    // Stage Management
    const [programs, setPrograms] = useState([]);
    const [subPrograms, setSubPrograms] = useState([]);
    const [courses, setCourses] = useState([]);
    const [dynamicFields, setDynamicFields] = useState([]);
    const [campaigns, setCampaigns] = useState([]);
    const [salesUsers, setSalesUsers] = useState([]);
    const [pipelineStages, setPipelineStages] = useState([]);

    const [selectedProgram, setSelectedProgram] = useState('');
    const [selectedSubProgram, setSelectedSubProgram] = useState('');
    const [selectedCourse, setSelectedCourse] = useState('');
    const [selectedCampaignFilter, setSelectedCampaignFilter] = useState('');
    const [selectedStageFilter, setSelectedStageFilter] = useState('');
    const [selectedAssigneeFilter, setSelectedAssigneeFilter] = useState('');
    const [selectedContactedFilter, setSelectedContactedFilter] = useState('');

    // Form Data
    const [formData, setFormData] = useState({
        first_name: '',
        last_name: '',
        father_husband_name: '',
        mother_name: '',
        email: '',
        mobile: '',
        dob: '',
        gender: '',
        marital_status: '',
        campaign_id: '',
        perm_address: '',
        perm_city: '',
        perm_district: '',
        perm_state: '',
        perm_pincode: '',
        corr_address: '',
        corr_city: '',
        corr_district: '',
        corr_state: '',
        corr_pincode: '',
    });

    const [dynamicValues, setDynamicValues] = useState({});
    const [files, setFiles] = useState({});
    const [transactionData, setTransactionData] = useState({ amount: '', transaction_id: '', transaction_link: '' });

    const [loading, setLoading] = useState(false);
    const [message, setMessage] = useState(null);

    // Auth State for Bulk Upload Visibility
    const [isAuthenticated, setIsAuthenticated] = useState(false);
    const [activeTab, setActiveTab] = useState('dashboard');
    const [bulkFile, setBulkFile] = useState(null);
    const [bulkResponse, setBulkResponse] = useState(null);

    useEffect(() => {
        const studentId = searchParams.get('student') || searchParams.get('id');
        if (studentId) {
            setActiveTab('list');
        } else if (location.pathname === '/crm/dashboard') setActiveTab('dashboard');
        else if (location.pathname === '/crm/pipeline') setActiveTab('kanban');
        else if (location.pathname === '/crm/leads') setActiveTab('list');
        else if (location.pathname === '/crm/assigned-tasks') setActiveTab('assigned-tasks');
        else if (location.pathname === '/crm/tasks' || location.pathname === '/crm/reminders') setActiveTab('reminders');
        else if (location.pathname === '/crm/campaigns') {
            const isManager = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager;
            if (authUser?.role === 'SALES' && !isManager) {
                setActiveTab('assigned-tasks');
            } else {
                setActiveTab('campaigns');
            }
        }
        else if (location.pathname === '/crm/reports') {
            const isManager = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager;
            if (authUser?.role === 'SALES' && !isManager) {
                setActiveTab('dashboard');
            } else {
                setActiveTab('reports');
            }
        }
        else if (location.pathname === '/crm/analytics') setActiveTab('analytics');
        else if (location.pathname === '/sales') setActiveTab('dashboard');
    }, [location.pathname, searchParams, authUser]);

    // Student List Data
    const [studentList, setStudentList] = useState([]);
    const [searchTerm, setSearchTerm] = useState('');
    const [toast, setToast] = useState(null);
    const [selectedStudentProfile, setSelectedStudentProfile] = useState(null);

    // Auto-load student profile from URL parameter (e.g. from notification click)
    useEffect(() => {
        const studentId = searchParams.get('student') || searchParams.get('id');
        if (studentId) {
            const loadStudent = async () => {
                try {
                    const res = await api.get(`students/${studentId}/`);
                    if (res.data) {
                        setSelectedStudentProfile(res.data);
                    }
                } catch (err) {
                    console.error("Failed to auto-load student from notification URL:", err);
                }
            };
            loadStudent();
        }
    }, [searchParams]);
    const [pendingPipelineStatus, setPendingPipelineStatus] = useState('');
    const [creUpdate, setCreUpdate] = useState('');
    const [savingCreUpdate, setSavingCreUpdate] = useState(false);
    const [selectedLeadIds, setSelectedLeadIds] = useState([]);
    const [showBulkAssignModal, setShowBulkAssignModal] = useState(false);
    const [bulkAssignTo, setBulkAssignTo] = useState('');
    const [bulkActionType, setBulkActionType] = useState('SALES_REP'); // 'SALES_REP' | 'TASK'
    const [isAssigningBulk, setIsAssigningBulk] = useState(false);
    const [statModalConfig, setStatModalConfig] = useState(null);
    const [wiseData, setWiseData] = useState(null);
    const [loadingWise, setLoadingWise] = useState(false);

    // Activity Timeline State
    const [interactions, setInteractions] = useState([]);
    const [interactionType, setInteractionType] = useState('NOTE');
    const [interactionNotes, setInteractionNotes] = useState('');
    const [nextFollowupDate, setNextFollowupDate] = useState('');
    const [loadingInteractions, setLoadingInteractions] = useState(false);

    // Student Tasks State
    const [studentTasks, setStudentTasks] = useState([]);
    const [loadingTasks, setLoadingTasks] = useState(false);

    const [selectedBdeId, setSelectedBdeId] = useState(null);
    const [selectedBdeDates, setSelectedBdeDates] = useState({ start: '', end: '' });

    const normalizeStageToken = (val) => {
        if (val === null || val === undefined) return '';
        return String(val).trim().toLowerCase().replace(/[\s_-]+/g, '');
    };

    const CANONICAL_STAGE_ALIASES = {
        new: ['new', 'newlead', 'fresh', 'open', 'uncontacted'],
        newlead: ['new', 'newlead', 'fresh', 'open', 'uncontacted'],
        followup: ['followup', 'followups', 'inprogress', 'callback', 'contacted'],
        paymentpending: ['paymentpending', 'pendingpayment', 'feepending', 'awaitingpayment'],
        enrolled: ['enrolled', 'converted', 'admitted', 'closedwon', 'joined', 'paid'],
        converted: ['converted', 'enrolled', 'admitted', 'closedwon', 'joined', 'paid'],
        dropped: ['dropped', 'notinterested', 'rejected', 'lost', 'closedlost', 'invalid', 'junk'],
    };

    const findMatchingStage = (statusVal, stages = pipelineStages, stageIdHint = null, stageNameHint = null) => {
        if (!Array.isArray(stages) || stages.length === 0) return null;
        const rawStr = statusVal !== null && statusVal !== undefined ? String(statusVal).trim() : '';

        if (rawStr) {
            const direct = stages.find(s =>
                String(s.id) === rawStr ||
                (s.name && s.name.trim().toLowerCase() === rawStr.toLowerCase())
            );
            if (direct) return direct;

            const norm = normalizeStageToken(rawStr);
            const aliasSet = new Set([norm, ...(CANONICAL_STAGE_ALIASES[norm] || [])]);
            const byAlias = stages.find(s => {
                const sNorm = normalizeStageToken(s.name);
                const sIdNorm = normalizeStageToken(s.id);
                return aliasSet.has(sNorm) || aliasSet.has(sIdNorm);
            });
            if (byAlias) return byAlias;
        }

        if (stageIdHint !== null && stageIdHint !== undefined && String(stageIdHint).trim() !== '') {
            const byHintId = stages.find(s => String(s.id) === String(stageIdHint).trim());
            if (byHintId) return byHintId;
        }
        if (stageNameHint) {
            const normHint = normalizeStageToken(stageNameHint);
            const byHintName = stages.find(s => normalizeStageToken(s.name) === normHint);
            if (byHintName) return byHintName;
        }
        return null;
    };

    useEffect(() => {
        if (selectedStudentProfile?.id) {
            const targetId = selectedStudentProfile.id;
            const hasInitialStatus = Boolean(
                selectedStudentProfile.lead_status ||
                selectedStudentProfile.lead_stage_id !== undefined && selectedStudentProfile.lead_stage_id !== null
            );
            if (hasInitialStatus) {
                const matched = findMatchingStage(
                    selectedStudentProfile.lead_status,
                    pipelineStages,
                    selectedStudentProfile.lead_stage_id,
                    selectedStudentProfile.lead_status_display
                );
                setPendingPipelineStatus(
                    matched ? String(matched.id || matched.name) : String(selectedStudentProfile.lead_status || 'NEW')
                );
            } else {
                setPendingPipelineStatus('');
            }
            setCreUpdate(selectedStudentProfile.cre_update || '');
            fetchLiveWiseData(targetId);
            fetchInteractions(targetId);
            fetchStudentTasks(targetId);

            // If opened with a partial lead stub (e.g. from Tasks Management), fetch full lead details
            if (!selectedStudentProfile.lead_status || selectedStudentProfile.returnToTask) {
                api.get(`students/${targetId}/`).then(res => {
                    if (res.data) {
                        setSelectedStudentProfile(prev => (prev?.id === targetId ? { ...prev, ...res.data } : prev));
                        const matched = findMatchingStage(
                            res.data.lead_status,
                            pipelineStages,
                            res.data.lead_stage_id,
                            res.data.lead_status_display
                        );
                        setPendingPipelineStatus(
                            matched ? String(matched.id || matched.name) : String(res.data.lead_status || 'NEW')
                        );
                        setCreUpdate(res.data.cre_update || '');
                    }
                }).catch(err => {
                    console.error("Failed to fetch full student details:", err);
                });
            }
        } else {
            setPendingPipelineStatus('');
            setCreUpdate('');
            setWiseData(null);
            setInteractions([]);
            setStudentTasks([]);
        }
    }, [selectedStudentProfile?.id]);

    const fetchStudentTasks = async (studentId) => {
        setLoadingTasks(true);
        try {
            const res = await api.get(`/crm/tasks/?student_id=${studentId}`);
            setStudentTasks(res.data?.results || res.data || []);
        } catch (e) {
            console.error("Failed to fetch student tasks:", e);
        } finally {
            setLoadingTasks(false);
        }
    };

    const handleToggleTaskStatus = async (taskId, currentStatus) => {
        const newStatus = currentStatus === 'COMPLETED' ? 'PENDING' : 'COMPLETED';
        try {
            await api.patch(`/crm/tasks/${taskId}/`, { status: newStatus });
            if (selectedStudentProfile?.id) {
                fetchStudentTasks(selectedStudentProfile.id);
            }
            setToast({ title: "Success", description: `Task marked as ${newStatus.toLowerCase()}.`, type: 'success' });
            setTimeout(() => setToast(null), 3000);
        } catch (e) {
            console.error("Failed to toggle task status:", e);
            setToast({ title: "Error", description: "Failed to update task status.", type: 'error' });
            setTimeout(() => setToast(null), 3000);
        }
    };

    const fetchInteractions = async (studentId) => {
        setLoadingInteractions(true);
        try {
            const res = await api.get(`/crm/interactions/?student_id=${studentId}`);
            setInteractions(res.data?.results || res.data || []);
        } catch (err) {
            console.error('Failed to fetch interactions:', err);
        } finally {
            setLoadingInteractions(false);
        }
    };

    const handleStatusChange = async (newStatus) => {
        if (!newStatus || !String(newStatus).trim()) return;
        try {
            const res = await api.patch(`students/${selectedStudentProfile.id}/`, { lead_status: String(newStatus).trim() });
            const updatedStudent = res.data || {};
            const persistedStatus = updatedStudent.lead_status || String(newStatus).trim();
            setSelectedStudentProfile(prev => prev ? ({
                ...prev,
                ...updatedStudent,
                lead_status: persistedStatus,
            }) : null);
            const matched = findMatchingStage(
                persistedStatus,
                pipelineStages,
                updatedStudent.lead_stage_id,
                updatedStudent.lead_status_display
            );
            setPendingPipelineStatus(matched ? String(matched.id || matched.name) : String(persistedStatus));
            setStudentList(prev => prev.map(s => s.id === selectedStudentProfile.id ? { ...s, ...updatedStudent, lead_status: persistedStatus } : s));
            setToast({ title: "Success", description: "Pipeline status updated.", type: 'success' });
            setTimeout(() => setToast(null), 3000);
            fetchStudents();
            fetchInteractions(selectedStudentProfile.id);
        } catch (error) {
            console.error("Failed to update status", error);
            setToast({ title: "Error", description: "Failed to update status.", type: 'error' });
            setTimeout(() => setToast(null), 3000);
        }
    };

    const handleSaveCreUpdate = async () => {
        if (!selectedStudentProfile?.id) return;
        setSavingCreUpdate(true);
        try {
            const res = await api.patch(`students/${selectedStudentProfile.id}/`, {
                cre_update: creUpdate
            });
            const updatedVal = res.data?.cre_update !== undefined ? res.data.cre_update : creUpdate;
            setSelectedStudentProfile(prev => prev ? ({ ...prev, cre_update: updatedVal }) : null);
            setStudentList(prev => prev.map(s => s.id === selectedStudentProfile.id ? { ...s, cre_update: updatedVal } : s));
            setToast({ title: "Success", description: "CRE Update saved successfully.", type: 'success' });
            setTimeout(() => setToast(null), 3000);
        } catch (error) {
            console.error("Failed to save CRE update", error);
            const errMsg = error.response?.data?.detail || "Failed to save CRE Update.";
            setToast({ title: "Error", description: errMsg, type: 'error' });
            setTimeout(() => setToast(null), 3000);
        } finally {
            setSavingCreUpdate(false);
        }
    };

    const handleBulkAssign = async () => {
        if (!bulkAssignTo || selectedLeadIds.length === 0) return;
        setIsAssigningBulk(true);
        try {
            await Promise.all(selectedLeadIds.map(id =>
                api.patch(`students/${id}/`, { assigned_to: bulkAssignTo })
            ));
            setToast({ title: "Success", description: `${selectedLeadIds.length} leads assigned successfully.`, type: 'success' });
            setTimeout(() => setToast(null), 3000);
            setSelectedLeadIds([]);
            setShowBulkAssignModal(false);
            setBulkAssignTo('');
            fetchStudents();
        } catch (error) {
            console.error("Failed to bulk assign leads", error);
            setToast({ title: "Error", description: "Failed to assign leads.", type: 'error' });
            setTimeout(() => setToast(null), 3000);
        } finally {
            setIsAssigningBulk(false);
        }
    };

    // Assign as Task State and Handler
    const [showAssignTaskModal, setShowAssignTaskModal] = useState(false);
    const [taskName, setTaskName] = useState('');
    const [taskAssignee, setTaskAssignee] = useState('');
    const [creatingTask, setCreatingTask] = useState(false);
    const [taskError, setTaskError] = useState('');
    // "Also transfer lead ownership to the task assignee" (managers / admins only; default unticked)
    const [transferOwnership, setTransferOwnership] = useState(false);

    const handleCreateLeadTask = async () => {
        if (creatingTask) return;
        if (!taskName.trim()) {
            setTaskError('Task name is required.');
            return;
        }
        if (!taskAssignee) {
            setTaskError('Please select a BDE executive.');
            return;
        }
        if (selectedLeadIds.length === 0) {
            setTaskError('At least one lead must be selected.');
            return;
        }

        setCreatingTask(true);
        setTaskError('');
        try {
            const url = '/crm/lead-tasks/';
            const payload = {
                title: taskName.trim(),
                assigned_to: taskAssignee,
                lead_ids: selectedLeadIds
            };
            const wantsTransfer = canTransferOwnership && transferOwnership;
            if (wantsTransfer) {
                // Dry run + confirm with the breakdown; cancelling keeps the popup open with its data
                if (!(await confirmOwnershipTransfer(url, payload))) return;
                payload.transfer_ownership = true;
            }
            const res = await api.post(url, payload);
            const moved = res.data?.transfer_result?.total;
            setToast({
                title: "Task Created",
                description: `Task "${taskName.trim()}" with ${selectedLeadIds.length} lead(s) created and assigned successfully.${typeof moved === 'number' ? ` ${moved} lead(s) moved to the new owner.` : ''}`,
                type: 'success'
            });
            setTimeout(() => setToast(null), 3500);
            setSelectedLeadIds([]);
            setShowAssignTaskModal(false);
            setTaskName('');
            setTaskAssignee('');
            setTransferOwnership(false);
            if (wantsTransfer) {
                // The "Assigned To" column changes with the owners
                fetchStudents();
            }
        } catch (error) {
            console.error("Failed to create task:", error);
            setTaskError(error.response?.data?.error || 'Failed to create task. Please try again.');
        } finally {
            setCreatingTask(false);
        }
    };

    const toggleLeadSelection = (id) => {
        setSelectedLeadIds(prev =>
            prev.includes(id) ? prev.filter(leadId => leadId !== id) : [...prev, id]
        );
    };

    const toggleAllLeads = () => {
        const selectable = (filteredStudents || []).filter(s => s.lead_status !== 'DUPLICATE');
        if (selectable.length > 0 && selectedLeadIds.length === selectable.length) {
            setSelectedLeadIds([]);
        } else {
            setSelectedLeadIds(selectable.map(s => s.id));
        }
    };

    const handleLogInteraction = async () => {
        if (!interactionNotes.trim()) return;
        try {
            const payload = {
                student: selectedStudentProfile.id,
                interaction_type: interactionType,
                notes: interactionNotes
            };
            if (nextFollowupDate) {
                payload.next_followup_date = nextFollowupDate;
            }
            const res = await api.post('/crm/interactions/', payload);
            setInteractions([res.data, ...interactions]);
            setInteractionNotes('');
            setNextFollowupDate('');
            setToast({ title: "Success", description: "Activity logged.", type: 'success' });
            setTimeout(() => setToast(null), 3000);
        } catch (err) {
            console.error('Failed to log interaction:', err);
            setToast({ title: "Error", description: "Could not log activity.", type: 'error' });
            setTimeout(() => setToast(null), 3000);
        }
    };

    const fetchLiveWiseData = async (studentId) => {
        setLoadingWise(true);
        try {
            const res = await api.get(`integrations/details/?student_id=${studentId}`, { skipForbidden: true });
            setWiseData(res.data);
        } catch (err) {
            console.error("Failed to fetch Wise details", err);
            setWiseData(null);
        } finally {
            setLoadingWise(false);
        }
    };

    const handleExportLeads = async () => {
        try {
            setLoading(true);
            const params = new URLSearchParams({
                is_active: (!isTrashView).toString(),
                search: searchTerm
            });

            if (selectedProgram) params.append('program', selectedProgram);
            if (selectedSubProgram) params.append('sub_program', selectedSubProgram);
            if (selectedCourse) params.append('course', selectedCourse);
            if (selectedCampaignFilter) params.append('campaign_id', selectedCampaignFilter);
            if (selectedStageFilter) params.append('lead_status', selectedStageFilter);
            if (selectedAssigneeFilter && selectedStageFilter !== 'DUPLICATE') params.append('assigned_to', selectedAssigneeFilter);
            if (selectedContactedFilter) params.append('contacted', selectedContactedFilter);
            if (hideConverted && !selectedStageFilter) params.append('hide_converted', 'true');
            if (salesSectionFilter && salesSectionFilter !== 'ALL') params.append('sales_section', salesSectionFilter);
            const startDateParam = searchParams.get('start_date');
            const endDateParam = searchParams.get('end_date');
            if (startDateParam) params.append('start_date', startDateParam);
            if (endDateParam) params.append('end_date', endDateParam);

            const res = await api.get(`students/export_csv/?${params.toString()}`, { responseType: 'blob' });
            const urlBlob = window.URL.createObjectURL(new Blob([res.data]));
            const link = document.createElement('a');
            link.href = urlBlob;
            link.setAttribute('download', 'leads_export.csv');
            document.body.appendChild(link);
            link.click();
            link.remove();
        } catch (error) {
            console.error("Export failed:", error);
            alert("Failed to export leads.");
        } finally {
            setLoading(false);
        }
    };

    const [isTrashView, setIsTrashView] = useState(false);
    const [hideConverted, setHideConverted] = useState(true);
    const [salesSectionFilter, setSalesSectionFilter] = useState('');
    // Last option picked in the Created date control. 'custom' keeps the From / To inputs shown while dates are
    // empty or match a preset; a preset is kept while its range still equals the URL (e.g. This month vs Today on the 1st).
    const [datePresetChoice, setDatePresetChoice] = useState('');
    const urlStartDate = searchParams.get('start_date') || '';
    const urlEndDate = searchParams.get('end_date') || '';
    const choiceRange = leadDatePresetRange(datePresetChoice);
    const leadDatePreset = datePresetChoice === 'custom'
        ? 'custom'
        : (choiceRange && choiceRange.start_date === urlStartDate && choiceRange.end_date === urlEndDate)
            ? datePresetChoice
            : leadDatePresetFor(urlStartDate, urlEndDate);

    const setLeadDateParams = (start, end) => {
        const newParams = new URLSearchParams(searchParams);
        if (start) newParams.set('start_date', start); else newParams.delete('start_date');
        if (end) newParams.set('end_date', end); else newParams.delete('end_date');
        setSearchParams(newParams);
        setStudentPage(1);
    };

    const handleLeadDatePresetChange = (e) => {
        const value = e.target.value;
        setDatePresetChoice(value);
        if (value === 'custom') return;
        const range = leadDatePresetRange(value);
        setLeadDateParams(range ? range.start_date : '', range ? range.end_date : '');
    };
    const [editingStudent, setEditingStudent] = useState(null);
    const [editFormData, setEditFormData] = useState({});
    // Working access (open task on someone else's lead): only status and notes may be edited
    const [editWorkFields, setEditWorkFields] = useState({ lead_status: '', cre_update: '' });
    const isWorkingAccessEdit = Boolean(editingStudent?.working_access_only);
    const [editSubPrograms, setEditSubPrograms] = useState([]);
    const [editCourses, setEditCourses] = useState([]);
    const [studentPage, setStudentPage] = useState(1);
    const [studentPagination, setStudentPagination] = useState({ count: 0, next: null, previous: null });

    // Helper: Load Program Details
    const loadProgramDetails = async (progId) => {
        // We need to find the program object to know its type (Academy vs Natya)
        // Since programs state might not be populated if this is called immediately on mount, 
        // we might need to rely on the fetched data or wait.
        // However, this is mainly called from handleProgramChange where programs exist.
        // For the useEffect case, we handle it inside the effect.

        const prog = programs.find(p => p.id === parseInt(progId));
        if (prog) {
            try {
                const res = await api.get(`sub-programs/?program=${progId}`);
                setSubPrograms(res.data);

                // Fetch fields for this program context
                fetchDynamicFields('program', progId);
            } catch (err) {
                console.error(err);
            }
        }
    };

    // Initial Fetch & URL Param handling
    useEffect(() => {
        const token = localStorage.getItem('token');
        setIsAuthenticated(!!token);

        const fetchProgramsAndInit = async () => {
            try {
                const res = await api.get('programs/');
                setPrograms(res.data);

                const isManager = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager;
                if (isManager) {
                    try {
                        const campRes = await api.get('crm/campaigns/');
                        setCampaigns(campRes.data.results || campRes.data || []);
                    } catch (e) { }
                }

                try {
                    const suRes = await api.get('crm/sales-users/');
                    setSalesUsers(suRes.data || []);
                } catch (e) { }

                try {
                    const stageRes = await api.get('crm/stages/');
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
                    setPipelineStages(stageData);
                } catch (e) { }

                // Check URL Param (Support both Slug and ID for backward compatibility)
                const urlProg = searchParams.get('program') || searchParams.get('p');
                const urlSubProg = searchParams.get('sp');
                const urlCourse = searchParams.get('c');

                if (urlProg) {
                    const progExists = res.data.find(p => p.slug === urlProg || p.id === parseInt(urlProg));
                    if (progExists) {
                        setSelectedProgram(progExists.id.toString());

                        // Valid program found, load its specific sub-programs
                        const subRes = await api.get(`sub-programs/?program=${progExists.id}`);
                        setSubPrograms(subRes.data);

                        let fieldsParam = `program=${progExists.id}`;

                        if (urlSubProg) {
                            setSelectedSubProgram(urlSubProg);
                            fieldsParam = `sub_program=${urlSubProg}`;

                            // Fetch courses for this sub-program
                            const courseRes = await api.get(`courses/?sub_program=${urlSubProg}`);
                            setCourses(courseRes.data);

                            if (urlCourse) {
                                setSelectedCourse(urlCourse);
                                fieldsParam = `course=${urlCourse}`;
                            }
                        }

                        const fieldsRes = await api.get(`forms/fields/?${fieldsParam}&field_group=INITIAL`);
                        const fieldData = Array.isArray(fieldsRes.data) ? fieldsRes.data : (fieldsRes.data?.results || []);
                        setDynamicFields(fieldData.sort((a, b) => a.order - b.order));
                    }
                }
            } catch (err) {
                console.error("Error fetching programs", err);
            }
        };
        fetchProgramsAndInit();
    }, []);

    const fetchStudents = async () => {
        setLoading(true);
        try {
            const params = new URLSearchParams({
                is_active: (!isTrashView).toString(),
                page: studentPage.toString(),
                search: searchTerm
            });

            if (selectedProgram) params.append('program', selectedProgram);
            if (selectedSubProgram) params.append('sub_program', selectedSubProgram);
            if (selectedCourse) params.append('course', selectedCourse);
            if (selectedCampaignFilter) params.append('campaign_id', selectedCampaignFilter);
            if (selectedStageFilter) params.append('lead_status', selectedStageFilter);
            if (selectedAssigneeFilter && selectedStageFilter !== 'DUPLICATE') params.append('assigned_to', selectedAssigneeFilter);
            if (selectedContactedFilter) params.append('contacted', selectedContactedFilter);
            if (hideConverted && !selectedStageFilter) params.append('hide_converted', 'true');
            if (salesSectionFilter && salesSectionFilter !== 'ALL') params.append('sales_section', salesSectionFilter);
            const startDateParam = searchParams.get('start_date');
            const endDateParam = searchParams.get('end_date');
            if (startDateParam) params.append('start_date', startDateParam);
            if (endDateParam) params.append('end_date', endDateParam);

            const res = await api.get(`students/?${params.toString()}`);
            const data = res.data;
            if (data.results) {
                setStudentList(data.results);
                setStudentPagination({
                    count: data.count,
                    next: data.next,
                    previous: data.previous
                });
            } else {
                setStudentList(Array.isArray(data) ? data : []);
                setStudentPagination({ count: data.length, next: null, previous: null });
            }
        } catch (err) {
            console.error("Failed to fetch students", err);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        const token = localStorage.getItem('token');
        setIsAuthenticated(!!token);
    }, []);

    useEffect(() => {
        if (isAuthenticated) {
            const timer = setTimeout(() => {
                fetchStudents();
            }, 500);
            return () => clearTimeout(timer);
        }
    }, [activeTab, isAuthenticated, isTrashView, studentPage, searchTerm, selectedProgram, selectedSubProgram, selectedCourse, selectedCampaignFilter, selectedStageFilter, selectedAssigneeFilter, selectedContactedFilter, hideConverted, salesSectionFilter, searchParams]);

    // Reset pagination on mode change
    useEffect(() => {
        setStudentPage(1);
        setSelectedLeadIds([]);
    }, [isTrashView, searchTerm, selectedProgram, selectedSubProgram, selectedCourse, selectedCampaignFilter, selectedStageFilter, selectedAssigneeFilter, selectedContactedFilter, hideConverted, salesSectionFilter, searchParams]);


    // Handle Program Change UI
    const handleProgramChange = (e) => {
        const progId = e.target.value;
        setSelectedProgram(progId);
        setSelectedSubProgram('');
        setSelectedCourse('');
        setSubPrograms([]);
        setCourses([]);
        setDynamicFields([]);
        setDynamicValues({});

        const newParams = new URLSearchParams(searchParams);
        if (progId) {
            newParams.set('program', progId);
        } else {
            newParams.delete('program');
            newParams.delete('p');
        }
        newParams.delete('sp');
        newParams.delete('c');
        setSearchParams(newParams);

        if (progId) {
            loadProgramDetails(progId);
        }
    };


    // Handle SubProgram Change
    const handleSubProgramChange = async (e) => {
        const subId = e.target.value;
        setSelectedSubProgram(subId);
        setSelectedCourse('');
        setCourses([]);
        setDynamicFields([]);

        // Update URL
        const newParams = new URLSearchParams(searchParams);
        if (subId) {
            newParams.set('sp', subId);
        } else {
            newParams.delete('sp');
        }
        newParams.delete('c');
        setSearchParams(newParams);

        if (subId) {
            try {
                const res = await api.get(`courses/?sub_program=${subId}`);
                setCourses(res.data);
                fetchDynamicFields('sub_program', subId);
            } catch (err) {
                console.error(err);
            }
        } else {
            // Revert to program fields
            fetchDynamicFields('program', selectedProgram);
        }
    };

    const handleCourseChange = async (e) => {
        const courseId = e.target.value;
        setSelectedCourse(courseId);
        setDynamicFields([]);

        // Update URL
        const newParams = new URLSearchParams(searchParams);
        if (courseId) {
            newParams.set('c', courseId);
        } else {
            newParams.delete('c');
        }
        setSearchParams(newParams);

        if (courseId) {
            fetchDynamicFields('course', courseId);
        } else if (selectedSubProgram) {
            fetchDynamicFields('sub_program', selectedSubProgram);
        } else {
            fetchDynamicFields('program', selectedProgram);
        }
    };

    const fetchDynamicFields = async (param, id) => {
        try {
            const res = await api.get(`forms/fields/?${param}=${id}&field_group=INITIAL`);
            const data = Array.isArray(res.data) ? res.data : (res.data?.results || []);
            const sorted = data.sort((a, b) => a.order - b.order);
            setDynamicFields(sorted);
        } catch (err) {
            console.error(err);
        }
    };

    const handleInputChange = (e) => {
        setFormData({ ...formData, [e.target.name]: e.target.value });
    };

    const handleDynamicChange = (e, fieldId) => {
        setDynamicValues({ ...dynamicValues, [fieldId]: e.target.value });
    };

    const isFieldVisible = (field) => {
        if (!field.conditional_rule || !field.conditional_rule.depends_on) return true;
        const triggerValue = dynamicValues[field.conditional_rule.depends_on];
        if (!triggerValue) return false;

        if (typeof triggerValue === 'string' && typeof field.conditional_rule.value === 'string') {
            return triggerValue.trim().toLowerCase() === field.conditional_rule.value.trim().toLowerCase();
        }
        return triggerValue == field.conditional_rule.value;
    };

    const handleDynamicFileChange = async (e, fieldId) => {
        const file = e.target.files[0];
        if (!file) return;

        let processedFile = file;
        if (file.type.startsWith('image/')) {
            processedFile = await compressImage(file, { maxWidth: 1024, maxHeight: 1024, quality: 0.7 });
        }

        if (processedFile.size > 10 * 1024 * 1024) {
            alert(`File "${processedFile.name}" is too large even after compression. Max limit is 10MB.`);
            e.target.value = '';
            return;
        }
        setFiles(prev => ({ ...prev, [fieldId]: processedFile }));
    };

    const handleTxnChange = (e) => {
        setTransactionData({ ...transactionData, [e.target.name]: e.target.value });
    };

    const handleBulkFileChange = (e) => {
        setBulkFile(e.target.files[0]);
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setLoading(true);
        setMessage(null);

        const data = new FormData();
        data.append('program_type', selectedProgram);
        if (selectedSubProgram) data.append('sub_program', selectedSubProgram);
        if (selectedCourse) data.append('course', selectedCourse);

        // Map recognized dynamic fields to the core Student requirements
        const coreFieldsMap = {
            'first name': 'first_name',
            'full name': 'first_name',
            'name': 'first_name',
            'last name': 'last_name',
            'mobile': 'mobile',
            'mob': 'mobile',
            'phone': 'mobile',
            'contact': 'mobile',
            'whatsapp': 'mobile',
            'email': 'email',
            'dob': 'dob',
            'date of birth': 'dob',
            'gender': 'gender',
            'marital status': 'marital_status'
        };

        let foundFirstName = '';
        let foundMobile = '';

        dynamicFields.filter(isFieldVisible).forEach(field => {
            const val = dynamicValues[field.id];
            if (val) {
                const label = field.label.toLowerCase().trim();
                const coreKey = coreFieldsMap[label] || Object.keys(coreFieldsMap).find(k => label.includes(k));

                if (coreKey && coreFieldsMap[coreKey]) {
                    data.append(coreFieldsMap[coreKey], val);
                    if (coreFieldsMap[coreKey] === 'first_name') foundFirstName = val;
                    if (coreFieldsMap[coreKey] === 'mobile') foundMobile = val;
                } else if (coreFieldsMap[label]) {
                    data.append(coreFieldsMap[label], val);
                    if (coreFieldsMap[label] === 'first_name') foundFirstName = val;
                    if (coreFieldsMap[label] === 'mobile') foundMobile = val;
                }
            }
        });

        if (!foundFirstName) data.append('first_name', 'Student');
        if (!foundMobile) data.append('mobile', '0000000000');

        data.append('dynamic_values', JSON.stringify(dynamicValues));
        data.append('is_active', 'true');
        if (formData.campaign_id) {
            data.append('campaign', formData.campaign_id);
        }
        if (formData.assigned_to) {
            data.append('assigned_to', formData.assigned_to);
        }

        // Handle dynamic files
        Object.keys(files).forEach(fieldId => {
            // Check if the fieldId corresponds to a dynamic field that is a file type
            const field = dynamicFields.filter(isFieldVisible).find(f => f.id === parseInt(fieldId) && f.field_type === 'file');
            if (field) {
                data.append(`dynamic_file_${fieldId}`, files[fieldId]);
            }
        });

        const txnId = dynamicValues[dynamicFields.find(f => f.label === 'Transaction ID')?.id];
        const txnAmt = dynamicValues[dynamicFields.find(f => f.label === 'Amount')?.id];

        if (txnId || txnAmt) {
            data.append('transaction_details', JSON.stringify({
                transaction_id: txnId || '',
                amount: txnAmt || ''
            }));
        }

        try {
            await api.post('students/', data, {
                headers: { 'Content-Type': 'multipart/form-data' }
            });
            setMessage({ type: 'success', text: 'Application submitted successfully! Welcome to the family.' });

            // Re-fetch list and clear form
            fetchStudents();
            setFormData({
                first_name: '', last_name: '', father_husband_name: '', mother_name: '',
                email: '', mobile: '', dob: '', gender: '', marital_status: '',
                perm_address: '', perm_city: '', perm_district: '', perm_state: '', perm_pincode: '',
                corr_address: '', corr_city: '', corr_district: '', corr_state: '', corr_pincode: '',
            });
            setDynamicValues({});
            setFiles({});
            setTransactionData({ amount: '', transaction_id: '', transaction_link: '' });
            setSelectedProgram('');
            setSelectedSubProgram('');
            setSelectedCourse('');
            setSubPrograms([]);
            setCourses([]);
        } catch (err) {
            console.error("Submission Error:", err);
            let errorMsg = 'Failed to submit application. Please check your inputs.';
            if (err.response?.data) {
                const data = err.response.data;
                if (typeof data === 'string') {
                    errorMsg = data;
                } else if (data.detail) {
                    errorMsg = data.detail;
                } else if (typeof data === 'object') {
                    // Extract first validation error: { "mobile": ["error message"] }
                    const firstError = Object.values(data).flat()[0];
                    if (firstError) errorMsg = firstError;
                }
            }
            setMessage({ type: 'error', text: errorMsg });
        } finally {
            setLoading(false);
        }
    };

    const handleDelete = async (id) => {
        if (!window.confirm("Move this application to trash?")) return;
        try {
            await api.delete(`students/${id}/`);
            setStudentList(prev => prev.filter(s => s.id !== id));
            setStudentPagination(prev => ({ ...prev, count: Math.max(0, (prev.count || 0) - 1) }));
            setMessage({ type: 'success', text: 'Moved to trash' });
            fetchStudents();
        } catch (err) {
            console.error(err);
            setMessage({ type: 'error', text: 'Delete failed' });
        }
    };

    const handleRestore = async (id) => {
        try {
            await api.post(`students/${id}/restore/`);
            setStudentList(prev => prev.filter(s => s.id !== id));
            setStudentPagination(prev => ({ ...prev, count: Math.max(0, (prev.count || 0) - 1) }));
            setMessage({ type: 'success', text: 'Application restored' });
            fetchStudents();
        } catch (err) {
            console.error(err);
            setMessage({ type: 'error', text: err.response?.data?.detail || 'Restore failed' });
        }
    };

    const handlePermanentDelete = async (id) => {
        if (!window.confirm("Permanently delete this student? This cannot be undone.")) return;
        try {
            await api.post(`students/${id}/permanent_delete/`);
            setStudentList(prev => prev.filter(s => s.id !== id));
            setStudentPagination(prev => ({ ...prev, count: Math.max(0, (prev.count || 0) - 1) }));
            setMessage({ type: 'success', text: 'Permanently deleted' });
            fetchStudents();
        } catch (err) {
            console.error(err);
            setMessage({ type: 'error', text: err.response?.data?.detail || 'Permanent delete failed' });
        }
    };

    const handleEditClick = async (student) => {
        setEditingStudent(student);

        // Map dynamic values list to a simple id-value object
        const dynVals = {};
        student.dynamic_values_list?.forEach(v => {
            if (v.field) dynVals[v.field] = v.value;
        });

        // Initialize form data with existing program/course IDs
        setEditFormData({
            first_name: student.first_name,
            last_name: student.last_name,
            mobile: student.mobile,
            email: student.email,
            assigned_to: student.assigned_to,
            program_type: student.program_type,
            sub_program: student.sub_program,
            course: student.course,
            dynamic_values: dynVals
        });
        const currentStage = findMatchingStage(student.lead_status, pipelineStages, student.lead_stage_id, student.lead_status_display);
        setEditWorkFields({
            lead_status: currentStage ? String(currentStage.id || currentStage.name) : String(student.lead_status || ''),
            cre_update: student.cre_update || '',
        });

        // Pre-fetch cascaded options for the current student
        try {
            if (student.program_type) {
                const subRes = await api.get(`sub-programs/?program=${student.program_type}`);
                setEditSubPrograms(subRes.data);
            }
            if (student.sub_program) {
                const courseRes = await api.get(`courses/?sub_program=${student.sub_program}`);
                setEditCourses(courseRes.data);
            }
        } catch (err) {
            console.error("Failed to pre-fetch edit options", err);
        }
    };

    const handleEditProgramChange = async (e) => {
        const progId = e.target.value;
        setEditFormData(prev => ({ ...prev, program_type: progId, sub_program: '', course: '' }));
        setEditSubPrograms([]);
        setEditCourses([]);

        if (progId) {
            try {
                const res = await api.get(`sub-programs/?program=${progId}`);
                setEditSubPrograms(res.data);
            } catch (err) { console.error(err); }
        }
    };

    const handleEditSubProgramChange = async (e) => {
        const subId = e.target.value;
        setEditFormData(prev => ({ ...prev, sub_program: subId, course: '' }));
        setEditCourses([]);

        if (subId) {
            try {
                const res = await api.get(`courses/?sub_program=${subId}`);
                setEditCourses(res.data);
            } catch (err) { console.error(err); }
        }
    };

    const handleEditDynamicChange = (fieldId, value) => {
        setEditFormData(prev => ({
            ...prev,
            dynamic_values: {
                ...prev.dynamic_values,
                [fieldId]: value
            }
        }));
    };

    const handleUpdateStudent = async (e) => {
        e.preventDefault();
        setLoading(true);
        try {
            if (isWorkingAccessEdit) {
                // Working access: send only status / notes, and only what changed (the server rejects anything else)
                const originalStage = findMatchingStage(editingStudent.lead_status, pipelineStages, editingStudent.lead_stage_id, editingStudent.lead_status_display);
                const originalStatus = originalStage ? String(originalStage.id || originalStage.name) : String(editingStudent.lead_status || '');
                const workPayload = {};
                if (editWorkFields.lead_status && editWorkFields.lead_status !== originalStatus) {
                    workPayload.lead_status = editWorkFields.lead_status;
                }
                if ((editWorkFields.cre_update || '') !== (editingStudent.cre_update || '')) {
                    workPayload.cre_update = editWorkFields.cre_update;
                }
                if (Object.keys(workPayload).length === 0) {
                    setEditingStudent(null);
                    return;
                }
                await api.patch(`students/${editingStudent.id}/`, workPayload);
                await fetchStudents();
                setEditingStudent(null);
                setMessage({ type: 'success', text: 'Lead updated' });
                return;
            }
            // Send dynamic_values as JSON string if needed, or directly as object
            const payload = {
                ...editFormData,
                dynamic_values: JSON.stringify(editFormData.dynamic_values)
            };
            // Send assigned_to only when the user actually changed the owner (the select gives a string)
            const originalOwner = editingStudent.assigned_to ?? null;
            const newOwner = editFormData.assigned_to === '' || editFormData.assigned_to === undefined
                ? null
                : editFormData.assigned_to;
            if (String(originalOwner ?? '') === String(newOwner ?? '')) {
                delete payload.assigned_to;
            }
            await api.patch(`students/${editingStudent.id}/`, payload);

            // Re-fetch list with all active filters and update pagination count
            await fetchStudents();

            setEditingStudent(null);
            setMessage({ type: 'success', text: 'Application updated' });
        } catch (err) {
            console.error(err);
            const detail = err.response?.data?.detail || err.response?.data?.error;
            setMessage({ type: 'error', text: detail ? `Update failed: ${detail}` : 'Update failed' });
        } finally {
            setLoading(false);
        }
    };

    const handleBulkUpload = async (e) => {
        e.preventDefault();
        if (!bulkFile) return;

        const bulkData = new FormData();
        bulkData.append('file', bulkFile);
        if (formData.campaign_id) {
            bulkData.append('campaign_id', formData.campaign_id);
        }
        setLoading(true);
        setBulkResponse(null);

        try {
            const res = await api.post('bulk/upload-students/', bulkData, {
                headers: { 'Content-Type': 'multipart/form-data' }
            });
            setBulkResponse(res.data);
            setMessage({ type: 'success', text: `Processed with ${res.data.success_count} successes.` });
        } catch (err) {
            console.error(err);
            const errorMsg = err.response?.data?.error || "Bulk upload failed";
            setMessage({ type: 'error', text: errorMsg });
        } finally {
            setLoading(false);
        }
    };

    // Simplified conditional rendering - basically if subprograms exist, show them.
    const hasSubPrograms = subPrograms.length > 0;
    const hasCourses = courses.length > 0;

    // Create Lead Modal State
    const [showCreateModal, setShowCreateModal] = useState(false);
    const [createFormData, setCreateFormData] = useState({
        first_name: '',
        last_name: '',
        mobile: '',
        email: '',
        assigned_to: '',
        program_type: '',
        sub_program: '',
        course: '',
        cre_update: '',
        dynamic_values: {}
    });
    const [createSubPrograms, setCreateSubPrograms] = useState([]);
    const [createCourses, setCreateCourses] = useState([]);
    const [createDynamicFields, setCreateDynamicFields] = useState([]);
    const [creatingLead, setCreatingLead] = useState(false);

    const handleOpenCreateModal = () => {
        setCreateFormData({
            first_name: '',
            last_name: '',
            mobile: '',
            email: '',
            assigned_to: authUser?.id || '',
            program_type: '',
            sub_program: '',
            course: '',
            cre_update: '',
            dynamic_values: {}
        });
        setCreateSubPrograms([]);
        setCreateCourses([]);
        setCreateDynamicFields([]);
        setShowCreateModal(true);
    };

    const fetchCreateDynamicFields = async (param, id) => {
        try {
            const res = await api.get(`forms/fields/?${param}=${id}&field_group=INITIAL`);
            const data = Array.isArray(res.data) ? res.data : (res.data?.results || []);
            const sorted = data.sort((a, b) => a.order - b.order);
            setCreateDynamicFields(sorted);
        } catch (err) {
            console.error("Failed to load form fields", err);
        }
    };

    const handleCreateProgramChange = async (e) => {
        const progId = e.target.value;
        setCreateFormData(prev => ({ ...prev, program_type: progId, sub_program: '', course: '', dynamic_values: {} }));
        setCreateSubPrograms([]);
        setCreateCourses([]);
        setCreateDynamicFields([]);

        if (progId) {
            try {
                const subRes = await api.get(`sub-programs/?program=${progId}`);
                setCreateSubPrograms(subRes.data);
                fetchCreateDynamicFields('program', progId);
            } catch (err) { console.error(err); }
        }
    };

    const handleCreateSubProgramChange = async (e) => {
        const subId = e.target.value;
        setCreateFormData(prev => ({ ...prev, sub_program: subId, course: '' }));
        setCreateCourses([]);

        if (subId) {
            try {
                const res = await api.get(`courses/?sub_program=${subId}`);
                setCreateCourses(res.data);
                fetchCreateDynamicFields('sub_program', subId);
            } catch (err) { console.error(err); }
        } else if (createFormData.program_type) {
            fetchCreateDynamicFields('program', createFormData.program_type);
        }
    };

    const handleCreateCourseChange = (e) => {
        const courseId = e.target.value;
        setCreateFormData(prev => ({ ...prev, course: courseId }));
        if (courseId) {
            fetchCreateDynamicFields('course', courseId);
        } else if (createFormData.sub_program) {
            fetchCreateDynamicFields('sub_program', createFormData.sub_program);
        } else if (createFormData.program_type) {
            fetchCreateDynamicFields('program', createFormData.program_type);
        }
    };

    const handleCreateDynamicChange = (fieldId, value) => {
        setCreateFormData(prev => ({
            ...prev,
            dynamic_values: {
                ...prev.dynamic_values,
                [fieldId]: value
            }
        }));
    };

    const handleCreateLeadSubmit = async (e) => {
        e.preventDefault();
        setCreatingLead(true);

        const newLeadStage = pipelineStages.find(s => s.name?.toLowerCase().includes('new')) || pipelineStages[0];
        const payload = {
            first_name: createFormData.first_name,
            last_name: createFormData.last_name || '',
            mobile: createFormData.mobile,
            email: createFormData.email || '',
            program_type: createFormData.program_type,
            ...(newLeadStage ? { lead_status: String(newLeadStage.id) } : {}),
            is_active: true
        };

        if (createFormData.sub_program) {
            payload.sub_program = createFormData.sub_program;
        }
        if (createFormData.course) {
            payload.course = createFormData.course;
        }
        if (createFormData.assigned_to) {
            payload.assigned_to = createFormData.assigned_to;
        } else if (authUser?.role === 'SALES') {
            payload.assigned_to = authUser.id;
        }
        if (createFormData.cre_update) {
            payload.cre_update = createFormData.cre_update;
        }
        if (createFormData.dynamic_values && Object.keys(createFormData.dynamic_values).length > 0) {
            payload.dynamic_values = createFormData.dynamic_values;
        }

        try {
            await api.post('students/', payload);
            setShowCreateModal(false);
            setToast({ title: "Success", description: "New lead created successfully.", type: 'success' });
            setTimeout(() => setToast(null), 3000);
            fetchStudents();
        } catch (error) {
            console.error("Failed to create lead", error);
            let errorMsg = "Failed to create lead. Please check your inputs.";
            if (error.response?.data) {
                const data = error.response.data;
                if (typeof data === 'string') {
                    errorMsg = data;
                } else if (data.detail) {
                    errorMsg = data.detail;
                } else if (typeof data === 'object') {
                    const firstError = Object.values(data).flat()[0];
                    if (firstError) errorMsg = firstError;
                }
            }
            setToast({ title: "Error", description: errorMsg, type: 'error' });
            setTimeout(() => setToast(null), 4000);
        } finally {
            setCreatingLead(false);
        }
    };

    // Filtered Students
    const filteredStudents = studentList;

    

    return (
        <div className="min-h-screen w-full bg-slate-50 py-6 px-4 sm:px-6 lg:px-8 font-sans">
            <div className="max-w-6xl mx-auto w-full">
                <motion.div
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="text-center mb-8"
                >
                    <h1 className="text-2xl md:text-3xl font-bold text-slate-800 tracking-tight mb-2">
                        {activeTab === 'single' || activeTab === 'bulk' ? 'Student Enrollment' :
                            activeTab === 'kanban' || activeTab === 'list' ? 'Sales Pipeline & Leads' :
                                activeTab === 'dashboard' ? 'Sales Dashboard' :
                                    activeTab === 'assigned-tasks' ? 'Tasks Management' :
                                        activeTab === 'reminders' || activeTab === 'tasks' ? 'Reminders & Follow-ups' :
                                            activeTab === 'reports' ? 'Team Performance Reports' :
                                                activeTab === 'analytics' ? 'Call Analytics' :
                                                    activeTab === 'campaigns' ? 'Marketing Campaigns' : 'Sales Management'}
                    </h1>
                    <p className="text-xs text-slate-500 max-w-xl mx-auto">
                        {activeTab === 'single' || activeTab === 'bulk' ? 'Join our community of learners and achievers. Please fill out the form below to begin your journey.' :
                            activeTab === 'assigned-tasks' ? 'Monitor, assign, and track multi-lead tasks distributed to BDE executives.' :
                                activeTab === 'reminders' || activeTab === 'tasks' ? 'Set reminders, follow-up alerts, and track upcoming scheduled actions.' :
                                    activeTab === 'campaigns' ? 'Manage your marketing sources, track budgets, and analyze lead generation.' :
                                        activeTab === 'reports' ? 'View performance metrics, track call recordings, and review individual sales rep activity.' :
                                            activeTab === 'analytics' ? 'Detailed overview of incoming and outgoing calls, durations, and employee telephonic performance.' :
                                                'Manage and track your leads, interactions, and sales processes effectively.'}
                    </p>
                </motion.div>

                {/* Bulk Assign Modal */}
                <AnimatePresence>
                    {showBulkAssignModal && (
                        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4">
                            <motion.div
                                initial={{ opacity: 0, scale: 0.95 }}
                                animate={{ opacity: 1, scale: 1 }}
                                exit={{ opacity: 0, scale: 0.95 }}
                                className="bg-white rounded-2xl shadow-xl w-full max-w-sm overflow-hidden"
                            >
                                <div className="p-4 border-b border-slate-100 flex justify-between items-center bg-slate-50">
                                    <h3 className="font-bold text-slate-800">Bulk Assign Leads</h3>
                                    <button onClick={() => setShowBulkAssignModal(false)} className="text-slate-400 hover:text-slate-600">
                                        <X size={20} />
                                    </button>
                                </div>
                                <div className="p-6">
                                    <p className="text-xs text-slate-500 mb-4">You are assigning {selectedLeadIds.length} lead(s) to a sales representative.</p>
                                    <div className="mb-6">
                                        <label className="text-xs font-semibold text-slate-600 mb-1.5 block">Select Assignee</label>
                                        <select
                                            className="w-full px-3 py-2 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-sm text-slate-700 shadow-sm appearance-none"
                                            value={bulkAssignTo}
                                            onChange={(e) => setBulkAssignTo(e.target.value)}
                                        >
                                            <option value="">Select a sales rep...</option>
                                            {salesUsers.map(u => (
                                                <option key={u.id} value={u.id}>{u.name || `${u.first_name} ${u.last_name}`}</option>
                                            ))}
                                        </select>
                                    </div>
                                    <div className="flex justify-end gap-3">
                                        <button
                                            onClick={() => setShowBulkAssignModal(false)}
                                            className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition-colors"
                                        >
                                            Cancel
                                        </button>
                                        <button
                                            onClick={handleBulkAssign}
                                            disabled={!bulkAssignTo}
                                            className={`px-4 py-2 text-xs font-semibold text-white rounded-lg transition-colors ${bulkAssignTo ? 'bg-indigo-600 hover:bg-indigo-700' : 'bg-indigo-300 cursor-not-allowed'}`}
                                        >
                                            Assign Leads
                                        </button>
                                    </div>
                                </div>
                            </motion.div>
                        </div>
                    )}
                </AnimatePresence>

                {/* Assign as Task Modal */}
                <AnimatePresence>
                    {showAssignTaskModal && (
                        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4">
                            <motion.div
                                initial={{ opacity: 0, scale: 0.95 }}
                                animate={{ opacity: 1, scale: 1 }}
                                exit={{ opacity: 0, scale: 0.95 }}
                                className="bg-white rounded-2xl shadow-xl w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]"
                            >
                                <div className="p-4 border-b border-slate-100 flex justify-between items-center bg-slate-50">
                                    <h3 className="font-bold text-slate-800 flex items-center gap-2">
                                        <CheckSquare className="text-indigo-600" size={18} />
                                        Assign as Task
                                    </h3>
                                    <button
                                        onClick={() => {
                                            if (creatingTask) return;
                                            setShowAssignTaskModal(false);
                                            setTransferOwnership(false);
                                        }}
                                        className="text-slate-400 hover:text-slate-600"
                                    >
                                        <X size={20} />
                                    </button>
                                </div>
                                <div className="p-6 overflow-y-auto space-y-4">
                                    {taskError && (
                                        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700 flex items-center gap-2">
                                            <AlertCircle size={14} />
                                            {taskError}
                                        </div>
                                    )}

                                    {/* Task Name */}
                                    <div>
                                        <label className="text-xs font-semibold text-slate-700 block mb-1.5">
                                            Task Name *
                                        </label>
                                        <input
                                            type="text"
                                            placeholder="e.g. Follow-up - Not Answering Leads"
                                            value={taskName}
                                            onChange={(e) => setTaskName(e.target.value)}
                                            disabled={creatingTask}
                                            className="w-full px-3 py-2 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-sm text-slate-800 shadow-sm"
                                        />
                                    </div>

                                    {/* Selected Leads */}
                                    <div>
                                        <div className="flex justify-between items-center mb-1.5">
                                            <label className="text-xs font-semibold text-slate-700">
                                                Selected Leads ({selectedLeadIds.length})
                                            </label>
                                            {canTransferOwnership && transferOwnership ? (
                                                <span className="text-[11px] font-semibold text-amber-600">Ownership will move to the assignee</span>
                                            ) : (
                                                <span className="text-[11px] text-slate-400">Original ownership remains intact</span>
                                            )}
                                        </div>
                                        <div className="max-h-40 overflow-y-auto border border-slate-200 rounded-lg p-2.5 bg-slate-50 divide-y divide-slate-100 space-y-1">
                                            {selectedLeadIds.map(leadId => {
                                                const lead = studentList.find(s => s.id === leadId);
                                                return (
                                                    <div key={leadId} className="flex items-center justify-between py-1 text-xs">
                                                        <span className="font-semibold text-slate-800">
                                                            {lead ? `${lead.first_name || ''} ${lead.last_name || ''}`.trim() || `Lead #${leadId}` : `Lead #${leadId}`}
                                                        </span>
                                                        <span className="font-mono text-[10px] text-slate-500 bg-white px-2 py-0.5 rounded border border-slate-200">
                                                            {lead?.crm_student_id || `#${leadId}`}
                                                        </span>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    </div>

                                    {/* Assign to BDE Executive */}
                                    <div>
                                        <label className="text-xs font-semibold text-slate-700 block mb-1.5">
                                            Assign to BDE Executive *
                                        </label>
                                        <select
                                            className="w-full px-3 py-2 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-sm text-slate-700 shadow-sm appearance-none"
                                            value={taskAssignee}
                                            onChange={(e) => setTaskAssignee(e.target.value)}
                                            disabled={creatingTask}
                                        >
                                            <option value="">Select BDE executive...</option>
                                            {salesUsers.map(u => (
                                                <option key={u.id} value={u.id}>
                                                    {u.name || `${u.first_name} ${u.last_name}`.trim() || u.username}
                                                </option>
                                            ))}
                                        </select>
                                    </div>

                                    {canTransferOwnership && (
                                        <TransferOwnershipOption
                                            checked={transferOwnership}
                                            onChange={setTransferOwnership}
                                            disabled={creatingTask}
                                        />
                                    )}

                                    <div className="flex justify-end gap-3 pt-3 border-t border-slate-100">
                                        <button
                                            type="button"
                                            onClick={() => { setShowAssignTaskModal(false); setTransferOwnership(false); }}
                                            disabled={creatingTask}
                                            className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition-colors"
                                        >
                                            Cancel
                                        </button>
                                        <button
                                            type="button"
                                            onClick={handleCreateLeadTask}
                                            disabled={creatingTask || !taskName.trim() || !taskAssignee || selectedLeadIds.length === 0}
                                            className={`px-4 py-2 text-xs font-semibold text-white rounded-lg transition-colors ${taskName.trim() && taskAssignee && !creatingTask && selectedLeadIds.length > 0
                                                ? 'bg-indigo-600 hover:bg-indigo-700 shadow-sm'
                                                : 'bg-indigo-300 cursor-not-allowed'
                                                }`}
                                        >
                                            {creatingTask ? 'Creating Task...' : 'Create Task'}
                                        </button>
                                    </div>
                                </div>
                            </motion.div>
                        </div>
                    )}
                </AnimatePresence>

                <AnimatePresence>
                    {toast && (
                        <motion.div
                            initial={{ opacity: 0, y: -20 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0, y: -20 }}
                            className="fixed top-8 left-1/2 -translate-x-1/2 z-[100] px-4 py-2 rounded-lg bg-slate-900 text-white shadow-md flex items-center gap-2 font-semibold text-xs whitespace-nowrap border border-slate-800 backdrop-blur-md"
                        >
                            <div className="w-5 h-5 rounded-full bg-emerald-500 flex items-center justify-center">
                                <Check size={12} />
                            </div>
                            {toast.message || (toast.title ? `${toast.title}: ${toast.description || ''}` : toast.description)}
                        </motion.div>
                    )}

                    {message && (
                        <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: 'auto' }}
                            exit={{ opacity: 0, height: 0 }}
                            className={`mb-6 p-3 rounded-lg border text-xs ${message.type === 'success' ? 'bg-green-50 border-green-200 text-green-700' : 'bg-red-50 border-red-200 text-red-700'} flex items-center justify-center`}
                        >
                            {message.text}
                        </motion.div>
                    )}
                </AnimatePresence>

                <div className="bg-white rounded-xl shadow-sm overflow-hidden border border-slate-200">
                    {(activeTab === 'list' || activeTab === 'kanban') && isAuthenticated && (
                        <div className="p-4 sm:p-5 border-b border-slate-200 space-y-4">
                            {/* Row 1: Title + Primary Actions */}
                            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                                <div className="flex items-center gap-2 min-w-0">
                                    <h3 className="text-base sm:text-lg font-semibold text-slate-900 truncate">
                                        {isTrashView ? 'Trash Section' : activeTab === 'kanban' ? 'Sales Pipeline' : 'Submitted Applications'}
                                    </h3>
                                    {activeTab === 'list' && (
                                        <span className="shrink-0 text-[11px] font-semibold text-slate-600 bg-slate-100 px-2 py-0.5 rounded-full">
                                            {studentPagination.count}
                                        </span>
                                    )}
                                </div>

                                <div className="flex items-center gap-2">
                                    <button
                                        onClick={handleOpenCreateModal}
                                        className={`${TB_BTN} flex-1 sm:flex-none bg-indigo-600 text-white hover:bg-indigo-700 shadow-sm`}
                                    >
                                        <Plus size={14} /> New Lead
                                    </button>
                                    {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.add) && (
                                        <button
                                            onClick={() => setActiveTab('bulk')}
                                            className={`${TB_BTN} flex-1 sm:flex-none bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 shadow-sm`}
                                        >
                                            <Upload size={14} /> Bulk Upload
                                        </button>
                                    )}
                                    {activeTab === 'list' && (
                                        <button
                                            onClick={handleExportLeads}
                                            className={`${TB_BTN} flex-1 sm:flex-none bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 shadow-sm`}
                                        >
                                            <Download size={14} /> Export CSV
                                        </button>
                                    )}
                                </div>
                            </div>

                            {/* Row 2: Filters (left) | View toggles (right) */}
                            <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-2">
                                {/* Filters */}
                                <div className="grid grid-cols-2 sm:flex sm:flex-wrap items-center gap-2 min-w-0">
                                    <select value={selectedProgram} onChange={handleProgramChange} className={`${TB_SELECT} ${selectedProgram ? TB_SELECT_ACTIVE : ''}`}>
                                        <option value="">All Programs</option>
                                        {programs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                                    </select>

                                    {selectedProgram && (
                                        <select value={selectedSubProgram} onChange={handleSubProgramChange} className={`${TB_SELECT} ${selectedSubProgram ? TB_SELECT_ACTIVE : ''}`}>
                                            <option value="">All Categories</option>
                                            {subPrograms.map(sp => <option key={sp.id} value={sp.id}>{sp.name}</option>)}
                                        </select>
                                    )}

                                    {selectedSubProgram && (
                                        <select value={selectedCourse} onChange={handleCourseChange} className={`${TB_SELECT} ${selectedCourse ? TB_SELECT_ACTIVE : ''}`}>
                                            <option value="">All Courses</option>
                                            {courses.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                                        </select>
                                    )}

                                    <select
                                        value={selectedStageFilter === 'DUPLICATE' ? '' : selectedStageFilter}
                                        onChange={(e) => setSelectedStageFilter(e.target.value)}
                                        disabled={selectedStageFilter === 'DUPLICATE'}
                                        className={`${TB_SELECT} ${selectedStageFilter && selectedStageFilter !== 'DUPLICATE' ? TB_SELECT_ACTIVE : ''} disabled:opacity-50 disabled:cursor-not-allowed`}
                                    >
                                        <option value="">All Stages</option>
                                        {pipelineStages.map(stage => (
                                            <option key={stage.id} value={stage.id || stage.name}>{stage.name}</option>
                                        ))}
                                    </select>

                                    <select value={selectedAssigneeFilter} onChange={(e) => setSelectedAssigneeFilter(e.target.value)} className={`${TB_SELECT} ${selectedAssigneeFilter ? TB_SELECT_ACTIVE : ''}`}>
                                        <option value="">All Sales Reps</option>
                                        <option value="unassigned">Unassigned</option>
                                        {salesUsers.map(u => (
                                            <option key={u.id} value={u.id}>
                                                {u.name || (u.first_name ? `${u.first_name} ${u.last_name || ''}`.trim() : u.username || `User #${u.id}`)}
                                            </option>
                                        ))}
                                    </select>

                                    <select value={salesSectionFilter} onChange={(e) => setSalesSectionFilter(e.target.value)} className={`${TB_SELECT} ${salesSectionFilter && salesSectionFilter !== 'ALL' ? TB_SELECT_ACTIVE : ''}`}>
                                        <option value="ALL">All Sections</option>
                                        <option value="CAREER_ACADEMY">Career Academy</option>
                                        <option value="REGULAR">Regular</option>
                                    </select>

                                    {campaigns.length > 0 && (
                                        <select value={selectedCampaignFilter} onChange={(e) => setSelectedCampaignFilter(e.target.value)} className={`${TB_SELECT} ${selectedCampaignFilter ? TB_SELECT_ACTIVE : ''}`}>
                                            <option value="">All Campaigns</option>
                                            {campaigns
                                                .filter(c => !salesSectionFilter || salesSectionFilter === 'ALL' || !c.section || c.section === 'BOTH' || c.section.toUpperCase() === salesSectionFilter.toUpperCase())
                                                .map(c => (
                                                    <option key={c.id} value={c.id}>{c.name}</option>
                                                ))}
                                        </select>
                                    )}

                                    <select
                                        value={leadDatePreset}
                                        onChange={handleLeadDatePresetChange}
                                        title="Created date"
                                        className={`${TB_SELECT} ${leadDatePreset ? TB_SELECT_ACTIVE : ''}`}
                                    >
                                        {LEAD_DATE_PRESETS.map(p => (
                                            <option key={p.value || 'any'} value={p.value}>
                                                {p.value ? p.label : 'Created: Any time'}
                                            </option>
                                        ))}
                                    </select>

                                    {leadDatePreset === 'custom' && (
                                        <div className="col-span-2 sm:col-span-1 flex items-center gap-1.5">
                                            <input
                                                type="date"
                                                title="Created from"
                                                aria-label="Created from"
                                                max={urlEndDate || undefined}
                                                className={TB_DATE}
                                                value={urlStartDate}
                                                onChange={(e) => setLeadDateParams(e.target.value, urlEndDate)}
                                            />
                                            <span className="text-xs text-slate-400">to</span>
                                            <input
                                                type="date"
                                                title="Created to"
                                                aria-label="Created to"
                                                min={urlStartDate || undefined}
                                                className={TB_DATE}
                                                value={urlEndDate}
                                                onChange={(e) => setLeadDateParams(urlStartDate, e.target.value)}
                                            />
                                        </div>
                                    )}

                                    {(selectedProgram || selectedSubProgram || selectedCourse || selectedCampaignFilter || selectedStageFilter || selectedAssigneeFilter || selectedContactedFilter || searchTerm || searchParams.get('start_date') || searchParams.get('end_date') || datePresetChoice === 'custom' || (salesSectionFilter && salesSectionFilter !== 'ALL')) && (
                                        <button
                                            onClick={() => {
                                                setSelectedProgram('');
                                                setSelectedSubProgram('');
                                                setSelectedCourse('');
                                                setSelectedCampaignFilter('');
                                                setSubPrograms([]);
                                                setCourses([]);
                                                setSelectedStageFilter('');
                                                setSelectedAssigneeFilter('');
                                                setSelectedContactedFilter('');
                                                setSalesSectionFilter('');
                                                setSearchTerm('');
                                                setDatePresetChoice('');
                                                const newParams = new URLSearchParams(searchParams);
                                                newParams.delete('program');
                                                newParams.delete('p');
                                                newParams.delete('sp');
                                                newParams.delete('c');
                                                newParams.delete('start_date');
                                                newParams.delete('end_date');
                                                setSearchParams(newParams);
                                                setStudentPage(1);
                                            }}
                                            className="col-span-2 sm:col-span-1 inline-flex items-center justify-center gap-1 h-9 px-2 text-xs font-semibold text-slate-500 hover:text-rose-600 whitespace-nowrap"
                                        >
                                            <X size={13} /> Clear
                                            {selectedContactedFilter && <span className="ml-1 text-[10px] bg-emerald-100 text-emerald-700 px-1.5 py-0.5 rounded-full">Contacted</span>}
                                        </button>
                                    )}
                                </div>

                                {/* View toggles */}
                                <div className="flex items-center gap-2 shrink-0 overflow-x-auto">
                                    <button
                                        onClick={() => setHideConverted(!hideConverted)}
                                        className={`${TB_CHIP} ${hideConverted ? 'bg-indigo-50 border-indigo-200 text-indigo-700' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}
                                    >
                                        {hideConverted && <Check size={13} />} Hide enrolled
                                    </button>

                                    {(authUser?.role === 'SUPER_ADMIN' || authUser?.role === 'ADMIN' || authUser?.is_superuser || ['SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD', 'SALES'].includes(authUser?.role)) && (
                                        <button
                                            onClick={() => {
                                                if (selectedStageFilter === 'DUPLICATE') {
                                                    setSelectedStageFilter('');
                                                } else {
                                                    setHideConverted(false);
                                                    setSelectedStageFilter('DUPLICATE');
                                                }
                                            }}
                                            className={`${TB_CHIP} ${selectedStageFilter === 'DUPLICATE' ? 'bg-rose-50 border-rose-200 text-rose-700' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}
                                        >
                                            <Copy size={13} /> Duplicates
                                        </button>
                                    )}

                                    <button
                                        onClick={() => setIsTrashView(!isTrashView)}
                                        className={`${TB_CHIP} ${isTrashView ? 'bg-rose-50 border-rose-200 text-rose-700' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}
                                    >
                                        <Trash2 size={13} /> {isTrashView ? 'Exit trash' : 'Trash'}
                                    </button>
                                </div>
                            </div>

                            {/* Row 3: Full-width search */}
                            <div className="relative w-full">
                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={15} />
                                <input
                                    type="text"
                                    placeholder="Search by name, mobile, email or student ID..."
                                    value={searchTerm}
                                    onChange={(e) => setSearchTerm(e.target.value)}
                                    className="h-10 w-full pl-9 pr-9 rounded-lg bg-white border border-slate-200 hover:border-slate-300 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 outline-none text-sm shadow-sm"
                                />
                                {searchTerm && (
                                    <button
                                        onClick={() => setSearchTerm('')}
                                        className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-slate-600"
                                        title="Clear search"
                                    >
                                        <X size={14} />
                                    </button>
                                )}
                            </div>
                        </div>
                    )}

                    {activeTab === 'list' && isAuthenticated ? (
                        <div>
                            {/* Single Dedicated Selected Leads Bulk Action Banner above Table */}
                            {selectedLeadIds.length > 0 && (
                                <div className="bg-indigo-50/90 border-b border-indigo-100 px-4 sm:px-6 py-2.5 flex items-center justify-between flex-wrap gap-3 text-xs">
                                    <div className="flex items-center gap-2">
                                        <span className="w-2 h-2 rounded-full bg-indigo-600 animate-pulse"></span>
                                        <span className="font-semibold text-indigo-900">
                                            {selectedLeadIds.length} lead{selectedLeadIds.length > 1 ? 's' : ''} selected
                                        </span>
                                    </div>
                                    <div className="flex items-center gap-2.5 flex-wrap">
                                        {/* Action 1: Assign to Sales Rep */}
                                        <div className="flex items-center gap-1.5">
                                            <select
                                                value={bulkAssignTo}
                                                onChange={(e) => setBulkAssignTo(e.target.value)}
                                                className="bg-white border border-indigo-200 rounded-lg text-xs text-slate-700 px-2.5 py-1.5 outline-none shadow-xs focus:border-indigo-500 font-medium max-w-[180px]"
                                            >
                                                <option value="">Assign to Sales Rep...</option>
                                                {salesUsers.map(user => (
                                                    <option key={user.id} value={user.id}>
                                                        {user.name || (user.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user.username || `User #${user.id}`)}
                                                    </option>
                                                ))}
                                            </select>
                                            <button
                                                onClick={handleBulkAssign}
                                                disabled={!bulkAssignTo || isAssigningBulk}
                                                className="px-3.5 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap shadow-xs"
                                            >
                                                {isAssigningBulk ? 'Assigning...' : 'Assign'}
                                            </button>
                                        </div>

                                        {/* Action 2: Assign as Task (Super Admin, Admin, and Team Leads) */}
                                        {canAssignTasks && (
                                            <button
                                                onClick={() => {
                                                    setShowAssignTaskModal(true);
                                                    setTaskName('');
                                                    setTaskAssignee('');
                                                    setTaskError('');
                                                    setTransferOwnership(false);
                                                }}
                                                className="flex items-center gap-1.5 px-3.5 py-1.5 bg-white hover:bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-semibold rounded-lg transition-colors shadow-xs whitespace-nowrap cursor-pointer"
                                                title="Assign selected leads as a task to a BDE executive"
                                            >
                                                <CheckSquare size={13} className="text-indigo-600" />
                                                Assign as Task
                                            </button>
                                        )}

                                        <button
                                            onClick={() => setSelectedLeadIds([])}
                                            className="text-xs text-slate-500 hover:text-slate-800 px-2.5 py-1.5 rounded-lg hover:bg-white/80 transition-colors font-medium"
                                        >
                                            Clear Selection
                                        </button>
                                    </div>
                                </div>
                            )}
                            {/* Desktop View Table (hidden on mobile) */}
                            <div className="hidden md:block overflow-x-auto">
                                <table className="w-full text-left border-collapse min-w-[1000px]">
                                    <thead>
                                        <tr className="bg-slate-50 border-b border-slate-200">
                                            <th className="px-6 py-3 w-10">
                                                <input
                                                    type="checkbox"
                                                    checked={(filteredStudents || []).filter(s => s.lead_status !== 'DUPLICATE').length > 0 && selectedLeadIds.length === (filteredStudents || []).filter(s => s.lead_status !== 'DUPLICATE').length}
                                                    onChange={toggleAllLeads}
                                                    className="w-4 h-4 text-indigo-600 rounded border-slate-300 focus:ring-indigo-500 cursor-pointer"
                                                />
                                            </th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Student</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Contact</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Program</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Application Info</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Assigned To</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Amount</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Transaction ID</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">Status</th>
                                            <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider text-right">Action</th>
                                        </tr>
                                    </thead>
                                    <tbody className="text-xs divide-y divide-slate-100">
                                        {loading ? (
                                            <tr><td colSpan="8" className="px-6 py-8 text-center text-slate-400 font-medium">Loading records...</td></tr>
                                        ) : filteredStudents.length > 0 ? (
                                            filteredStudents.map((student) => {
                                                const isDuplicate = student.lead_status === 'DUPLICATE';
                                                return (
                                                    <tr
                                                        key={student.id}
                                                        className={`transition-colors ${isDuplicate
                                                            ? 'bg-rose-50 text-rose-950 font-medium border-l-4 border-rose-500 hover:bg-rose-100/75'
                                                            : selectedLeadIds.includes(student.id)
                                                                ? 'bg-indigo-50/30 hover:bg-slate-50/50'
                                                                : 'hover:bg-slate-50/50'
                                                            }`}
                                                    >
                                                        <td
                                                            className="px-6 py-3.5 cursor-pointer"
                                                            onClick={(e) => {
                                                                if (!isDuplicate && e.target.tagName !== 'INPUT') {
                                                                    toggleLeadSelection(student.id);
                                                                }
                                                            }}
                                                        >
                                                            <input
                                                                type="checkbox"
                                                                disabled={isDuplicate}
                                                                title={isDuplicate ? "Duplicate leads cannot be assigned" : "Select lead"}
                                                                checked={selectedLeadIds.includes(student.id)}
                                                                onChange={() => toggleLeadSelection(student.id)}
                                                                className="w-4 h-4 text-indigo-600 rounded border-slate-300 focus:ring-indigo-500 disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
                                                            />
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="flex items-center gap-2">
                                                                <div className="w-7 h-7 shrink-0 rounded-full bg-indigo-50 flex items-center justify-center text-indigo-700 font-semibold text-[10px]">
                                                                    {(student.first_name?.[0] || '')}{(student.last_name?.[0] || '')}
                                                                </div>
                                                                <div>
                                                                    <div
                                                                        className="font-semibold text-slate-900 hover:text-indigo-600 cursor-pointer transition-colors"
                                                                        onClick={() => setSelectedStudentProfile(student)}
                                                                    >
                                                                        {student.first_name} {student.last_name}
                                                                    </div>
                                                                    <div className="text-[10px] text-slate-400">ID: {student.crm_student_id || student.id}</div>
                                                                    {student.campaign_name && (
                                                                        <div className="mt-1">
                                                                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200 text-[10px] font-semibold">
                                                                                {student.campaign_name}
                                                                            </span>
                                                                        </div>
                                                                    )}
                                                                </div>
                                                            </div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="text-slate-700 font-medium flex items-center gap-1">
                                                                <span>{student.mobile}</span>
                                                                {student.mobile && (
                                                                    <SmartfloCallButton leadId={student.id} variant="icon" assignedTo={student.assigned_to ?? null} />
                                                                )}
                                                            </div>
                                                            <div className="text-[10px] text-slate-400">{student.email}</div>
                                                            <div className="text-[10px] text-slate-500">Available time: {student.preferred_contact_time || '—'}</div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="font-semibold text-slate-800">{student.program_name}</div>
                                                            <div className="text-[10px] text-slate-500">{student.sub_program_name || student.course_name || student.lms_course_names || '-'}</div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="max-w-[200px] space-y-1">
                                                                {student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').slice(0, 3).map(val => (
                                                                    <div key={val.id} className="text-[10px] leading-tight flex gap-1 truncate">
                                                                        <span className="font-semibold text-slate-400 shrink-0">{val.field_label}:</span>
                                                                        <span className="text-slate-600 truncate">{val.value}</span>
                                                                    </div>
                                                                ))}
                                                                {student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').length > 3 && (
                                                                    <div className="text-[10px] text-indigo-500 font-semibold italic">
                                                                        +{student.dynamic_values_list.filter(v => v.value && v.value.trim() !== '').length - 3} more...
                                                                    </div>
                                                                )}
                                                                {!student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').length && (
                                                                    <span className="text-[10px] text-slate-300 italic">No custom data</span>
                                                                )}
                                                            </div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="text-slate-700 text-xs">{student.assigned_to_name || '-'}</div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="font-semibold text-slate-900">₹{student.total_paid || 0}</div>
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            <div className="font-medium text-slate-800">{student.transactions_list?.[0]?.transaction_id || '-'}</div>
                                                            {student.transactions_list?.length > 1 && (
                                                                <div className="text-[10px] text-indigo-500 font-semibold mt-1">+{student.transactions_list.length - 1} more</div>
                                                            )}
                                                        </td>
                                                        <td className="px-6 py-3.5">
                                                            {student.transactions_list?.length > 0 || student.is_paid ? (
                                                                <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-green-50 text-green-700 text-[10px] font-medium">
                                                                    Paid
                                                                </span>
                                                            ) : (
                                                                <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] font-medium">
                                                                    Pending
                                                                </span>
                                                            )}
                                                        </td>
                                                        <td className="px-6 py-3.5 text-right">
                                                            <div className="flex items-center justify-end gap-1.5">
                                                                <button
                                                                    onClick={() => setSelectedStudentProfile(student)}
                                                                    className="p-1.5 bg-indigo-50 text-indigo-600 rounded-md hover:bg-indigo-100 transition-all"
                                                                    title="View Profile"
                                                                >
                                                                    <FileText size={14} />
                                                                </button>

                                                                {!isTrashView ? (
                                                                    <>
                                                                        {(authUser?.role === 'SUPER_ADMIN' || authUser?.role === 'ADMIN' || authUser?.role === 'SALES' || authUser?.permissions?.SALES?.edit || authUser?.permissions?.CRM_LEADS_TABLE?.edit) && (
                                                                            <button
                                                                                onClick={() => handleEditClick(student)}
                                                                                className="p-1.5 bg-amber-50 text-amber-600 rounded-md hover:bg-amber-100 transition-all"
                                                                                title="Edit"
                                                                            >
                                                                                <Edit2 size={14} />
                                                                            </button>
                                                                        )}
                                                                        {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.delete) && (
                                                                            <button
                                                                                onClick={() => handleDelete(student.id)}
                                                                                className="p-1.5 bg-rose-50 text-rose-600 rounded-md hover:bg-rose-100 transition-all"
                                                                                title="Move to Trash"
                                                                            >
                                                                                <Trash2 size={14} />
                                                                            </button>
                                                                        )}
                                                                    </>
                                                                ) : (
                                                                    <>
                                                                        {(authUser?.role === 'SUPER_ADMIN' || authUser?.role === 'ADMIN' || authUser?.role === 'SALES' || authUser?.permissions?.SALES?.edit || authUser?.permissions?.CRM_LEADS_TABLE?.edit) && (
                                                                            <button
                                                                                onClick={() => handleRestore(student.id)}
                                                                                className="p-1.5 bg-green-50 text-green-600 rounded-md hover:bg-green-100 transition-all"
                                                                                title="Restore"
                                                                            >
                                                                                <RotateCcw size={14} />
                                                                            </button>
                                                                        )}
                                                                        {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.delete) && (
                                                                            <button
                                                                                onClick={() => handlePermanentDelete(student.id)}
                                                                                className="p-1.5 bg-red-600 text-white rounded-md hover:bg-red-700 transition-all"
                                                                                title="Delete Permanently"
                                                                            >
                                                                                <Trash size={14} />
                                                                            </button>
                                                                        )}
                                                                    </>
                                                                )}
                                                            </div>
                                                        </td>
                                                    </tr>
                                                );
                                            })
                                        ) : (
                                            <tr><td colSpan="8" className="px-6 py-8 text-center text-slate-400 font-medium">No applications found.</td></tr>
                                        )}
                                    </tbody>
                                </table>
                            </div>

                            {/* Mobile Card View (shown only on small screens) */}
                            <div className="md:hidden divide-y divide-slate-100">
                                {loading ? (
                                    <div className="p-6 text-center text-slate-400 font-medium">Loading records...</div>
                                ) : filteredStudents.length > 0 ? (
                                    filteredStudents.map((student) => {
                                        const isDuplicate = student.lead_status === 'DUPLICATE';
                                        return (
                                            <div key={student.id} className={`p-4 transition-colors ${isDuplicate ? 'bg-rose-50 hover:bg-rose-100/75 border-l-4 border-rose-500' : 'hover:bg-slate-50/50'}`}>
                                                {/* Top Header Row: Avatar, Name, Status */}
                                                <div className="flex items-start justify-between gap-3 mb-3">
                                                    <div className="flex items-center gap-2.5">
                                                        <input
                                                            type="checkbox"
                                                            disabled={isDuplicate}
                                                            checked={selectedLeadIds.includes(student.id)}
                                                            onChange={() => toggleLeadSelection(student.id)}
                                                            className="w-4 h-4 text-indigo-600 rounded border-slate-300 focus:ring-indigo-500 disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
                                                        />
                                                        <div className="w-9 h-9 shrink-0 rounded-full bg-indigo-50 flex items-center justify-center text-indigo-700 font-semibold text-xs">
                                                            {(student.first_name?.[0] || '')}{(student.last_name?.[0] || '')}
                                                        </div>
                                                        <div>
                                                            <div
                                                                className="font-semibold text-slate-900 hover:text-indigo-600 cursor-pointer transition-colors text-sm"
                                                                onClick={() => setSelectedStudentProfile(student)}
                                                            >
                                                                {student.first_name} {student.last_name}
                                                            </div>
                                                            <div className="text-[10px] text-slate-400 font-medium">ID: {student.crm_student_id || student.id}</div>
                                                            <div className="text-[10px] text-slate-500">Available time: {student.preferred_contact_time || '—'}</div>
                                                            {student.campaign_name && (
                                                                <div className="mt-1">
                                                                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200 text-[10px] font-semibold">
                                                                        {student.campaign_name}
                                                                    </span>
                                                                </div>
                                                            )}
                                                        </div>
                                                    </div>
                                                    <div>
                                                        {student.transactions_list?.length > 0 || student.is_paid ? (
                                                            <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-green-50 text-green-700 text-[10px] font-semibold">
                                                                Paid
                                                            </span>
                                                        ) : (
                                                            <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[10px] font-semibold">
                                                                Pending
                                                            </span>
                                                        )}
                                                    </div>
                                                </div>

                                                {/* Details Grid */}
                                                <div className="grid grid-cols-2 gap-3 text-xs mb-4 bg-slate-50/60 p-3 rounded-lg border border-slate-100">
                                                    <div>
                                                        <div className="text-[10px] text-slate-400 font-medium uppercase tracking-wider mb-0.5">Contact</div>
                                                        <div className="text-slate-700 font-semibold">{student.mobile}</div>
                                                        <div className="text-[10px] text-slate-500 break-all">{student.email}</div>
                                                    </div>
                                                    <div>
                                                        <div className="text-[10px] text-slate-400 font-medium uppercase tracking-wider mb-0.5">Program</div>
                                                        <div className="text-slate-800 font-semibold truncate">{student.program_name}</div>
                                                        <div className="text-[10px] text-slate-500 truncate">{student.sub_program_name || student.course_name || student.lms_course_names || '-'}</div>
                                                    </div>
                                                    <div>
                                                        <div className="text-[10px] text-slate-400 font-medium uppercase tracking-wider mb-0.5">Payment</div>
                                                        <div className="text-slate-900 font-semibold">₹{student.total_paid || 0}</div>
                                                        <div className="text-[10px] text-slate-500 truncate" title={student.transactions_list?.[0]?.transaction_id}>
                                                            Txn: {student.transactions_list?.[0]?.transaction_id || '-'}
                                                            {student.transactions_list?.length > 1 && ` (+${student.transactions_list.length - 1})`}
                                                        </div>
                                                    </div>
                                                    <div>
                                                        <div className="text-[10px] text-slate-400 font-medium uppercase tracking-wider mb-0.5">Custom Fields</div>
                                                        <div className="space-y-0.5 max-w-full">
                                                            {student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').slice(0, 2).map(val => (
                                                                <div key={val.id} className="text-[10px] leading-tight flex gap-1 truncate">
                                                                    <span className="font-semibold text-slate-400 shrink-0">{val.field_label}:</span>
                                                                    <span className="text-slate-600 truncate">{val.value}</span>
                                                                </div>
                                                            ))}
                                                            {student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').length > 2 && (
                                                                <div className="text-[10px] text-indigo-500 font-semibold italic">
                                                                    +{student.dynamic_values_list.filter(v => v.value && v.value.trim() !== '').length - 2} more...
                                                                </div>
                                                            )}
                                                            {!student.dynamic_values_list?.filter(v => v.value && v.value.trim() !== '').length && (
                                                                <span className="text-[10px] text-slate-400 italic">No custom data</span>
                                                            )}
                                                        </div>
                                                    </div>
                                                </div>

                                                {/* Action Buttons Row */}
                                                <div className="flex items-center justify-end gap-2">
                                                    <button
                                                        onClick={() => setSelectedStudentProfile(student)}
                                                        className="flex items-center justify-center gap-1.5 px-3 py-1.5 bg-indigo-50 text-indigo-600 rounded-lg hover:bg-indigo-100 transition-all text-xs font-semibold flex-1"
                                                    >
                                                        <FileText size={14} />
                                                        Profile
                                                    </button>

                                                    {!isTrashView ? (
                                                        <>
                                                            {(authUser?.role === 'SUPER_ADMIN' || authUser?.role === 'ADMIN' || authUser?.role === 'SALES' || authUser?.permissions?.SALES?.edit || authUser?.permissions?.CRM_LEADS_TABLE?.edit) && (
                                                                <button
                                                                    onClick={() => handleEditClick(student)}
                                                                    className="flex items-center justify-center gap-1.5 px-3 py-1.5 bg-amber-50 text-amber-600 rounded-lg hover:bg-amber-100 transition-all text-xs font-semibold flex-1"
                                                                >
                                                                    <Edit2 size={14} />
                                                                    Edit
                                                                </button>
                                                            )}
                                                            {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.delete) && (
                                                                <button
                                                                    onClick={() => handleDelete(student.id)}
                                                                    className="p-2 bg-rose-50 text-rose-600 rounded-lg hover:bg-rose-100 transition-all"
                                                                    title="Move to Trash"
                                                                >
                                                                    <Trash2 size={14} />
                                                                </button>
                                                            )}
                                                        </>
                                                    ) : (
                                                        <>
                                                            {(authUser?.role === 'SUPER_ADMIN' || authUser?.role === 'ADMIN' || authUser?.role === 'SALES' || authUser?.permissions?.SALES?.edit || authUser?.permissions?.CRM_LEADS_TABLE?.edit) && (
                                                                <button
                                                                    onClick={() => handleRestore(student.id)}
                                                                    className="flex items-center justify-center gap-1.5 px-3 py-1.5 bg-green-50 text-green-600 rounded-lg hover:bg-green-100 transition-all text-xs font-semibold flex-1"
                                                                >
                                                                    <RotateCcw size={14} />
                                                                    Restore
                                                                </button>
                                                            )}
                                                            {(authUser?.role === 'SUPER_ADMIN' || authUser?.permissions?.SALES?.delete) && (
                                                                <button
                                                                    onClick={() => handlePermanentDelete(student.id)}
                                                                    className="p-2 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-all"
                                                                    title="Delete Permanently"
                                                                >
                                                                    <Trash size={14} />
                                                                </button>
                                                            )}
                                                        </>
                                                    )}
                                                </div>
                                            </div>
                                        );
                                    })
                                ) : (
                                    <div className="p-6 text-center text-slate-400 font-medium">No applications found.</div>
                                )}
                            </div>

                            {/* Footer / Pagination Toolbar */}
                            <div className="px-6 py-4 bg-slate-50 border-t border-slate-200 flex flex-col sm:flex-row items-center justify-between gap-4">
                                <div className="flex items-center gap-2">
                                    <span className="w-1.5 h-1.5 rounded-full bg-indigo-500" />
                                    <p className="text-xs text-slate-500 font-medium">
                                        Showing <span className="text-slate-900 font-semibold">{filteredStudents.length}</span> of <span className="text-slate-900 font-semibold">{studentPagination.count}</span> applications
                                    </p>
                                </div>
                                <div className="flex gap-2 w-full sm:w-auto">
                                    <button
                                        onClick={() => setStudentPage(p => Math.max(1, p - 1))}
                                        disabled={!studentPagination.previous || loading}
                                        className="px-3.5 py-1.5 bg-white border border-slate-200 rounded-lg text-xs font-semibold text-slate-700 disabled:opacity-50 transition-colors hover:bg-slate-50 shadow-sm flex-1 sm:flex-initial"
                                    >
                                        Previous
                                    </button>
                                    <button
                                        onClick={() => setStudentPage(p => p + 1)}
                                        disabled={!studentPagination.next || loading}
                                        className="px-3.5 py-1.5 bg-indigo-600 border border-indigo-600 rounded-lg text-xs font-semibold text-white disabled:opacity-50 transition-colors hover:bg-indigo-700 shadow-sm flex-1 sm:flex-initial"
                                    >
                                        Next
                                    </button>
                                </div>
                            </div>
                        </div>
                    ) : activeTab === 'dashboard' && isAuthenticated ? (
                        <div className="bg-slate-50 min-h-[500px]">
                            <CRMDashboard
                                onStatClick={async (type, value, title, extraParams = {}) => {
                                    if (type === 'single') {
                                        try {
                                            const res = await api.get(`students/${value}/`);
                                            setSelectedStudentProfile(res.data);
                                        } catch (e) {
                                            console.error("Failed to load student profile", e);
                                        }
                                        return;
                                    }
                                    // Open Stat Modal
                                    setStatModalConfig({
                                        type,
                                        value,
                                        title: title || (type === 'stage' ? value : 'Leads'),
                                        ...extraParams
                                    });
                                }}
                                onBdeClick={(id, start, end) => {
                                    setSelectedBdeId(id);
                                    setSelectedBdeDates({ start: start || '', end: end || '' });
                                }}
                                sectionFilter={salesSectionFilter}
                                setSectionFilter={setSalesSectionFilter}
                            />
                        </div>
                    ) : activeTab === 'assigned-tasks' && isAuthenticated ? (
                        <div className="bg-slate-50 min-h-[500px]">
                            <LeadTasksManagement
                                onLeadClick={(student) => {
                                    setSelectedStudentProfile(student);
                                }}
                            />
                        </div>
                    ) : (activeTab === 'reminders' || activeTab === 'tasks') && isAuthenticated ? (
                        <div className="bg-slate-50 min-h-[500px]">
                            <CRMTasks />
                        </div>
                    ) : activeTab === 'campaigns' && isAuthenticated ? (
                        authUser?.role === 'SALES' && !(['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(authUser?.role) || authUser?.is_manager) ? (
                            <div className="p-8 text-center text-slate-500 bg-white rounded-2xl border border-slate-200 m-6">
                                <h3 className="text-base font-bold text-slate-800">Access Restricted</h3>
                                <p className="text-xs text-slate-500 mt-1">BDE executives do not need Campaigns access. Please visit the Tasks section to view and manage your assigned tasks.</p>
                            </div>
                        ) : (
                            <div className="bg-slate-50 min-h-[500px]">
                                <CRMCampaigns
                                    onLeadClick={(student) => {
                                        setSelectedStudentProfile(student);
                                    }}
                                />
                            </div>
                        )
                    ) : activeTab === 'reports' && isAuthenticated ? (
                        <div className="bg-slate-50 min-h-[500px]">
                            <TeamReports onBdeClick={(id, start, end) => {
                                setSelectedBdeId(id);
                                setSelectedBdeDates({ start: start || '', end: end || '' });
                            }} />
                        </div>
                    ) : activeTab === 'analytics' && isAuthenticated ? (
                        <div className="bg-slate-50 min-h-[500px]">
                            <CallAnalyticsDashboard />
                        </div>
                    ) : activeTab === 'kanban' && isAuthenticated ? (
                        <div className="p-4 sm:p-6 bg-slate-50 min-h-[500px]">
                            <KanbanBoard
                                program={selectedProgram}
                                subProgram={selectedSubProgram}
                                course={selectedCourse}
                                campaignId={selectedCampaignFilter}
                                stageFilter={selectedStageFilter}
                                assigneeFilter={selectedAssigneeFilter}
                                contactedFilter={selectedContactedFilter}
                                isTrashView={isTrashView}
                                startDate={searchParams.get('start_date') || ''}
                                endDate={searchParams.get('end_date') || ''}
                                searchTerm={searchTerm}
                                hideConverted={hideConverted}
                                salesSection={salesSectionFilter}
                            />
                        </div>
                    ) : activeTab === 'bulk' && isAuthenticated ? (
                        <div className="p-6">
                            <div className="max-w-md mx-auto text-center">
                                <div className="w-12 h-12 bg-indigo-50 rounded-lg flex items-center justify-center mx-auto mb-4">
                                    <svg className="w-6 h-6 text-indigo-600" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" /></svg>
                                </div>
                                <h3 className="text-base font-semibold text-slate-900 mb-1">Upload Student Data</h3>
                                <p className="text-xs text-slate-500 mb-6">Upload your CSV or Excel file to process multiple student records at once.</p>

                                <form onSubmit={handleBulkUpload} className="space-y-4">
                                    <div className="relative border border-dashed border-slate-200 rounded-xl p-6 hover:border-indigo-500 transition-colors bg-slate-50/50">
                                        <input
                                            type="file"
                                            onChange={handleBulkFileChange}
                                            accept=".csv, .xlsx, .xls"
                                            className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
                                            required
                                        />
                                        <div className="text-center">
                                            <p className="text-xs font-semibold text-slate-700">
                                                {bulkFile ? bulkFile.name : "Click to upload or drag and drop"}
                                            </p>
                                            <p className="text-[10px] text-slate-500 mt-1">XLSX, CSV up to 10MB</p>
                                        </div>
                                    </div>

                                    <div>
                                        <select
                                            className="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg text-xs outline-none focus:border-indigo-500"
                                            value={formData.campaign_id}
                                            onChange={(e) => setFormData(prev => ({ ...prev, campaign_id: e.target.value }))}
                                        >
                                            <option value="">No Campaign (Organic/Legacy)</option>
                                            {campaigns.filter(c => c.status === 'ACTIVE').map(c => (
                                                <option key={c.id} value={c.id}>{c.name}</option>
                                            ))}
                                        </select>
                                    </div>

                                    <button
                                        type="submit"
                                        disabled={loading || !bulkFile}
                                        className="w-full py-2 bg-indigo-600 text-white rounded-lg text-xs font-semibold hover:bg-indigo-700 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                                    >
                                        {loading ? 'Processing...' : 'Start Upload'}
                                    </button>
                                </form>

                                {bulkResponse && (
                                    <div className="mt-6 text-left bg-slate-50 rounded-lg p-4 border border-slate-200">
                                        <h4 className="text-xs font-bold text-slate-900 mb-1.5 font-sans">Results</h4>
                                        <p className="text-xs text-green-600 font-semibold">✓ {bulkResponse.success_count} records processed successfully</p>
                                        {bulkResponse.errors?.length > 0 && (
                                            <div className="mt-3">
                                                <p className="text-xs text-red-600 font-bold mb-1.5">Errors ({bulkResponse.errors.length})</p>
                                                <ul className="list-disc list-inside text-[10px] text-red-500 space-y-1 max-h-32 overflow-y-auto">
                                                    {bulkResponse.errors.map((err, i) => <li key={i}>{err}</li>)}
                                                </ul>
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                        </div>
                    ) : (
                        <form onSubmit={handleSubmit} className="p-6">
                            {/* Step 1: Program Selection */}
                            <div className="mb-6">
                                <h3 className="text-sm font-semibold text-slate-800 mb-4 flex items-center">
                                    <span className="w-6 h-6 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center mr-2 text-xs font-bold">1</span>
                                    Program Selection
                                </h3>
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
                                    {(!isPublicView || !selectedProgram) ? (
                                        <SelectField
                                            label="Select Program"
                                            value={selectedProgram}
                                            onChange={handleProgramChange}
                                            options={programs}
                                            required
                                        />
                                    ) : (
                                        <div className="flex flex-col">
                                            <label className="text-xs font-semibold text-slate-600 mb-1.5">Selected Program</label>
                                            <div className="px-3 py-1.5 rounded-lg bg-slate-50 border border-slate-200 text-slate-800 font-semibold text-xs">
                                                {programs.find(p => p.id === parseInt(selectedProgram))?.name}
                                            </div>
                                        </div>
                                    )}


                                    {hasSubPrograms && (
                                        <SelectField
                                            label="Select Category / Sub-Program"
                                            value={selectedSubProgram}
                                            onChange={handleSubProgramChange}
                                            options={subPrograms}
                                            required
                                        />
                                    )}

                                    {hasCourses && (
                                        <SelectField
                                            label="Select Course/Subject"
                                            value={selectedCourse}
                                            onChange={handleCourseChange}
                                            options={courses}
                                            required
                                        />
                                    )}

                                    {subPrograms.length > 0 && (
                                        <div className="flex flex-col">
                                            <label className="text-xs font-semibold text-slate-600 mb-1.5">Sub-Program / Category <span className="text-red-500">*</span></label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm appearance-none"
                                                    value={formData.sub_program || ''}
                                                    onChange={(e) => setFormData(prev => ({ ...prev, sub_program: e.target.value }))}
                                                    required
                                                >
                                                    <option value="">-- Select Category --</option>
                                                    {subPrograms.map(sp => (
                                                        <option key={sp.id} value={sp.id}>{sp.name}</option>
                                                    ))}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                    )}

                                    {courses.length > 0 && (
                                        <div className="flex flex-col">
                                            <label className="text-xs font-semibold text-slate-600 mb-1.5">Course / Subject <span className="text-red-500">*</span></label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm appearance-none"
                                                    value={formData.course_id || ''}
                                                    onChange={(e) => setFormData(prev => ({ ...prev, course_id: e.target.value }))}
                                                    required
                                                >
                                                    <option value="">-- Select Course --</option>
                                                    {courses.map(c => (
                                                        <option key={c.id} value={c.id}>{c.name}</option>
                                                    ))}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                </div>
                            </div>

                            {/* Student Form (Fully Dynamic) */}
                            {selectedProgram && (
                                <motion.div
                                    initial={{ opacity: 0 }}
                                    animate={{ opacity: 1 }}
                                    className="space-y-6"
                                >
                                    <hr className="border-slate-100" />

                                    {/* Application Form (Fully Dynamic) */}
                                    <div>
                                        <h3 className="text-sm font-semibold text-slate-800 mb-4 flex items-center">
                                            <span className="w-6 h-6 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center mr-2 text-xs font-bold">2</span>
                                            Application Details
                                        </h3>

                                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                            {dynamicFields.filter(isFieldVisible).map(field => (
                                                <div key={field.id} className={field.field_type === 'file' ? 'md:col-span-2' : ''}>
                                                    <label className="text-xs font-semibold text-slate-600 mb-1.5 block">
                                                        {field.label} {field.is_required && <span className="text-red-500">*</span>}
                                                    </label>
                                                    {field.field_type === 'dropdown' ? (
                                                        <div className="relative">
                                                            <select
                                                                className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm appearance-none"
                                                                value={dynamicValues[field.id] || ''}
                                                                onChange={(e) => handleDynamicChange(e, field.id)}
                                                                required={field.is_required}
                                                            >
                                                                <option value="">Select {field.label}</option>
                                                                {field.options?.map(opt => <option key={opt} value={opt}>{opt}</option>)}
                                                            </select>
                                                            <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                                <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                            </div>
                                                        </div>
                                                    ) : field.field_type === 'file' ? (
                                                        <div className="p-3 border border-dashed border-slate-200 rounded-lg hover:border-indigo-400 transition-colors bg-slate-50">
                                                            <input
                                                                type="file"
                                                                onChange={(e) => handleDynamicFileChange(e, field.id)}
                                                                required={field.is_required}
                                                                className="block w-full text-xs text-slate-500 file:mr-3 file:py-1 file:px-2.5 file:rounded-md file:border-0 file:text-[10px] file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
                                                            />
                                                        </div>
                                                    ) : (
                                                        <input
                                                            type={field.field_type}
                                                            placeholder={`Enter ${field.label}`}
                                                            className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm placeholder:text-slate-400"
                                                            value={dynamicValues[field.id] || ''}
                                                            onChange={(e) => handleDynamicChange(e, field.id)}
                                                            required={field.is_required}
                                                        />
                                                    )}
                                                </div>
                                            ))}
                                        </div>
                                    </div>


                                    <div className="pt-4">
                                        <button
                                            type="submit"
                                            disabled={loading}
                                            className="w-full py-2 bg-indigo-600 text-white rounded-lg font-semibold text-xs hover:bg-indigo-700 transition-all disabled:opacity-50"
                                        >
                                            {loading ? <span className="flex items-center justify-center"><svg className="animate-spin -ml-1 mr-2 h-4 w-4 text-white" fill="none" viewBox="0 0 24 24"><circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle><path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg> Submission in progress...</span> : "Submit Application"}
                                        </button>
                                        <p className="text-center text-[10px] text-slate-400 mt-3">By submitting this form, you agree to our terms and conditions.</p>
                                    </div>
                                </motion.div>
                            )}
                        </form>
                    )}
                </div>
            </div>
            {/* Student Profile Modal */}
            {selectedStudentProfile && (() => {
                const callInteractions = interactions.filter(i => i.interaction_type === 'CALL');
                const totalCalls = callInteractions.length;
                const outgoingCalls = callInteractions.filter(i => i.call_direction === 'OUTGOING');
                const incomingCalls = callInteractions.filter(i => i.call_direction === 'INCOMING');
                const totalOutgoingDuration = outgoingCalls.reduce((sum, i) => sum + (i.call_duration || 0), 0);
                const totalIncomingDuration = incomingCalls.reduce((sum, i) => sum + (i.call_duration || 0), 0);
                const totalDuration = totalOutgoingDuration + totalIncomingDuration;
                const connectedCalls = callInteractions.filter(i => i.call_status === 'CONNECTED').length;
                const missedCalls = callInteractions.filter(i => i.call_status === 'MISSED').length;
                const formatSeconds = (seconds) => {
                    const mins = Math.floor(seconds / 60);
                    const secs = seconds % 60;
                    return mins > 0 ? `${mins}m ${secs}s` : `${secs}s`;
                };

                return (
                    <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[60]">
                        <motion.div
                            initial={{ scale: 0.95, opacity: 0 }}
                            animate={{ scale: 1, opacity: 1 }}
                            className="bg-white rounded-xl p-4 sm:p-6 border border-slate-200 w-full max-w-xl shadow-lg max-h-[90vh] overflow-y-auto custom-scrollbar"
                        >
                            <div className="flex justify-between items-start mb-6">
                                <div className="flex items-center gap-3 text-left">
                                    <div className="w-10 h-10 rounded-lg bg-gradient-to-br from-indigo-500 to-violet-500 flex items-center justify-center text-white text-sm font-bold">
                                        {(selectedStudentProfile.first_name?.[0] || '')}{(selectedStudentProfile.last_name?.[0] || '')}
                                    </div>
                                    <div>
                                        <h2 className="text-base font-bold text-slate-900">{selectedStudentProfile.first_name} {selectedStudentProfile.last_name}</h2>
                                        <p className="text-xs text-slate-500 font-medium">{selectedStudentProfile.crm_student_id}</p>
                                    </div>
                                </div>
                                <div className="flex gap-1.5">
                                    <button
                                        onClick={() => {
                                            handleEditClick(selectedStudentProfile);
                                            setSelectedStudentProfile(null);
                                        }}
                                        className="p-1.5 bg-amber-50 text-amber-600 rounded-lg hover:bg-amber-100 transition-all"
                                        title="Edit Profile"
                                    >
                                        <Edit2 size={14} />
                                    </button>
                                    <button
                                        onClick={() => setSelectedStudentProfile(null)}
                                        className="p-1.5 hover:bg-slate-100 rounded-lg transition-colors text-slate-400"
                                    >
                                        <X size={14} />
                                    </button>
                                </div>
                            </div>

                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                {(selectedStudentProfile.lead_status || '').toUpperCase() === 'DUPLICATE' && (
                                    <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                        <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Original Lead Information</h3>
                                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 sm:gap-4">
                                            <div>
                                                <p className="text-[10px] text-slate-500 mb-0.5">Original Campaign</p>
                                                <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.original_campaign_name || 'Not Available'}</p>
                                            </div>
                                            <div>
                                                <p className="text-[10px] text-slate-500 mb-0.5">Original Assigned BDE</p>
                                                <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.original_assigned_bde || 'Not Available'}</p>
                                            </div>
                                        </div>
                                    </div>
                                )}

                                {/* Live Wise LMS Data */}
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <div className="flex justify-between items-center mb-4">
                                        <h3 className="text-[10px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1.5">
                                            <div className="w-1.5 h-1.5 bg-emerald-500 rounded-full animate-pulse" />
                                            Live Wise LMS Status
                                        </h3>
                                        {loadingWise ? (
                                            <div className="w-3.5 h-3.5 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin" />
                                        ) : (
                                            <span className="text-[9px] font-bold text-slate-400 uppercase tracking-wider">Real-time Connection</span>
                                        )}
                                    </div>

                                    {wiseData && !wiseData.error_message ? (
                                        <div className="space-y-4">
                                            {/* Fees */}
                                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                                                <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                                                    <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">Due Balance</p>
                                                    <p className="font-bold text-rose-600 text-sm">₹{wiseData.fee_details?.due_fee || 0}</p>
                                                </div>
                                                <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                                                    <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">Total Paid</p>
                                                    <p className="font-bold text-emerald-600 text-sm">₹{wiseData.fee_details?.paid_fee || 0}</p>
                                                </div>
                                                <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                                                    <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">Attendance</p>
                                                    <p className="font-bold text-slate-700 text-sm">{wiseData.attendance || 0} Sessions</p>
                                                </div>
                                            </div>

                                            {/* Enrolled Courses */}
                                            <div className="text-left">
                                                <p className="text-[10px] font-bold text-slate-500 uppercase tracking-wider mb-2 ml-0.5">Currently Enrolled Wise Batches</p>
                                                <div className="flex flex-wrap gap-1.5">
                                                    {wiseData.enrolled_courses?.length > 0 ? (
                                                        wiseData.enrolled_courses.map(course => (
                                                            <div key={course.id} className="px-2.5 py-1 bg-indigo-50 text-indigo-700 border border-indigo-200 rounded-lg text-xs font-medium flex items-center gap-1.5">
                                                                <div className="w-1 h-1 bg-indigo-400 rounded-full" />
                                                                {course.name}
                                                            </div>
                                                        ))
                                                    ) : (
                                                        <p className="text-slate-400 text-xs italic ml-0.5">No active enrollments found in Wise.</p>
                                                    )}
                                                </div>
                                            </div>
                                        </div>
                                    ) : !loadingWise ? (
                                        <div className="text-center py-4 bg-white/50 rounded-lg border border-dashed border-slate-200">
                                            <p className="text-slate-400 text-xs font-semibold italic">No Live Wise Data for this profile yet.</p>
                                            <p className="text-[9px] text-slate-400 uppercase tracking-wider mt-0.5">Sync might be required or profile is missing LMS ID</p>
                                        </div>
                                    ) : (
                                        <div className="h-16 flex items-center justify-center">
                                            <div className="w-6 h-6 border-2 border-indigo-100 border-t-indigo-600 rounded-full animate-spin" />
                                        </div>
                                    )}
                                </div>

                                {/* Program Info */}
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Enrollment Details</h3>
                                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 sm:gap-4">
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Program</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.program_name}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Sub-Program</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.sub_program_name || '-'}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Course</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.course_name || '-'}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Campaign</p>
                                            <p className="font-semibold text-xs text-purple-700">{selectedStudentProfile.campaign_name ? `📢 ${selectedStudentProfile.campaign_name}` : '-'}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Created By</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.created_by_name || '-'}</p>
                                        </div>
                                    </div>
                                </div>

                                {/* Call Performance Summary */}
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Call Performance Summary</h3>
                                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
                                        <div className="bg-white p-3 rounded-lg border border-slate-200 shadow-xs">
                                            <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">Total Calls</p>
                                            <p className="font-bold text-slate-800 text-sm">{totalCalls}</p>
                                        </div>
                                        <div className="bg-white p-3 rounded-lg border border-slate-200 shadow-xs">
                                            <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">Total Duration</p>
                                            <p className="font-bold text-indigo-600 text-sm">{formatSeconds(totalDuration)}</p>
                                        </div>
                                        <div className="bg-white p-3 rounded-lg border border-slate-200 shadow-xs">
                                            <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">🟢 Connected</p>
                                            <p className="font-bold text-emerald-600 text-sm">{connectedCalls} calls</p>
                                        </div>
                                        <div className="bg-white p-3 rounded-lg border border-slate-200 shadow-xs">
                                            <p className="text-[9px] font-bold text-slate-400 uppercase tracking-wider mb-0.5">🔴 Missed</p>
                                            <p className="font-bold text-rose-600 text-sm">{missedCalls} calls</p>
                                        </div>
                                    </div>
                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs text-slate-600">
                                        <div className="flex justify-between items-center bg-white px-3 py-2 rounded-lg border border-slate-200 shadow-xs">
                                            <span>Outbound/Outgoing:</span>
                                            <strong className="text-slate-800 font-bold">{outgoingCalls.length} calls ({formatSeconds(totalOutgoingDuration)})</strong>
                                        </div>
                                        <div className="flex justify-between items-center bg-white px-3 py-2 rounded-lg border border-slate-200 shadow-xs">
                                            <span>Inbound/Incoming:</span>
                                            <strong className="text-slate-800 font-bold">{incomingCalls.length} calls ({formatSeconds(totalIncomingDuration)})</strong>
                                        </div>
                                    </div>
                                </div>

                                {/* Base Contact Info */}
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <div className="flex justify-between items-center mb-3">
                                        <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Contact Info</h3>
                                        <div className="flex gap-2">
                                            {selectedStudentProfile.mobile && (
                                                <SmartfloCallButton leadId={selectedStudentProfile.id} compact />
                                            )}
                                            {selectedStudentProfile.mobile && (
                                                <a href={`tel:${selectedStudentProfile.mobile}`} title="Call" className="p-1.5 bg-white border border-slate-200 rounded-md text-slate-500 hover:text-indigo-600 hover:border-indigo-200 transition-colors shadow-sm">
                                                    <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 5a2 2 0 012-2h3.28a1 1 0 01.948.684l1.498 4.493a1 1 0 01-.502 1.21l-2.257 1.13a11.042 11.042 0 005.516 5.516l1.13-2.257a1 1 0 011.21-.502l4.493 1.498a1 1 0 01.684.949V19a2 2 0 01-2 2h-1C9.716 21 3 14.284 3 6V5z" /></svg>
                                                </a>
                                            )}
                                            {selectedStudentProfile.mobile && (
                                                <a href={`sms:${selectedStudentProfile.mobile}`} title="SMS" className="p-1.5 bg-white border border-slate-200 rounded-md text-slate-500 hover:text-indigo-600 hover:border-indigo-200 transition-colors shadow-sm">
                                                    <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" /></svg>
                                                </a>
                                            )}
                                            {selectedStudentProfile.mobile && (
                                                <a href={`https://wa.me/${selectedStudentProfile.mobile.replace(/\D/g, '')}`} target="_blank" rel="noopener noreferrer" title="WhatsApp" className="p-1.5 bg-white border border-slate-200 rounded-md text-slate-500 hover:text-green-500 hover:border-green-200 transition-colors shadow-sm">
                                                    <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="currentColor"><path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" /></svg>
                                                </a>
                                            )}
                                            {selectedStudentProfile.email && (
                                                <a href={`mailto:${selectedStudentProfile.email}`} title="Email" className="p-1.5 bg-white border border-slate-200 rounded-md text-slate-500 hover:text-indigo-600 hover:border-indigo-200 transition-colors shadow-sm">
                                                    <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 8l7.89 5.26a2 2 0 002.22 0L21 8M5 19h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" /></svg>
                                                </a>
                                            )}
                                        </div>
                                    </div>
                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 sm:gap-4">
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Mobile</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.mobile || '-'}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Email</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.email || '-'}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] text-slate-500 mb-0.5">Available time</p>
                                            <p className="font-semibold text-xs text-slate-800">{selectedStudentProfile.preferred_contact_time || '—'}</p>
                                        </div>
                                    </div>
                                </div>

                                {/* Dynamic Fields Groups */}
                                <div className="md:col-span-2 space-y-4">
                                    {['INITIAL', 'ACADEMIC'].map(group => {
                                        const groupFields = selectedStudentProfile.dynamic_values_list?.filter(val => val.field_group === group);
                                        if (!groupFields || groupFields.length === 0) return null;

                                        return (
                                            <div key={group} className="text-left">
                                                <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">
                                                    {group === 'INITIAL' ? 'Initial Application (Sales)' : 'Academic/Post-Admission Details'}
                                                </h3>
                                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 sm:gap-4 bg-slate-50 border border-slate-200 p-3 sm:p-4 rounded-xl">
                                                    {groupFields.map((val) => (
                                                        <div key={val.id}>
                                                            <p className="text-[10px] text-slate-500 mb-0.5">{val.field_label}</p>
                                                            <p className="font-semibold text-xs text-slate-800">{val.value || '-'}</p>
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>
                                        );
                                    })}
                                    {!selectedStudentProfile.dynamic_values_list?.length && (
                                        <div className="text-left">
                                            <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Form Details</h3>
                                            <div className="bg-slate-50 border border-slate-200 p-4 rounded-xl">
                                                <p className="text-slate-400 text-xs italic">No custom fields filled.</p>
                                            </div>
                                        </div>
                                    )}
                                </div>

                                {/* Pipeline Status */}
                                <div className="md:col-span-2 text-left bg-indigo-50/50 border border-indigo-100 rounded-xl p-4 mt-2">
                                    <h3 className="text-xs font-bold text-indigo-900 uppercase tracking-wider mb-2">Sales Pipeline Status</h3>
                                    {(() => {
                                        const currentStage = findMatchingStage(pendingPipelineStatus, pipelineStages);
                                        const originalStage = findMatchingStage(
                                            selectedStudentProfile.lead_status,
                                            pipelineStages,
                                            selectedStudentProfile.lead_stage_id,
                                            selectedStudentProfile.lead_status_display
                                        );
                                        const selectValue = currentStage
                                            ? String(currentStage.id || currentStage.name)
                                            : (originalStage && !pendingPipelineStatus
                                                ? String(originalStage.id || originalStage.name)
                                                : String(pendingPipelineStatus || selectedStudentProfile.lead_status || ''));
                                        const currentVal = currentStage ? String(currentStage.id || currentStage.name) : String(pendingPipelineStatus || '');
                                        const originalVal = originalStage
                                            ? String(originalStage.id || originalStage.name)
                                            : String(selectedStudentProfile.lead_status || '');
                                        const hasOptionInStages = pipelineStages.some(
                                            stage => String(stage.id || stage.name) === selectValue
                                        );
                                        const isChanged = Boolean(currentVal) && currentVal !== originalVal;

                                        return (
                                            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
                                                <select
                                                    value={selectValue}
                                                    onChange={(e) => setPendingPipelineStatus(e.target.value)}
                                                    className="flex-1 text-xs font-semibold border border-indigo-200 rounded-lg p-2 bg-white outline-none text-indigo-700 shadow-sm"
                                                >
                                                    {!hasOptionInStages && selectValue && (
                                                        <option value={selectValue}>
                                                            {selectedStudentProfile.lead_status_display || selectValue}
                                                        </option>
                                                    )}
                                                    {pipelineStages.map(stage => (
                                                        <option key={stage.id} value={String(stage.id || stage.name)}>
                                                            {stage.name}
                                                        </option>
                                                    ))}
                                                </select>
                                                <button
                                                    onClick={() => {
                                                        const targetStatus = currentStage
                                                            ? String(currentStage.id || currentStage.name)
                                                            : String(pendingPipelineStatus || '');
                                                        if (targetStatus) {
                                                            handleStatusChange(targetStatus);
                                                        }
                                                    }}
                                                    disabled={!isChanged}
                                                    className={`px-4 py-2 rounded-lg text-xs font-bold transition-colors ${isChanged
                                                        ? 'bg-indigo-600 hover:bg-indigo-700 text-white shadow-sm'
                                                        : 'bg-indigo-200 text-indigo-400 cursor-not-allowed'
                                                        }`}
                                                >
                                                    {isChanged ? 'Save Status' : 'Saved'}
                                                </button>
                                            </div>
                                        );
                                    })()}
                                </div>

                                {/* Meta Lead Quality Feedback Section */}
                                {selectedStudentProfile.meta_lead_id && (
                                    <div className="md:col-span-2 text-left bg-blue-50/50 border border-blue-200 rounded-xl p-4 mt-2">
                                        <div className="flex items-center gap-1.5 mb-2">
                                            <svg className="w-4 h-4 text-blue-600" fill="currentColor" viewBox="0 0 24 24"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z" /></svg>
                                            <h3 className="text-xs font-bold text-blue-900 uppercase tracking-wider">Meta Conversions Feedback</h3>
                                        </div>
                                        <p className="text-[11px] text-blue-800 mb-3">Marking this lead helps Meta optimize your ads for higher quality leads.</p>
                                        <div className="flex gap-2">
                                            <button
                                                onClick={async () => {
                                                    try {
                                                        const res = await api.patch(`crm/leads/${selectedStudentProfile.id}/quality/`, { lead_quality: 'QUALITY' });
                                                        setSelectedStudentProfile(prev => ({ ...prev, lead_quality: 'QUALITY' }));
                                                        alert(res.data?.message || 'Feedback sent to Meta.');
                                                    } catch (e) {
                                                        alert('Failed to send feedback.');
                                                    }
                                                }}
                                                className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold border flex items-center justify-center gap-1.5 transition-colors ${selectedStudentProfile.lead_quality === 'QUALITY'
                                                    ? 'bg-emerald-600 border-emerald-600 text-white'
                                                    : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'
                                                    }`}
                                            >
                                                ✅ Quality Lead
                                            </button>
                                            <button
                                                onClick={async () => {
                                                    try {
                                                        const res = await api.patch(`crm/leads/${selectedStudentProfile.id}/quality/`, { lead_quality: 'FAKE' });
                                                        setSelectedStudentProfile(prev => ({ ...prev, lead_quality: 'FAKE' }));
                                                        alert(res.data?.message || 'Feedback sent to Meta.');
                                                    } catch (e) {
                                                        alert('Failed to send feedback.');
                                                    }
                                                }}
                                                className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold border flex items-center justify-center gap-1.5 transition-colors ${selectedStudentProfile.lead_quality === 'FAKE'
                                                    ? 'bg-rose-600 border-rose-600 text-white'
                                                    : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'
                                                    }`}
                                            >
                                                ❌ Fake / Junk Lead
                                            </button>
                                        </div>
                                        {selectedStudentProfile.lead_quality && selectedStudentProfile.lead_quality !== 'UNKNOWN' && (
                                            <p className="text-[10px] text-slate-500 mt-2 text-center">
                                                Status: <span className="font-semibold">{selectedStudentProfile.lead_quality}</span>
                                            </p>
                                        )}
                                    </div>
                                )}

                                {/* CRE Update */}
                                <div className="md:col-span-2 text-left bg-slate-50 border border-slate-200 rounded-xl p-4 mt-2">
                                    <div className="flex justify-between items-center mb-2">
                                        <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">CRE Update</h3>
                                        {selectedStudentProfile.cre_update && (
                                            <span className="text-[10px] text-emerald-600 bg-emerald-50 px-2 py-0.5 rounded-full font-semibold border border-emerald-200">
                                                Recorded
                                            </span>
                                        )}
                                    </div>
                                    <textarea
                                        value={creUpdate}
                                        onChange={(e) => setCreUpdate(e.target.value)}
                                        placeholder="Enter CRE update..."
                                        rows={3}
                                        className="w-full text-xs p-2.5 border border-slate-200 rounded-lg outline-none focus:border-indigo-400 bg-white text-slate-800 resize-y mb-2.5"
                                    />
                                    <div className="flex justify-between items-center">
                                        <span className="text-[10px] text-slate-400 italic">Optional field</span>
                                        <div className="flex gap-2">
                                            {creUpdate !== (selectedStudentProfile.cre_update || '') && (
                                                <button
                                                    type="button"
                                                    onClick={() => setCreUpdate(selectedStudentProfile.cre_update || '')}
                                                    className="px-3 py-1.5 rounded-lg text-xs font-semibold text-slate-500 hover:bg-slate-200 transition-colors"
                                                >
                                                    Reset
                                                </button>
                                            )}
                                            <button
                                                type="button"
                                                onClick={handleSaveCreUpdate}
                                                disabled={savingCreUpdate}
                                                className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg text-xs font-bold transition-colors shadow-sm flex items-center gap-1.5"
                                            >
                                                {savingCreUpdate ? 'Saving...' : 'Save CRE Update'}
                                            </button>
                                        </div>
                                    </div>
                                </div>

                                {/* Activity Log / Interactions */}
                                <div className="md:col-span-2 text-left bg-slate-50 border border-slate-200 rounded-xl p-4 mt-2">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Activity Timeline</h3>

                                    {/* Log New Activity Form */}
                                    <div className="mb-4 bg-white p-3 rounded-lg border border-slate-200 shadow-sm">
                                        <div className="flex gap-2 mb-2">
                                            <select
                                                value={interactionType}
                                                onChange={(e) => setInteractionType(e.target.value)}
                                                className="text-xs border border-slate-200 rounded-md p-1.5 bg-slate-50 outline-none text-slate-700 font-medium"
                                            >
                                                <option value="NOTE">Log Note</option>
                                                <option value="CALL">Logged Call</option>
                                                <option value="WHATSAPP">WhatsApp Sent</option>
                                                <option value="EMAIL">Email Sent</option>
                                                <option value="MEETING">Meeting Had</option>
                                            </select>
                                        </div>
                                        <textarea
                                            value={interactionNotes}
                                            onChange={(e) => setInteractionNotes(e.target.value)}
                                            placeholder={`What happened during this ${interactionType.toLowerCase()}?`}
                                            className="w-full text-xs p-2 border border-slate-200 rounded-md outline-none focus:border-indigo-400 bg-slate-50 resize-none h-16 mb-2"
                                        />
                                        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2">
                                            <div className="flex items-center gap-2">
                                                <label className="text-[10px] font-bold text-slate-500 uppercase">Follow-up:</label>
                                                <input
                                                    type="datetime-local"
                                                    value={nextFollowupDate}
                                                    onChange={(e) => setNextFollowupDate(e.target.value)}
                                                    className="text-xs p-1.5 border border-slate-200 rounded-md outline-none focus:border-indigo-400 bg-white text-slate-700"
                                                />
                                            </div>
                                            <button
                                                onClick={handleLogInteraction}
                                                disabled={!interactionNotes.trim()}
                                                className="bg-indigo-600 text-white text-[10px] font-bold px-4 py-2 rounded-md disabled:opacity-50 hover:bg-indigo-700 transition-colors w-full sm:w-auto"
                                            >
                                                Save Activity
                                            </button>
                                        </div>
                                    </div>

                                    {/* Timeline History */}
                                    <div className="space-y-3">
                                        {loadingInteractions ? (
                                            <p className="text-slate-400 text-xs italic">Loading history...</p>
                                        ) : interactions.length > 0 ? (
                                            interactions.map((interaction) => (
                                                <div key={interaction.id} className="flex gap-3 bg-white p-3 rounded-lg border border-slate-100 shadow-sm">
                                                    <div className="mt-0.5">
                                                        {interaction.interaction_type === 'CALL' ? <span className="text-blue-500 bg-blue-50 p-1.5 rounded-full block"><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 5a2 2 0 012-2h3.28a1 1 0 01.948.684l1.498 4.493a1 1 0 01-.502 1.21l-2.257 1.13a11.042 11.042 0 005.516 5.516l1.13-2.257a1 1 0 011.21-.502l4.493 1.498a1 1 0 01.684.949V19a2 2 0 01-2 2h-1C9.716 21 3 14.284 3 6V5z" /></svg></span> :
                                                            interaction.interaction_type === 'WHATSAPP' ? <span className="text-green-500 bg-green-50 p-1.5 rounded-full block"><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" /></svg></span> :
                                                                interaction.interaction_type === 'EMAIL' ? <span className="text-slate-600 bg-slate-100 p-1.5 rounded-full block"><svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 8l7.89 5.26a2 2 0 002.22 0L21 8M5 19h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" /></svg></span> :
                                                                    <span className="text-slate-500 bg-slate-100 p-1.5 rounded-full block"><FileText size={14} /></span>
                                                        }
                                                    </div>
                                                    <div className="flex-1">
                                                        <div className="flex justify-between items-start mb-0.5">
                                                            <p className="text-xs font-bold text-slate-800">{interaction.interaction_type}<SmartfloInteractionBadge interaction={interaction} /></p>
                                                            <p className="text-[10px] text-slate-400 font-medium">
                                                                {new Date(interaction.date).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}
                                                            </p>
                                                        </div>
                                                        <p className="text-xs text-slate-600 whitespace-pre-wrap leading-relaxed">{interaction.notes}</p>
                                                        {interaction.audio_recording && (
                                                            <div className="mt-2">
                                                                <audio preload="none"
                                                                    controls
                                                                    className="h-8 w-full max-w-xs"
                                                                    src={interaction.audio_recording.startsWith('http') ? interaction.audio_recording : `${api.defaults.baseURL.split('/api')[0]}${interaction.audio_recording}`}
                                                                >
                                                                    Your browser does not support the audio element.
                                                                </audio>
                                                            </div>
                                                        )}
                                                        <SmartfloRecordingPlayer interaction={interaction} />
                                                        {interaction.author_name && (
                                                            <p className="text-[9px] text-slate-400 mt-1 italic">Logged by {interaction.author_name}</p>
                                                        )}
                                                    </div>
                                                </div>
                                            ))
                                        ) : (
                                            <p className="text-slate-400 text-xs italic text-center py-4">No activities logged yet.</p>
                                        )}
                                    </div>
                                </div>

                                {/* Scheduled Follow-up Tasks */}
                                <div className="md:col-span-2 text-left bg-slate-50 border border-slate-200 rounded-xl p-4 mt-2">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Scheduled Follow-ups</h3>
                                    {loadingTasks ? (
                                        <p className="text-slate-400 text-xs italic">Loading schedules...</p>
                                    ) : studentTasks.length > 0 ? (
                                        <div className="space-y-2.5">
                                            {studentTasks.map(task => (
                                                <div key={task.id} className="bg-white p-3 rounded-lg border border-slate-100 shadow-sm flex items-center justify-between gap-3">
                                                    <div className="flex-1 min-w-0">
                                                        <div className="flex items-center gap-2 mb-1">
                                                            <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full ${task.status === 'COMPLETED' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'
                                                                }`}>
                                                                {task.status}
                                                            </span>
                                                            <span className="text-[10px] text-slate-400 font-semibold uppercase">{task.task_type}</span>
                                                        </div>
                                                        <p className={`text-xs font-bold text-slate-800 ${task.status === 'COMPLETED' ? 'line-through text-slate-400' : ''}`}>
                                                            {task.title}
                                                        </p>
                                                        {task.due_date && (
                                                            <p className="text-[10px] text-slate-500 mt-0.5">
                                                                Due: {new Date(task.due_date).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}
                                                            </p>
                                                        )}
                                                        {task.notes && <p className="text-[10px] text-slate-500 mt-1 italic truncate">{task.notes}</p>}
                                                    </div>
                                                    <button
                                                        onClick={() => handleToggleTaskStatus(task.id, task.status)}
                                                        className={`text-[10px] font-bold px-2.5 py-1.5 rounded transition-all whitespace-nowrap ${task.status === 'COMPLETED'
                                                            ? 'bg-slate-100 hover:bg-slate-200 text-slate-600'
                                                            : 'bg-emerald-50 hover:bg-emerald-100 text-emerald-600'
                                                            }`}
                                                    >
                                                        {task.status === 'COMPLETED' ? 'Mark Pending' : 'Mark Completed'}
                                                    </button>
                                                </div>
                                            ))}
                                        </div>
                                    ) : (
                                        <p className="text-slate-400 text-xs italic text-center py-2">No scheduled follow-up tasks for this lead.</p>
                                    )}
                                </div>

                                {/* Documents */}
                                <div className="md:col-span-2 text-left">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Uploaded Documents</h3>
                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                        {selectedStudentProfile.documents_list?.length > 0 ? (
                                            selectedStudentProfile.documents_list.map((doc) => (
                                                <a
                                                    key={doc.id}
                                                    href={doc.file.startsWith('http') ? doc.file : `${api.defaults.baseURL.split('/api')[0]}${doc.file}`}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    className="flex items-center gap-2.5 p-2 bg-slate-50 border border-slate-200 rounded-lg hover:border-indigo-300 hover:bg-indigo-50/50 transition-all group"
                                                >
                                                    <div className="w-8 h-8 rounded bg-white flex items-center justify-center text-slate-400 group-hover:text-indigo-600 border border-slate-200 shadow-sm">
                                                        <FileText size={16} />
                                                    </div>
                                                    <div className="flex-1 overflow-hidden">
                                                        <p className="text-xs font-semibold text-slate-800 truncate">{doc.document_type}</p>
                                                        <p className="text-[10px] text-slate-400">Click to view</p>
                                                    </div>
                                                </a>
                                            ))
                                        ) : (
                                            <p className="text-slate-400 text-xs italic">No documents uploaded.</p>
                                        )}
                                    </div>
                                </div>

                                {/* Transactions */}
                                <div className="md:col-span-2 text-left">
                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Payment Information</h3>
                                    {selectedStudentProfile.transactions_list?.length > 0 ? (
                                        <div className="bg-emerald-50/30 border border-emerald-200 p-4 rounded-xl">
                                            {selectedStudentProfile.transactions_list.map((txn) => (
                                                <div key={txn.id} className="grid grid-cols-1 sm:grid-cols-3 gap-3 sm:gap-4 border-b border-emerald-100 last:border-b-0 pb-3 last:pb-0 mb-3 last:mb-0">
                                                    <div>
                                                        <p className="text-[10px] text-emerald-700/80 mb-0.5">Transaction ID</p>
                                                        <p className="font-semibold text-xs text-emerald-900 truncate">{txn.transaction_id || '-'}</p>
                                                    </div>
                                                    <div>
                                                        <p className="text-[10px] text-emerald-700/80 mb-0.5">Amount</p>
                                                        <p className="font-semibold text-xs text-emerald-900">₹{txn.amount || '-'}</p>
                                                    </div>
                                                    <div>
                                                        <p className="text-[10px] text-emerald-700/80 mb-0.5">Date</p>
                                                        <p className="font-semibold text-xs text-emerald-900">{new Date(txn.date).toLocaleDateString()}</p>
                                                    </div>
                                                </div>
                                            ))}
                                        </div>
                                    ) : (
                                        <div className="bg-amber-50/50 border border-amber-200 p-3 rounded-lg text-center">
                                            <p className="text-amber-800 text-xs font-medium">No payment record found.</p>
                                        </div>
                                    )}
                                </div>
                            </div>

                            <div className="mt-6 pt-4 border-t border-slate-100">
                                <button
                                    onClick={() => setSelectedStudentProfile(null)}
                                    className="w-full py-2 bg-slate-100 text-slate-600 rounded-lg text-xs font-semibold hover:bg-slate-200 transition-all"
                                >
                                    Close Profile
                                </button>
                            </div>
                        </motion.div>
                    </div>
                );
            })()}

            {/* Edit Student Modal */}
            {editingStudent && (
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[60]">
                    <motion.div
                        initial={{ scale: 0.95, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        className="bg-white rounded-xl p-4 sm:p-6 border border-slate-200 w-full max-w-xl shadow-lg max-h-[90vh] overflow-y-auto custom-scrollbar"
                    >
                        <div className="flex justify-between items-center mb-4">
                            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                                <Edit2 className="text-indigo-600" size={16} />
                                Edit Application
                            </h2>
                            <button onClick={() => setEditingStudent(null)} className="text-slate-400 hover:text-slate-600 transition-colors">
                                <X size={16} />
                            </button>
                        </div>

                        <form onSubmit={handleUpdateStudent} className="space-y-4">
                            {isWorkingAccessEdit && (
                                <div className="bg-amber-50/60 border border-amber-200 rounded-xl p-4 space-y-3 text-left">
                                    <p className="text-[11px] text-amber-800">
                                        You are working on this lead through a task. You can change its status and notes; other details can only be changed by the lead owner or a manager.
                                    </p>
                                    <div>
                                        <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Status</label>
                                        <select
                                            className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm"
                                            value={editWorkFields.lead_status}
                                            onChange={(e) => setEditWorkFields(prev => ({ ...prev, lead_status: e.target.value }))}
                                        >
                                            {editWorkFields.lead_status && !pipelineStages.some(stage => String(stage.id || stage.name) === editWorkFields.lead_status) && (
                                                <option value={editWorkFields.lead_status}>{editingStudent.lead_status_display || editWorkFields.lead_status}</option>
                                            )}
                                            {pipelineStages.map(stage => (
                                                <option key={stage.id} value={String(stage.id || stage.name)}>{stage.name}</option>
                                            ))}
                                        </select>
                                    </div>
                                    <div>
                                        <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Notes (CRE update)</label>
                                        <textarea
                                            rows={3}
                                            className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm"
                                            value={editWorkFields.cre_update}
                                            onChange={(e) => setEditWorkFields(prev => ({ ...prev, cre_update: e.target.value }))}
                                        />
                                    </div>
                                </div>
                            )}
                            <fieldset disabled={isWorkingAccessEdit} className={isWorkingAccessEdit ? 'opacity-60' : ''}>
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 sm:gap-4">
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Program Selection</h4>
                                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 text-left">
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Program <span className="text-red-500">*</span></label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={editFormData.program_type || ''}
                                                    onChange={handleEditProgramChange}
                                                    required
                                                >
                                                    <option value="">Select Program</option>
                                                    {programs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Sub-Program</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={editFormData.sub_program || ''}
                                                    onChange={handleEditSubProgramChange}
                                                >
                                                    <option value="">Select Sub-Program</option>
                                                    {editSubPrograms.map(sp => <option key={sp.id} value={sp.id}>{sp.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Course</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={editFormData.course || ''}
                                                    onChange={(e) => setEditFormData(prev => ({ ...prev, course: e.target.value }))}
                                                >
                                                    <option value="">Select Course</option>
                                                    {editCourses.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Assigned To</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={editFormData.assigned_to || ''}
                                                    onChange={(e) => setEditFormData(prev => ({ ...prev, assigned_to: e.target.value }))}
                                                >
                                                    <option value="">Unassigned</option>
                                                    {salesUsers.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                </div>

                                <div className="md:col-span-2 border-b border-slate-100 pb-1.5 text-left">
                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-1">Core Information</h4>
                                </div>

                                <InputField
                                    label="First Name"
                                    name="first_name"
                                    value={editFormData.first_name || ''}
                                    onChange={(e) => setEditFormData({ ...editFormData, first_name: e.target.value })}
                                    required
                                    className="text-left"
                                />
                                <InputField
                                    label="Last Name"
                                    name="last_name"
                                    value={editFormData.last_name || ''}
                                    onChange={(e) => setEditFormData({ ...editFormData, last_name: e.target.value })}
                                    className="text-left"
                                />
                                <InputField
                                    label="Mobile Number"
                                    name="mobile"
                                    value={editFormData.mobile || ''}
                                    onChange={(e) => setEditFormData({ ...editFormData, mobile: e.target.value })}
                                    required
                                    className="text-left"
                                />
                                <InputField
                                    label="Email Address"
                                    name="email"
                                    value={editFormData.email || ''}
                                    onChange={(e) => setEditFormData({ ...editFormData, email: e.target.value })}
                                    className="text-left"
                                />

                                {['INITIAL', 'ACADEMIC'].map(group => {
                                    const groupFields = dynamicFields.filter(f => f.field_group === group && !['First Name', 'Mobile Number', 'Contact Number', 'Mobile'].includes(f.label));
                                    if (groupFields.length === 0) return null;

                                    return (
                                        <React.Fragment key={group}>
                                            <div className="md:col-span-2 border-b border-slate-100 pt-3 pb-1.5 text-left">
                                                <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-1">
                                                    {group === 'INITIAL' ? 'Initial Application Details' : 'Academic Coordinator Data Entry'}
                                                </h4>
                                            </div>
                                            {groupFields.map(field => (
                                                <div key={field.id} className={field.field_type === 'file' ? 'md:col-span-2 text-left' : 'text-left'}>
                                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">{field.label}</label>
                                                    {field.field_type === 'dropdown' ? (
                                                        <div className="relative">
                                                            <select
                                                                className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                                value={editFormData.dynamic_values?.[field.id] || ''}
                                                                onChange={(e) => handleEditDynamicChange(field.id, e.target.value)}
                                                            >
                                                                <option value="">Select {field.label}</option>
                                                                {field.options?.map(opt => <option key={opt} value={opt}>{opt}</option>)}
                                                            </select>
                                                            <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                                <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                            </div>
                                                        </div>
                                                    ) : field.field_type !== 'file' ? (
                                                        <input
                                                            type={field.field_type}
                                                            className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm"
                                                            value={editFormData.dynamic_values?.[field.id] || ''}
                                                            onChange={(e) => handleEditDynamicChange(field.id, e.target.value)}
                                                        />
                                                    ) : (
                                                        <div className="p-3 bg-slate-50 rounded-lg border border-dashed border-slate-200 text-center">
                                                            <p className="text-[10px] text-slate-400 italic font-medium">File uploads (like {field.label}) can only be added via the application form.</p>
                                                        </div>
                                                    )}
                                                </div>
                                            ))}
                                        </React.Fragment>
                                    );
                                })}
                            </div>
                            </fieldset>

                            <div className="pt-4 flex gap-3">
                                <button
                                    type="button"
                                    onClick={() => setEditingStudent(null)}
                                    className="flex-1 py-2 bg-slate-100 text-slate-600 rounded-lg text-xs font-semibold hover:bg-slate-200 transition-all"
                                >
                                    Cancel
                                </button>
                                <button
                                    type="submit"
                                    disabled={loading}
                                    className="flex-1 py-2 bg-indigo-600 text-white rounded-lg text-xs font-semibold hover:bg-indigo-700 transition-all disabled:opacity-50"
                                >
                                    {loading ? (
                                        <div className="flex items-center justify-center gap-1.5">
                                            <div className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                                            <span>Saving...</span>
                                        </div>
                                    ) : 'Update Details'}
                                </button>
                            </div>
                        </form>
                    </motion.div>
                </div>
            )}

            {/* New Lead Modal */}
            {showCreateModal && (
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[60]">
                    <motion.div
                        initial={{ scale: 0.95, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        className="bg-white rounded-xl p-4 sm:p-6 border border-slate-200 w-full max-w-xl shadow-lg max-h-[90vh] overflow-y-auto custom-scrollbar"
                    >
                        <div className="flex justify-between items-center mb-4">
                            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                                <User className="text-indigo-600" size={16} />
                                New CRM Lead
                            </h2>
                            <button onClick={() => setShowCreateModal(false)} className="text-slate-400 hover:text-slate-600 transition-colors">
                                <X size={16} />
                            </button>
                        </div>

                        <form onSubmit={handleCreateLeadSubmit} className="space-y-4">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 sm:gap-4">
                                <div className="md:col-span-2 bg-slate-50 p-4 rounded-xl border border-slate-200 text-left">
                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Program Selection</h4>
                                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 text-left">
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Program <span className="text-red-500">*</span></label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={createFormData.program_type || ''}
                                                    onChange={handleCreateProgramChange}
                                                    required
                                                >
                                                    <option value="">Select Program</option>
                                                    {programs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Sub-Program</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={createFormData.sub_program || ''}
                                                    onChange={handleCreateSubProgramChange}
                                                >
                                                    <option value="">Select Sub-Program</option>
                                                    {createSubPrograms.map(sp => <option key={sp.id} value={sp.id}>{sp.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Course</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={createFormData.course || ''}
                                                    onChange={handleCreateCourseChange}
                                                >
                                                    <option value="">Select Course</option>
                                                    {createCourses.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                        <div>
                                            <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Assigned To</label>
                                            <div className="relative">
                                                <select
                                                    className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                    value={createFormData.assigned_to || ''}
                                                    onChange={(e) => setCreateFormData(prev => ({ ...prev, assigned_to: e.target.value }))}
                                                >
                                                    <option value="">Unassigned</option>
                                                    {salesUsers.map(u => <option key={u.id} value={u.id}>{u.name || (u.first_name ? `${u.first_name} ${u.last_name || ''}`.trim() : u.username)}</option>)}
                                                </select>
                                                <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                </div>

                                <div className="md:col-span-2 border-b border-slate-100 pb-1.5 text-left">
                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-1">Core Information</h4>
                                </div>

                                <div className="text-left">
                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">First Name <span className="text-red-500">*</span></label>
                                    <input
                                        type="text"
                                        name="first_name"
                                        value={createFormData.first_name || ''}
                                        onChange={(e) => setCreateFormData(prev => ({ ...prev, first_name: e.target.value }))}
                                        required
                                        placeholder="Enter First Name"
                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm"
                                    />
                                </div>
                                <div className="text-left">
                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Last Name</label>
                                    <input
                                        type="text"
                                        name="last_name"
                                        value={createFormData.last_name || ''}
                                        onChange={(e) => setCreateFormData(prev => ({ ...prev, last_name: e.target.value }))}
                                        placeholder="Enter Last Name"
                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm"
                                    />
                                </div>
                                <div className="text-left">
                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Mobile Number <span className="text-red-500">*</span></label>
                                    <input
                                        type="tel"
                                        name="mobile"
                                        value={createFormData.mobile || ''}
                                        onChange={(e) => setCreateFormData(prev => ({ ...prev, mobile: e.target.value }))}
                                        required
                                        placeholder="Enter Mobile Number"
                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm"
                                    />
                                </div>
                                <div className="text-left">
                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">Email Address</label>
                                    <input
                                        type="email"
                                        name="email"
                                        value={createFormData.email || ''}
                                        onChange={(e) => setCreateFormData(prev => ({ ...prev, email: e.target.value }))}
                                        placeholder="Enter Email Address"
                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 focus:border-indigo-500 outline-none text-xs text-slate-700 shadow-sm"
                                    />
                                </div>

                                {createDynamicFields.length > 0 && (
                                    <>
                                        <div className="md:col-span-2 border-b border-slate-100 pt-3 pb-1.5 text-left">
                                            <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-1">Application Details</h4>
                                        </div>
                                        {createDynamicFields.map(field => (
                                            <div key={field.id} className={field.field_type === 'file' ? 'md:col-span-2 text-left' : 'text-left'}>
                                                <label className="text-[10px] font-semibold text-slate-600 mb-1 block">
                                                    {field.label} {field.is_required && <span className="text-red-500">*</span>}
                                                </label>
                                                {field.field_type === 'dropdown' ? (
                                                    <div className="relative">
                                                        <select
                                                            className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm appearance-none"
                                                            value={createFormData.dynamic_values?.[field.id] || ''}
                                                            onChange={(e) => handleCreateDynamicChange(field.id, e.target.value)}
                                                            required={field.is_required}
                                                        >
                                                            <option value="">Select {field.label}</option>
                                                            {field.options?.map(opt => <option key={opt} value={opt}>{opt}</option>)}
                                                        </select>
                                                        <div className="absolute inset-y-0 right-0 flex items-center px-3 pointer-events-none text-slate-400">
                                                            <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" /></svg>
                                                        </div>
                                                    </div>
                                                ) : field.field_type !== 'file' ? (
                                                    <input
                                                        type={field.field_type}
                                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm"
                                                        value={createFormData.dynamic_values?.[field.id] || ''}
                                                        onChange={(e) => handleCreateDynamicChange(field.id, e.target.value)}
                                                        required={field.is_required}
                                                        placeholder={`Enter ${field.label}`}
                                                    />
                                                ) : null}
                                            </div>
                                        ))}
                                    </>
                                )}

                                <div className="md:col-span-2 text-left">
                                    <label className="text-[10px] font-semibold text-slate-600 mb-1 block">CRE Update (Optional)</label>
                                    <textarea
                                        value={createFormData.cre_update || ''}
                                        onChange={(e) => setCreateFormData({ ...createFormData, cre_update: e.target.value })}
                                        placeholder="Optional notes or initial CRE update..."
                                        rows={2}
                                        className="w-full px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs outline-none focus:border-indigo-500 shadow-sm resize-y"
                                    />
                                </div>
                            </div>

                            <div className="pt-4 flex gap-3">
                                <button
                                    type="button"
                                    onClick={() => setShowCreateModal(false)}
                                    className="flex-1 py-2 bg-slate-100 text-slate-600 rounded-lg text-xs font-semibold hover:bg-slate-200 transition-all"
                                >
                                    Cancel
                                </button>
                                <button
                                    type="submit"
                                    disabled={creatingLead}
                                    className="flex-1 py-2 bg-indigo-600 text-white rounded-lg text-xs font-semibold hover:bg-indigo-700 transition-all disabled:opacity-50"
                                >
                                    {creatingLead ? (
                                        <div className="flex items-center justify-center gap-1.5">
                                            <div className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                                            <span>Creating Lead...</span>
                                        </div>
                                    ) : 'Create Lead'}
                                </button>
                            </div>
                        </form>
                    </motion.div>
                </div>
            )}
            {/* BDE Report Modal */}
            <BDEReport
                bdeId={selectedBdeId}
                initialStartDate={selectedBdeDates.start}
                initialEndDate={selectedBdeDates.end}
                onClose={() => setSelectedBdeId(null)}
                onLeadClick={async (id) => {
                    try {
                        const res = await api.get(`students/${id}/`);
                        setSelectedStudentProfile(res.data);
                    } catch (e) {
                        console.error("Failed to load student profile", e);
                    }
                }}
            />

            <StatLeadsModal
                config={statModalConfig}
                onClose={() => setStatModalConfig(null)}
                onViewLead={async (id) => {
                    try {
                        const res = await api.get(`students/${id}/`);
                        setSelectedStudentProfile(res.data);
                    } catch (e) {
                        console.error("Failed to load student profile", e);
                    }
                }}
                salesSectionFilter={salesSectionFilter}
                pipelineStages={pipelineStages}
                salesUsers={salesUsers}
            />

        </div>
    );
};

export default SalesModule;
