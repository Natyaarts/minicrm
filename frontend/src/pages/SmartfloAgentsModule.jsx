import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { AlertTriangle, ChevronDown, Edit2, History, PhoneCall, Plus, Power, Shield, Trash2, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
    checkSmartfloAgentDelete, createSmartfloAgent, deleteSmartfloAgent, listSmartfloAgentChanges,
    listSmartfloAgentEligibleUsers, listSmartfloAgents, toggleSmartfloAgent, updateSmartfloAgent,
} from '../api/telephony';

const EMPTY_FORM = { user_id: '', smartflo_agent_id: '', agent_number: '', did_number: '', is_enabled: true };

const inputClass = 'w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg focus:bg-white focus:ring-2 focus:ring-indigo-100 focus:border-indigo-400 outline-none text-sm text-slate-700 transition-all';
const iconButton = 'inline-flex items-center justify-center w-8 h-8 bg-white border border-slate-200 text-slate-500 rounded-lg transition-colors shadow-sm';

const FIELD_LABELS = {
    smartflo_agent_id: 'Agent ID', agent_number: 'Personal mobile', did_number: 'Tata number', is_enabled: 'Active',
};

const formatDate = (value) => (value ? new Date(value).toLocaleString() : '—');

const errorOf = (err, fallback) => err?.response?.data?.error || fallback;

const describeChanges = (changes) => Object.entries(changes || {})
    .map(([field, [from, to]]) => {
        const label = FIELD_LABELS[field] || field;
        const show = (v) => (v === true ? 'yes' : v === false ? 'no' : v || '—');
        return `${label}: ${show(from)} → ${show(to)}`;
    })
    .join(', ');

const Modal = ({ open, onClose, title, subtitle, children }) => createPortal(
    <AnimatePresence>
        {open && (
            <div className="fixed inset-0 bg-black/40 z-[100] flex items-center justify-center p-4">
                <motion.div
                    initial={{ scale: 0.96, opacity: 0, y: 16 }}
                    animate={{ scale: 1, opacity: 1, y: 0 }}
                    exit={{ scale: 0.96, opacity: 0, y: 16 }}
                    transition={{ duration: 0.18 }}
                    className="bg-white rounded-xl shadow-lg w-full max-w-lg border border-slate-200"
                >
                    <div className="flex justify-between items-center px-6 py-4 border-b border-slate-100">
                        <div>
                            <h2 className="text-base font-bold text-slate-800">{title}</h2>
                            {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
                        </div>
                        <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors">
                            <X size={18} />
                        </button>
                    </div>
                    {children}
                </motion.div>
            </div>
        )}
    </AnimatePresence>,
    document.body,
);

const SmartfloAgentsModule = () => {
    const { user } = useAuth();
    const [agents, setAgents] = useState([]);
    const [changes, setChanges] = useState([]);
    const [eligibleUsers, setEligibleUsers] = useState([]);
    const [loading, setLoading] = useState(true);
    const [accessDenied, setAccessDenied] = useState(false);
    const [notice, setNotice] = useState(null); // { type: 'error' | 'success', text }
    const [showLog, setShowLog] = useState(false);

    const [formOpen, setFormOpen] = useState(false);
    const [editing, setEditing] = useState(null); // agent row or null (= add)
    const [form, setForm] = useState(EMPTY_FORM);
    const [formErrors, setFormErrors] = useState({});
    const [saving, setSaving] = useState(false);

    const [deleteTarget, setDeleteTarget] = useState(null);
    const [deleteBlocked, setDeleteBlocked] = useState(null); // { agent, reason }
    const [busyId, setBusyId] = useState(null);

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const [agentsRes, changesRes] = await Promise.all([listSmartfloAgents(), listSmartfloAgentChanges()]);
            setAgents(agentsRes.data?.results || []);
            setChanges(changesRes.data?.results || []);
        } catch (err) {
            if (err?.response?.status === 403) setAccessDenied(true);
            else setNotice({ type: 'error', text: errorOf(err, 'Could not load Smartflo agents.') });
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => { load(); }, [load]);

    if (user && user.role !== 'SUPER_ADMIN') {
        return null; // route is guarded too; nothing to show
    }

    if (accessDenied) {
        return (
            <div className="p-8 max-w-2xl mx-auto my-12 bg-white rounded-2xl border border-rose-100 shadow-sm text-center space-y-4">
                <div className="w-14 h-14 bg-rose-50 text-rose-600 rounded-full flex items-center justify-center mx-auto">
                    <Shield size={28} />
                </div>
                <h2 className="text-xl font-bold text-slate-800">Access Denied (403 Forbidden)</h2>
                <p className="text-slate-600 text-sm">Only Super Admins can manage Smartflo agents.</p>
            </div>
        );
    }

    const openAdd = async () => {
        setEditing(null);
        setForm(EMPTY_FORM);
        setFormErrors({});
        setFormOpen(true);
        try {
            const res = await listSmartfloAgentEligibleUsers();
            setEligibleUsers(res.data?.results || []);
        } catch (err) {
            setFormErrors({ non_field_errors: [errorOf(err, 'Could not load salespeople.')] });
        }
    };

    const openEdit = (agent) => {
        setEditing(agent);
        setForm({
            user_id: agent.user.id,
            smartflo_agent_id: agent.smartflo_agent_id || '',
            agent_number: agent.agent_number || '',
            did_number: agent.did_number || '',
            is_enabled: agent.is_enabled,
        });
        setFormErrors({});
        setFormOpen(true);
    };

    const handleSave = async (e) => {
        e.preventDefault();
        setSaving(true);
        setFormErrors({});
        const payload = {
            smartflo_agent_id: form.smartflo_agent_id,
            agent_number: form.agent_number,
            did_number: form.did_number,
            is_enabled: form.is_enabled,
        };
        try {
            if (editing) {
                await updateSmartfloAgent(editing.id, payload);
                setNotice({ type: 'success', text: `Saved changes for ${editing.user.name}.` });
            } else {
                await createSmartfloAgent({ ...payload, user_id: form.user_id });
                setNotice({ type: 'success', text: 'Smartflo agent added.' });
            }
            setFormOpen(false);
            load();
        } catch (err) {
            const data = err?.response?.data || {};
            setFormErrors(data.errors || { non_field_errors: [errorOf(err, 'Could not save.')] });
        } finally {
            setSaving(false);
        }
    };

    const handleToggle = async (agent) => {
        setBusyId(agent.id);
        try {
            await toggleSmartfloAgent(agent.id, !agent.is_enabled);
            setNotice({ type: 'success', text: `${agent.user.name} is now ${agent.is_enabled ? 'inactive' : 'active'}.` });
            load();
        } catch (err) {
            setNotice({ type: 'error', text: errorOf(err, 'Could not change the status.') });
        } finally {
            setBusyId(null);
        }
    };

    const askDelete = async (agent) => {
        setBusyId(agent.id);
        try {
            const res = await checkSmartfloAgentDelete(agent.id);
            if (res.data?.can_delete) setDeleteTarget(agent);
            else setDeleteBlocked({ agent, reason: res.data?.reason });
        } catch (err) {
            setNotice({ type: 'error', text: errorOf(err, 'Could not check whether this agent can be deleted.') });
        } finally {
            setBusyId(null);
        }
    };

    const confirmDelete = async () => {
        const agent = deleteTarget;
        setBusyId(agent.id);
        try {
            await deleteSmartfloAgent(agent.id);
            setDeleteTarget(null);
            setNotice({ type: 'success', text: `Smartflo agent for ${agent.user.name} deleted. Call history is kept.` });
            load();
        } catch (err) {
            setDeleteTarget(null);
            if (err?.response?.status === 409) setDeleteBlocked({ agent, reason: errorOf(err, '') });
            else setNotice({ type: 'error', text: errorOf(err, 'Could not delete the agent.') });
        } finally {
            setBusyId(null);
        }
    };

    const fieldError = (name) => formErrors[name]?.[0];
    const formLevelError = formErrors.non_field_errors?.[0];

    return (
        <div className="p-6 max-w-6xl mx-auto space-y-6 animate-fadeIn">
            <header className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
                <div>
                    <h1 className="text-2xl font-bold text-slate-800 tracking-tight">Smartflo Agents</h1>
                    <p className="text-slate-500 mt-1 text-xs">
                        Link salespeople to their Tata Smartflo number. Inactive agents cannot click-to-call; their past calls are kept.
                    </p>
                </div>
                <div className="flex gap-2">
                    <button
                        onClick={() => setShowLog((v) => !v)}
                        className="flex items-center gap-1.5 px-4 py-2 bg-white text-slate-600 font-semibold rounded-lg shadow-sm transition-colors hover:bg-slate-50 text-xs border border-slate-200"
                    >
                        <History size={15} />
                        {showLog ? 'Hide change log' : 'Change log'}
                    </button>
                    <button
                        onClick={openAdd}
                        className="flex items-center gap-1.5 px-4 py-2 bg-indigo-600 text-white font-semibold rounded-lg shadow-sm transition-colors hover:bg-indigo-700 active:scale-95 text-xs"
                    >
                        <Plus size={15} />
                        Add agent
                    </button>
                </div>
            </header>

            {notice && (
                <div className={`flex items-start justify-between gap-3 px-4 py-3 rounded-lg border text-sm ${notice.type === 'error'
                    ? 'bg-rose-50 border-rose-100 text-rose-700' : 'bg-emerald-50 border-emerald-100 text-emerald-700'}`}
                >
                    <span>{notice.text}</span>
                    <button onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100"><X size={16} /></button>
                </div>
            )}

            <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
                <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse min-w-[900px]">
                        <thead>
                            <tr className="bg-slate-50 border-b border-slate-200">
                                {['Salesperson', 'Smartflo agent ID', 'Personal mobile', 'Tata number', 'Status', 'Last call'].map((h) => (
                                    <th key={h} className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">{h}</th>
                                ))}
                                <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider text-right">Control</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {loading && agents.length === 0 && (
                                <tr><td colSpan={7} className="px-6 py-10 text-center text-sm text-slate-400">Loading…</td></tr>
                            )}
                            {!loading && agents.length === 0 && (
                                <tr><td colSpan={7} className="px-6 py-10 text-center text-sm text-slate-400">No Smartflo agents yet.</td></tr>
                            )}
                            {agents.map((agent) => (
                                <tr key={agent.id} className="hover:bg-slate-50/50 transition-colors">
                                    <td className="px-6 py-4">
                                        <div className="flex items-center gap-3">
                                            <div className="w-9 h-9 rounded-lg bg-slate-100 flex items-center justify-center text-slate-600 font-bold text-sm border border-slate-200 shadow-sm">
                                                {(agent.user.name || '?')[0].toUpperCase()}
                                            </div>
                                            <div>
                                                <p className="font-semibold text-slate-800 text-sm leading-none">{agent.user.name}</p>
                                                <p className="text-xs text-slate-400 mt-1.5">{agent.user.role.replace('_', ' ')}</p>
                                            </div>
                                        </div>
                                    </td>
                                    <td className="px-6 py-4 text-sm text-slate-700">{agent.smartflo_agent_id || '—'}</td>
                                    <td className="px-6 py-4 text-sm text-slate-700">{agent.agent_number || '—'}</td>
                                    <td className="px-6 py-4 text-sm text-slate-700">
                                        {agent.did_number || <span className="text-xs text-slate-400">None (outbound only)</span>}
                                    </td>
                                    <td className="px-6 py-4">
                                        <span className={`px-2.5 py-1 rounded-md text-xs font-semibold tracking-wide inline-block ${agent.is_enabled
                                            ? 'bg-emerald-50 border border-emerald-100 text-emerald-600'
                                            : 'bg-slate-100 border border-slate-200 text-slate-500'}`}
                                        >
                                            {agent.is_enabled ? 'Active' : 'Inactive'}
                                        </span>
                                    </td>
                                    <td className="px-6 py-4 text-xs text-slate-500">{formatDate(agent.last_call_at)}</td>
                                    <td className="px-6 py-4 text-right space-x-2 whitespace-nowrap">
                                        <button
                                            title={agent.is_enabled ? 'Make inactive' : 'Make active'}
                                            disabled={busyId === agent.id}
                                            onClick={() => handleToggle(agent)}
                                            className={`${iconButton} ${agent.is_enabled ? 'hover:text-amber-600 hover:border-amber-300' : 'hover:text-emerald-600 hover:border-emerald-300'} disabled:opacity-50`}
                                        >
                                            <Power size={14} />
                                        </button>
                                        <button title="Edit" onClick={() => openEdit(agent)} className={`${iconButton} hover:text-indigo-600 hover:border-indigo-300`}>
                                            <Edit2 size={14} />
                                        </button>
                                        <button
                                            title="Delete"
                                            disabled={busyId === agent.id}
                                            onClick={() => askDelete(agent)}
                                            className={`${iconButton} hover:text-rose-600 hover:border-rose-300 disabled:opacity-50`}
                                        >
                                            <Trash2 size={14} />
                                        </button>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </div>

            {showLog && (
                <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
                    <div className="px-6 py-3 bg-slate-50 border-b border-slate-200 text-xs font-semibold uppercase text-slate-500 tracking-wider">
                        Change log (latest 200)
                    </div>
                    {changes.length === 0 ? (
                        <p className="px-6 py-6 text-sm text-slate-400">No changes recorded yet.</p>
                    ) : (
                        <ul className="divide-y divide-slate-100">
                            {changes.map((c) => (
                                <li key={c.id} className="px-6 py-3 text-sm">
                                    <div className="flex flex-wrap items-center gap-x-2">
                                        <span className="font-semibold text-slate-800">{c.action_label}</span>
                                        <span className="text-slate-600">{c.salesperson_name || 'Unknown'}{c.did_number ? ` (${c.did_number})` : ''}</span>
                                        <span className="text-xs text-slate-400">by {c.changed_by_name || 'unknown'} · {formatDate(c.created_at)}</span>
                                    </div>
                                    {Object.keys(c.changes || {}).length > 0 && (
                                        <p className="text-xs text-slate-500 mt-1">{describeChanges(c.changes)}</p>
                                    )}
                                </li>
                            ))}
                        </ul>
                    )}
                </div>
            )}

            {/* Add / edit */}
            <Modal
                open={formOpen}
                onClose={() => setFormOpen(false)}
                title={editing ? `Edit Smartflo agent: ${editing.user.name}` : 'Add Smartflo agent'}
                subtitle={editing ? 'The salesperson cannot be changed. To move this number, make this agent inactive or delete it, then add a new one.' : 'Only sales roles and Super Admins can be agents.'}
            >
                <form onSubmit={handleSave} className="px-6 py-5 space-y-4">
                    {formLevelError && (
                        <div className="px-3 py-2 rounded-lg bg-rose-50 border border-rose-100 text-rose-700 text-xs">{formLevelError}</div>
                    )}
                    <div>
                        <label className="block text-xs font-semibold text-slate-500 mb-1">Salesperson</label>
                        {editing ? (
                            <input className={`${inputClass} opacity-70`} value={editing.user.name} disabled />
                        ) : (
                            <div className="relative">
                                <select
                                    required
                                    value={form.user_id}
                                    onChange={(e) => setForm({ ...form, user_id: e.target.value })}
                                    className={`${inputClass} appearance-none`}
                                >
                                    <option value="">Choose a salesperson…</option>
                                    {eligibleUsers.map((u) => (
                                        <option key={u.id} value={u.id}>{u.name} ({u.role.replace('_', ' ')})</option>
                                    ))}
                                </select>
                                <ChevronDown className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" size={14} />
                            </div>
                        )}
                        {fieldError('user') && <p className="text-xs text-rose-600 mt-1">{fieldError('user')}</p>}
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block text-xs font-semibold text-slate-500 mb-1">Smartflo agent ID</label>
                            <input className={inputClass} value={form.smartflo_agent_id} placeholder="050XXXXXX"
                                onChange={(e) => setForm({ ...form, smartflo_agent_id: e.target.value })} />
                            {fieldError('smartflo_agent_id') && <p className="text-xs text-rose-600 mt-1">{fieldError('smartflo_agent_id')}</p>}
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-500 mb-1">Personal mobile</label>
                            <input className={inputClass} value={form.agent_number} placeholder="+919876543210"
                                onChange={(e) => setForm({ ...form, agent_number: e.target.value })} />
                            {fieldError('agent_number') && <p className="text-xs text-rose-600 mt-1">{fieldError('agent_number')}</p>}
                        </div>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-slate-500 mb-1">Tata Smartflo number</label>
                        <input className={inputClass} value={form.did_number} placeholder="+918041234567"
                            onChange={(e) => setForm({ ...form, did_number: e.target.value })} />
                        <p className="text-[11px] text-slate-400 mt-1">E.164 format. Optional only for Super Admin (outbound-only emergency calling).</p>
                        {fieldError('did_number') && <p className="text-xs text-rose-600 mt-1">{fieldError('did_number')}</p>}
                    </div>
                    <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer select-none">
                        <input type="checkbox" checked={form.is_enabled}
                            onChange={(e) => setForm({ ...form, is_enabled: e.target.checked })}
                            className="w-4 h-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-200" />
                        Active (can use Smartflo click-to-call)
                    </label>
                    <div className="flex justify-end gap-2 pt-2">
                        <button type="button" onClick={() => setFormOpen(false)}
                            className="px-4 py-2 text-sm font-medium text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors">
                            Cancel
                        </button>
                        <button type="submit" disabled={saving}
                            className="px-5 py-2 text-sm font-semibold text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors flex items-center gap-2 disabled:opacity-60">
                            {editing ? 'Save changes' : <><PhoneCall size={15} /> Add agent</>}
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Delete confirmation */}
            <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Smartflo agent?">
                {deleteTarget && (
                    <div className="px-6 py-5 space-y-4">
                        <p className="text-sm text-slate-600">
                            You are deleting the Smartflo agent for <span className="font-semibold text-slate-800">{deleteTarget.user.name}</span>
                            {deleteTarget.did_number ? <> (Tata number <span className="font-semibold">{deleteTarget.did_number}</span>)</> : null}.
                        </p>
                        <ul className="text-sm text-slate-600 list-disc pl-5 space-y-1">
                            <li>Call history, call notes and recordings are kept.</li>
                            <li>Future calls to this Tata number won't be linked to anyone.</li>
                        </ul>
                        <p className="text-xs text-slate-500">If you only want to stop this person from calling, use "Make inactive" instead.</p>
                        <div className="flex justify-end gap-2 pt-2">
                            <button type="button" onClick={() => setDeleteTarget(null)}
                                className="px-4 py-2 text-sm font-medium text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors">
                                Cancel
                            </button>
                            <button type="button" onClick={confirmDelete} disabled={busyId === deleteTarget.id}
                                className="px-5 py-2 text-sm font-semibold text-white bg-rose-600 hover:bg-rose-700 rounded-lg transition-colors flex items-center gap-2 disabled:opacity-60">
                                <Trash2 size={15} /> Delete agent
                            </button>
                        </div>
                    </div>
                )}
            </Modal>

            {/* Delete blocked */}
            <Modal open={!!deleteBlocked} onClose={() => setDeleteBlocked(null)} title="This agent can't be deleted right now">
                {deleteBlocked && (
                    <div className="px-6 py-5 space-y-4">
                        <div className="flex gap-3 px-3 py-3 rounded-lg bg-amber-50 border border-amber-100 text-amber-800 text-sm">
                            <AlertTriangle size={18} className="shrink-0 mt-0.5" />
                            <span>{deleteBlocked.reason}</span>
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <button type="button" onClick={() => setDeleteBlocked(null)}
                                className="px-4 py-2 text-sm font-medium text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors">
                                Close
                            </button>
                            {deleteBlocked.agent.is_enabled && (
                                <button type="button"
                                    onClick={() => { const a = deleteBlocked.agent; setDeleteBlocked(null); handleToggle(a); }}
                                    className="px-5 py-2 text-sm font-semibold text-white bg-amber-600 hover:bg-amber-700 rounded-lg transition-colors flex items-center gap-2">
                                    <Power size={15} /> Make inactive
                                </button>
                            )}
                        </div>
                    </div>
                )}
            </Modal>
        </div>
    );
};

export default SmartfloAgentsModule;
