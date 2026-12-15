import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
    AlertCircle, Calendar, CheckCircle2, ChevronLeft, ChevronRight, Clock, Download, FileText,
    History, MessageSquare, Paperclip, Pencil, Plus, Search, Send, Trash2, User, X,
} from 'lucide-react';
import api from '../api/axios';
import { useAuth } from '../context/AuthContext';

// UI hints only: the backend (/api/academics/) enforces every rule again.
const MANAGER_ROLES = ['ACADEMIC', 'ACADEMIC_COORDINATOR'];
const ADMIN_ROLES = ['SUPER_ADMIN', 'ADMIN'];
const PAGE_SIZE = 25;
const ALLOWED_EXT = '.pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx,.ppt,.pptx';
const MAX_FILE_MB = 10;

const STATUS_META = {
    OPEN: { label: 'Open', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
    IN_PROGRESS: { label: 'In Progress', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
    DONE: { label: 'Done', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
    CANCELLED: { label: 'Cancelled', cls: 'bg-slate-50 text-slate-400 border-slate-200 line-through' },
};
const PRIORITY_META = {
    URGENT: 'bg-rose-100 text-rose-700 border-rose-200',
    HIGH: 'bg-orange-100 text-orange-700 border-orange-200',
    MEDIUM: 'bg-blue-100 text-blue-700 border-blue-200',
    LOW: 'bg-slate-100 text-slate-600 border-slate-200',
};
const STATUS_ACTION_LABEL = {
    OPEN: 'Reopen', IN_PROGRESS: 'Start', DONE: 'Mark Done', CANCELLED: 'Cancel Task',
};

const inputCls = 'w-full bg-slate-50 border border-slate-200 px-3 py-2 rounded-lg text-sm font-medium focus:border-indigo-400 outline-none';
const labelCls = 'block text-[10px] font-semibold text-slate-500 uppercase tracking-wider mb-1';

const fmtDateTime = (value) => {
    if (!value) return '—';
    const d = new Date(value);
    return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
};
const fmtSize = (bytes) => (bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);
// <input type="datetime-local"> value (local time) <-> ISO string
const toLocalInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const fromLocalInput = (value) => (value ? new Date(value).toISOString() : null);
const errorText = (err, fallback) => {
    const data = err?.response?.data;
    if (!data) return fallback;
    if (typeof data === 'string') return fallback;
    if (data.detail) return data.detail;
    if (data.error) return data.error;
    return Object.entries(data).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' ') : v}`).join('\n') || fallback;
};
const checkFiles = (files) => {
    const allowed = ALLOWED_EXT.split(',');
    for (const f of files) {
        const ext = `.${(f.name.split('.').pop() || '').toLowerCase()}`;
        if (!allowed.includes(ext)) return `${f.name}: file type not allowed`;
        if (f.size > MAX_FILE_MB * 1024 * 1024) return `${f.name}: larger than ${MAX_FILE_MB} MB`;
    }
    return null;
};

const Badge = ({ className, children }) => (
    <span className={`text-[10px] font-semibold tracking-wider uppercase px-2 py-0.5 rounded border whitespace-nowrap ${className}`}>{children}</span>
);

// ------------------------------------------------------------------ Create modal

const CreateTaskModal = ({ onClose, onCreated }) => {
    const [assignable, setAssignable] = useState([]);
    const [userSearch, setUserSearch] = useState('');
    const [form, setForm] = useState({ title: '', description: '', priority: 'MEDIUM', due_date: '' });
    const [selected, setSelected] = useState([]);
    const [files, setFiles] = useState([]);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');

    useEffect(() => {
        api.get('academics/assignable-users/')
            .then((res) => setAssignable(res.data || []))
            .catch(() => setError('Could not load the staff you can assign to.'));
    }, []);

    const filteredUsers = assignable.filter((u) =>
        `${u.name} ${u.username} ${u.role}`.toLowerCase().includes(userSearch.toLowerCase()));
    const toggle = (id) => setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

    const submit = async (e) => {
        e.preventDefault();
        setError('');
        if (!selected.length) { setError('Select at least one assignee.'); return; }
        const fileError = checkFiles(files);
        if (fileError) { setError(fileError); return; }
        setSaving(true);
        try {
            const due = fromLocalInput(form.due_date);
            if (files.length) {
                const fd = new FormData();
                fd.append('title', form.title);
                fd.append('description', form.description);
                fd.append('priority', form.priority);
                if (due) fd.append('due_date', due);
                selected.forEach((id) => fd.append('assigned_to', id));
                files.forEach((f) => fd.append('files', f));
                await api.post('academics/tasks/', fd, { headers: { 'Content-Type': 'multipart/form-data' } });
            } else {
                await api.post('academics/tasks/', { ...form, due_date: due, assigned_to: selected });
            }
            onCreated();
        } catch (err) {
            setError(errorText(err, 'Failed to create the task.'));
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-50">
            <div className="bg-white rounded-xl p-6 w-full max-w-2xl shadow-xl border border-slate-200 max-h-[92vh] overflow-y-auto">
                <div className="flex items-center justify-between mb-4">
                    <h2 className="text-xl font-bold text-slate-800">Assign Academic Task</h2>
                    <button onClick={onClose} className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg"><X size={18} /></button>
                </div>
                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label className={labelCls}>Title</label>
                        <input required maxLength={255} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className={inputCls} placeholder="e.g. Submit term-2 syllabus plan" />
                    </div>
                    <div>
                        <label className={labelCls}>Description</label>
                        <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className={`${inputCls} min-h-[90px]`} placeholder="Details..." />
                    </div>
                    <div>
                        <label className={labelCls}>Assign To ({selected.length} selected)</label>
                        <div className="border border-slate-200 rounded-lg">
                            <div className="p-2 border-b border-slate-100 flex items-center gap-2">
                                <Search size={14} className="text-slate-400" />
                                <input value={userSearch} onChange={(e) => setUserSearch(e.target.value)} placeholder="Search staff..." className="flex-1 text-sm outline-none bg-transparent" />
                                {filteredUsers.length > 0 && (
                                    <button type="button" className="text-[11px] font-semibold text-indigo-600"
                                        onClick={() => setSelected((prev) => Array.from(new Set([...prev, ...filteredUsers.map((u) => u.id)])))}>
                                        Select all
                                    </button>
                                )}
                            </div>
                            <div className="max-h-48 overflow-y-auto divide-y divide-slate-50">
                                {filteredUsers.length === 0 && (
                                    <p className="p-3 text-xs text-slate-400">{assignable.length ? 'No match.' : 'No staff available to assign.'}</p>
                                )}
                                {filteredUsers.map((u) => (
                                    <label key={u.id} className="flex items-center gap-3 px-3 py-2 hover:bg-slate-50 cursor-pointer text-sm">
                                        <input type="checkbox" checked={selected.includes(u.id)} onChange={() => toggle(u.id)} />
                                        <span className="font-medium text-slate-700">{u.name}</span>
                                        <span className="text-[10px] text-slate-400 uppercase tracking-wider">{u.role.replace('_', ' ')}</span>
                                    </label>
                                ))}
                            </div>
                        </div>
                        {selected.length > 1 && (
                            <p className="text-[11px] text-slate-400 mt-1">Each person gets their own copy of the task.</p>
                        )}
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div>
                            <label className={labelCls}>Priority</label>
                            <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })} className={inputCls}>
                                <option value="LOW">Low</option>
                                <option value="MEDIUM">Medium</option>
                                <option value="HIGH">High</option>
                                <option value="URGENT">Urgent</option>
                            </select>
                        </div>
                        <div>
                            <label className={labelCls}>Due Date</label>
                            <input type="datetime-local" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} className={inputCls} />
                        </div>
                    </div>
                    <div>
                        <label className={labelCls}>Attachments (PDF, images, Word, Excel, PowerPoint; max {MAX_FILE_MB} MB each)</label>
                        <input type="file" multiple accept={ALLOWED_EXT} onChange={(e) => setFiles(Array.from(e.target.files || []))} className="text-sm" />
                    </div>
                    {error && <p className="text-sm text-rose-600 whitespace-pre-line">{error}</p>}
                    <div className="flex gap-2 pt-2">
                        <button type="button" onClick={onClose} className="flex-1 py-2 border border-slate-200 text-slate-600 font-semibold hover:bg-slate-50 rounded-lg text-sm">Cancel</button>
                        <button type="submit" disabled={saving} className="flex-1 py-2 bg-slate-800 text-white font-semibold rounded-lg hover:bg-slate-900 text-sm disabled:opacity-50">
                            {saving ? 'Saving...' : `Create Task${selected.length > 1 ? `s (${selected.length})` : ''}`}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
};

// ------------------------------------------------------------------ Detail drawer

const TaskDrawer = ({ taskId, onClose, onChanged }) => {
    const [task, setTask] = useState(null);
    const [loadError, setLoadError] = useState('');
    const [tab, setTab] = useState('comments');
    const [comments, setComments] = useState([]);
    const [attachments, setAttachments] = useState([]);
    const [historyRows, setHistoryRows] = useState([]);
    const [newComment, setNewComment] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [editing, setEditing] = useState(false);
    const [editForm, setEditForm] = useState(null);
    const [assignable, setAssignable] = useState([]);
    const [doneNote, setDoneNote] = useState(null); // null = closed; string = completion-note dialog open

    const base = `academics/tasks/${taskId}/`;

    const loadTask = useCallback(async () => {
        try {
            const res = await api.get(base);
            setTask(res.data);
            setLoadError('');
        } catch (err) {
            setLoadError(err?.response?.status === 404 ? 'Task not found, or you do not have access to it.' : 'Could not load the task.');
        }
    }, [base]);
    const loadComments = useCallback(() => api.get(`${base}comments/`).then((r) => setComments(r.data)).catch(() => {}), [base]);
    const loadAttachments = useCallback(() => api.get(`${base}attachments/`).then((r) => setAttachments(r.data)).catch(() => {}), [base]);
    const loadHistory = useCallback(() => api.get(`${base}history/`).then((r) => setHistoryRows(r.data)).catch(() => {}), [base]);

    useEffect(() => {
        setTask(null); setEditing(false); setError(''); setDoneNote(null);
        loadTask(); loadComments(); loadAttachments(); loadHistory();
    }, [loadTask, loadComments, loadAttachments, loadHistory]);

    const refreshAll = async () => {
        await Promise.all([loadTask(), loadHistory()]);
        onChanged();
    };

    const changeStatus = async (status, note) => {
        setBusy(true); setError('');
        try {
            await api.post(`${base}status/`, { status, completion_note: note || '' });
            setDoneNote(null);
            await refreshAll();
        } catch (err) {
            setError(errorText(err, 'Could not change the status.'));
        } finally { setBusy(false); }
    };

    const postComment = async (e) => {
        e.preventDefault();
        if (!newComment.trim()) return;
        setBusy(true); setError('');
        try {
            await api.post(`${base}comments/`, { content: newComment });
            setNewComment('');
            await loadComments();
            onChanged();
        } catch (err) {
            setError(errorText(err, 'Could not post the comment.'));
        } finally { setBusy(false); }
    };

    const uploadFiles = async (fileList) => {
        const files = Array.from(fileList || []);
        if (!files.length) return;
        const fileError = checkFiles(files);
        if (fileError) { setError(fileError); return; }
        setBusy(true); setError('');
        try {
            const fd = new FormData();
            files.forEach((f) => fd.append('files', f));
            await api.post(`${base}attachments/`, fd, { headers: { 'Content-Type': 'multipart/form-data' } });
            await Promise.all([loadAttachments(), refreshAll()]);
        } catch (err) {
            setError(errorText(err, 'Upload failed.'));
        } finally { setBusy(false); }
    };

    const download = async (att) => {
        try {
            const res = await api.get(`${base}attachments/${att.id}/`, { responseType: 'blob' });
            const url = URL.createObjectURL(res.data);
            const a = document.createElement('a');
            a.href = url;
            a.download = att.original_name || 'attachment';
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch {
            setError('Download failed.');
        }
    };

    const removeAttachment = async (att) => {
        if (!window.confirm(`Delete "${att.original_name}"?`)) return;
        setBusy(true); setError('');
        try {
            await api.delete(`${base}attachments/${att.id}/`);
            await Promise.all([loadAttachments(), refreshAll()]);
        } catch (err) {
            setError(errorText(err, 'Could not delete the attachment.'));
        } finally { setBusy(false); }
    };

    const startEdit = () => {
        setEditForm({
            title: task.title, description: task.description, priority: task.priority,
            due_date: toLocalInput(task.due_date), assigned_to: task.assigned_to,
        });
        setEditing(true);
        api.get('academics/assignable-users/').then((r) => setAssignable(r.data || [])).catch(() => setAssignable([]));
    };

    const saveEdit = async (e) => {
        e.preventDefault();
        setBusy(true); setError('');
        try {
            const payload = {
                title: editForm.title, description: editForm.description, priority: editForm.priority,
                due_date: fromLocalInput(editForm.due_date),
            };
            if (Number(editForm.assigned_to) !== task.assigned_to) payload.assigned_to = Number(editForm.assigned_to);
            await api.patch(base, payload);
            setEditing(false);
            await refreshAll();
        } catch (err) {
            setError(errorText(err, 'Could not save the changes.'));
        } finally { setBusy(false); }
    };

    const deleteTask = async () => {
        if (!window.confirm('Delete this task? It will be removed for everyone.')) return;
        setBusy(true);
        try {
            await api.delete(base);
            onChanged();
            onClose();
        } catch (err) {
            setError(errorText(err, 'Could not delete the task.'));
            setBusy(false);
        }
    };

    const perms = task?.permissions || {};
    const statusTargets = (perms.allowed_statuses || []).slice().sort(
        (a, b) => ['IN_PROGRESS', 'DONE', 'OPEN', 'CANCELLED'].indexOf(a) - ['IN_PROGRESS', 'DONE', 'OPEN', 'CANCELLED'].indexOf(b));
    // The current assignee stays selectable even if no longer in the assignable list
    const reassignOptions = task && !assignable.some((u) => u.id === task.assigned_to)
        ? [{ id: task.assigned_to, name: task.assigned_to_name, role: '' }, ...assignable] : assignable;

    return (
        <div className="fixed inset-0 z-50 flex justify-end">
            <div className="absolute inset-0 bg-slate-900/30" onClick={onClose} />
            <aside className="relative w-full max-w-xl h-full bg-white shadow-2xl border-l border-slate-200 flex flex-col">
                <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
                    <h2 className="font-bold text-slate-800">Task Details</h2>
                    <button onClick={onClose} className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg"><X size={18} /></button>
                </div>

                {loadError && <p className="p-5 text-sm text-rose-600">{loadError}</p>}
                {!task && !loadError && <p className="p-5 text-sm text-slate-400">Loading...</p>}

                {task && (
                    <div className="flex-1 overflow-y-auto">
                        <div className="p-5 space-y-4">
                            {!editing ? (
                                <>
                                    <div className="flex flex-wrap gap-2 items-center">
                                        <Badge className={STATUS_META[task.status]?.cls}>{STATUS_META[task.status]?.label}</Badge>
                                        <Badge className={PRIORITY_META[task.priority]}>{task.priority}</Badge>
                                        {task.is_overdue && <Badge className="bg-rose-50 text-rose-600 border-rose-200">Overdue</Badge>}
                                    </div>
                                    <h3 className="text-lg font-bold text-slate-800 leading-snug">{task.title}</h3>
                                    {task.description && <p className="text-sm text-slate-600 whitespace-pre-line">{task.description}</p>}
                                    <dl className="grid grid-cols-2 gap-3 text-xs">
                                        <div><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Assigned to</dt><dd className="text-slate-700 font-medium mt-0.5">{task.assigned_to_name}</dd></div>
                                        <div><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Assigned by</dt><dd className="text-slate-700 font-medium mt-0.5">{task.assigned_by_name || '—'}</dd></div>
                                        <div><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Due</dt><dd className={`font-medium mt-0.5 ${task.is_overdue ? 'text-rose-600' : 'text-slate-700'}`}>{fmtDateTime(task.due_date)}</dd></div>
                                        <div><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Created</dt><dd className="text-slate-700 font-medium mt-0.5">{fmtDateTime(task.created_at)}</dd></div>
                                        {task.completed_at && (
                                            <div className="col-span-2"><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Completed</dt><dd className="text-slate-700 font-medium mt-0.5">{fmtDateTime(task.completed_at)} by {task.completed_by_name}</dd></div>
                                        )}
                                        {task.completion_note && (
                                            <div className="col-span-2"><dt className="text-slate-400 font-semibold uppercase tracking-wider text-[10px]">Completion note</dt><dd className="text-slate-700 mt-0.5 whitespace-pre-line">{task.completion_note}</dd></div>
                                        )}
                                    </dl>

                                    <div className="flex flex-wrap gap-2 pt-1">
                                        {statusTargets.map((s) => (
                                            <button key={s} disabled={busy}
                                                onClick={() => (s === 'DONE' ? setDoneNote('') : changeStatus(s))}
                                                className={`px-3 py-1.5 rounded-lg text-xs font-semibold border disabled:opacity-50 ${s === 'DONE' ? 'bg-emerald-600 text-white border-emerald-600 hover:bg-emerald-700' : s === 'CANCELLED' ? 'text-rose-600 border-rose-200 hover:bg-rose-50' : 'text-slate-700 border-slate-200 hover:bg-slate-50'}`}>
                                                {STATUS_ACTION_LABEL[s]}
                                            </button>
                                        ))}
                                        {perms.can_edit && (
                                            <button onClick={startEdit} className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 text-slate-700 hover:bg-slate-50 flex items-center gap-1"><Pencil size={12} /> Edit</button>
                                        )}
                                        {perms.can_delete && (
                                            <button onClick={deleteTask} disabled={busy} className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-rose-200 text-rose-600 hover:bg-rose-50 flex items-center gap-1"><Trash2 size={12} /> Delete</button>
                                        )}
                                    </div>

                                    {doneNote !== null && (
                                        <div className="border border-emerald-200 bg-emerald-50/50 rounded-lg p-3 space-y-2">
                                            <label className={labelCls}>Completion note (optional)</label>
                                            <textarea value={doneNote} onChange={(e) => setDoneNote(e.target.value)} className={`${inputCls} min-h-[70px] bg-white`} placeholder="What was done?" />
                                            <div className="flex gap-2">
                                                <button onClick={() => setDoneNote(null)} className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 text-slate-600 bg-white">Cancel</button>
                                                <button disabled={busy} onClick={() => changeStatus('DONE', doneNote)} className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 text-white disabled:opacity-50">Confirm Done</button>
                                            </div>
                                        </div>
                                    )}
                                </>
                            ) : (
                                <form onSubmit={saveEdit} className="space-y-3">
                                    <div><label className={labelCls}>Title</label><input required maxLength={255} value={editForm.title} onChange={(e) => setEditForm({ ...editForm, title: e.target.value })} className={inputCls} /></div>
                                    <div><label className={labelCls}>Description</label><textarea value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} className={`${inputCls} min-h-[80px]`} /></div>
                                    <div className="grid grid-cols-2 gap-3">
                                        <div><label className={labelCls}>Priority</label>
                                            <select value={editForm.priority} onChange={(e) => setEditForm({ ...editForm, priority: e.target.value })} className={inputCls}>
                                                {['LOW', 'MEDIUM', 'HIGH', 'URGENT'].map((p) => <option key={p} value={p}>{p}</option>)}
                                            </select>
                                        </div>
                                        <div><label className={labelCls}>Due Date</label><input type="datetime-local" value={editForm.due_date} onChange={(e) => setEditForm({ ...editForm, due_date: e.target.value })} className={inputCls} /></div>
                                    </div>
                                    <div><label className={labelCls}>Assigned to</label>
                                        <select value={editForm.assigned_to} onChange={(e) => setEditForm({ ...editForm, assigned_to: e.target.value })} className={inputCls}>
                                            {reassignOptions.map((u) => <option key={u.id} value={u.id}>{u.name}{u.role ? ` (${u.role.replace('_', ' ')})` : ''}</option>)}
                                        </select>
                                    </div>
                                    <div className="flex gap-2">
                                        <button type="button" onClick={() => setEditing(false)} className="flex-1 py-2 border border-slate-200 text-slate-600 font-semibold rounded-lg text-sm">Cancel</button>
                                        <button type="submit" disabled={busy} className="flex-1 py-2 bg-slate-800 text-white font-semibold rounded-lg text-sm disabled:opacity-50">Save</button>
                                    </div>
                                </form>
                            )}
                            {error && <p className="text-sm text-rose-600 whitespace-pre-line">{error}</p>}
                        </div>

                        <div className="border-t border-slate-200">
                            <div className="flex px-5 gap-4 border-b border-slate-100">
                                {[
                                    { id: 'comments', label: `Comments (${comments.length})`, icon: MessageSquare },
                                    { id: 'attachments', label: `Files (${attachments.length})`, icon: Paperclip },
                                    { id: 'history', label: 'History', icon: History },
                                ].map((t) => (
                                    <button key={t.id} onClick={() => setTab(t.id)}
                                        className={`py-3 text-xs font-semibold border-b-2 -mb-px flex items-center gap-1.5 ${tab === t.id ? 'border-indigo-600 text-indigo-600' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>
                                        <t.icon size={13} /> {t.label}
                                    </button>
                                ))}
                            </div>

                            <div className="p-5">
                                {tab === 'comments' && (
                                    <div className="space-y-3">
                                        {comments.length === 0 && <p className="text-xs text-slate-400">No comments yet.</p>}
                                        {comments.map((c) => (
                                            <div key={c.id} className="bg-slate-50 border border-slate-100 rounded-lg p-3">
                                                <div className="flex justify-between text-[11px] mb-1"><span className="font-semibold text-slate-700">{c.author_name || 'Removed user'}</span><span className="text-slate-400">{fmtDateTime(c.created_at)}</span></div>
                                                <p className="text-sm text-slate-600 whitespace-pre-line">{c.content}</p>
                                            </div>
                                        ))}
                                        <form onSubmit={postComment} className="flex gap-2 pt-1">
                                            <input value={newComment} onChange={(e) => setNewComment(e.target.value)} maxLength={5000} placeholder="Write a comment..." className={inputCls} />
                                            <button type="submit" disabled={busy || !newComment.trim()} className="px-3 bg-slate-800 text-white rounded-lg disabled:opacity-40"><Send size={14} /></button>
                                        </form>
                                    </div>
                                )}

                                {tab === 'attachments' && (
                                    <div className="space-y-2">
                                        {attachments.length === 0 && <p className="text-xs text-slate-400">No files attached.</p>}
                                        {attachments.map((a) => (
                                            <div key={a.id} className="flex items-center gap-3 border border-slate-100 rounded-lg px-3 py-2">
                                                <FileText size={16} className="text-slate-400 shrink-0" />
                                                <div className="flex-1 min-w-0">
                                                    <p className="text-sm font-medium text-slate-700 truncate">{a.original_name}</p>
                                                    <p className="text-[11px] text-slate-400">{fmtSize(a.size)} · {a.uploaded_by_name || '—'} · {fmtDateTime(a.uploaded_at)}</p>
                                                </div>
                                                <button onClick={() => download(a)} className="p-1.5 text-slate-500 hover:text-indigo-600" title="Download"><Download size={15} /></button>
                                                {a.can_delete && (
                                                    <button onClick={() => removeAttachment(a)} disabled={busy} className="p-1.5 text-slate-400 hover:text-rose-600" title="Delete"><Trash2 size={15} /></button>
                                                )}
                                            </div>
                                        ))}
                                        <label className="inline-flex items-center gap-2 mt-2 px-3 py-1.5 border border-dashed border-slate-300 rounded-lg text-xs font-semibold text-slate-600 cursor-pointer hover:bg-slate-50">
                                            <Paperclip size={13} /> {busy ? 'Uploading...' : 'Attach files'}
                                            <input type="file" multiple accept={ALLOWED_EXT} className="hidden" disabled={busy}
                                                onChange={(e) => { uploadFiles(e.target.files); e.target.value = ''; }} />
                                        </label>
                                        <p className="text-[11px] text-slate-400">PDF, images, Word, Excel, PowerPoint. Max {MAX_FILE_MB} MB each.</p>
                                    </div>
                                )}

                                {tab === 'history' && (
                                    <ol className="space-y-3">
                                        {historyRows.map((h) => (
                                            <li key={h.id} className="text-xs border-l-2 border-slate-200 pl-3">
                                                <p className="text-slate-700"><span className="font-semibold">{h.actor_name || 'System'}</span> · {h.action_label}</p>
                                                <HistoryDetail row={h} />
                                                <p className="text-slate-400 mt-0.5">{fmtDateTime(h.created_at)}</p>
                                            </li>
                                        ))}
                                    </ol>
                                )}
                            </div>
                        </div>
                    </div>
                )}
            </aside>
        </div>
    );
};

const HistoryDetail = ({ row }) => {
    const keys = Array.from(new Set([...Object.keys(row.old_values || {}), ...Object.keys(row.new_values || {})]));
    if (!keys.length) return null;
    const show = (key, v) => {
        if (v === null || v === undefined || v === '') return '—';
        if (key === 'due_date') return fmtDateTime(v);
        if (key === 'assigned_to') return `user #${v}`;
        return String(v);
    };
    return (
        <div className="text-slate-500 mt-0.5 space-y-0.5">
            {keys.map((k) => (
                <p key={k}>
                    {k.replace(/_/g, ' ')}: {k in (row.old_values || {}) && <><span className="line-through">{show(k, row.old_values[k])}</span> → </>}
                    {show(k, (row.new_values || {})[k])}
                </p>
            ))}
        </div>
    );
};

// ------------------------------------------------------------------ Page

const AcademicTasksModule = () => {
    const { user } = useAuth();
    const navigate = useNavigate();
    const { taskId } = useParams();

    const role = user?.role;
    const isAdmin = ADMIN_ROLES.includes(role) || user?.is_superuser;
    const isManager = MANAGER_ROLES.includes(role);
    const modulePerms = user?.permissions?.ACADEMIC_TASKS;
    const canCreate = role === 'SUPER_ADMIN' || user?.is_superuser || ((isAdmin || isManager) && modulePerms?.add === true);

    const tabs = useMemo(() => {
        const list = [{ id: 'assigned_to_me', label: 'Assigned to me' }];
        if (isAdmin || isManager) {
            list.push({ id: 'created_by_me', label: 'Created by me' });
            list.push({ id: 'my_team', label: isAdmin ? 'All tasks' : 'My team' });
        }
        return list;
    }, [isAdmin, isManager]);

    const [tab, setTab] = useState(() => ((isAdmin || isManager) ? 'created_by_me' : 'assigned_to_me'));
    const [filters, setFilters] = useState({ search: '', status: 'OPEN,IN_PROGRESS', priority: '', overdue: false, due_after: '', due_before: '' });
    const [debouncedSearch, setDebouncedSearch] = useState('');
    const [page, setPage] = useState(1);
    const [data, setData] = useState({ results: [], count: 0 });
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [showCreate, setShowCreate] = useState(false);

    useEffect(() => {
        const t = setTimeout(() => setDebouncedSearch(filters.search), 350);
        return () => clearTimeout(t);
    }, [filters.search]);

    const fetchTasks = useCallback(async () => {
        setLoading(true);
        setError('');
        try {
            const params = { tab, page, page_size: PAGE_SIZE, ordering: 'due_date' };
            if (debouncedSearch) params.search = debouncedSearch;
            if (filters.status) params.status = filters.status;
            if (filters.priority) params.priority = filters.priority;
            if (filters.overdue) params.overdue = 'true';
            if (filters.due_after) params.due_after = filters.due_after;
            if (filters.due_before) params.due_before = filters.due_before;
            const res = await api.get('academics/tasks/', { params });
            setData({ results: res.data.results || res.data || [], count: res.data.count ?? (res.data.length || 0) });
        } catch (err) {
            setError(err?.response?.status === 403 ? 'You do not have access to Academic Tasks.' : 'Could not load tasks.');
            setData({ results: [], count: 0 });
        } finally {
            setLoading(false);
        }
    }, [tab, page, debouncedSearch, filters.status, filters.priority, filters.overdue, filters.due_after, filters.due_before]);

    useEffect(() => { fetchTasks(); }, [fetchTasks]);
    useEffect(() => { setPage(1); }, [tab, debouncedSearch, filters.status, filters.priority, filters.overdue, filters.due_after, filters.due_before]);

    const totalPages = Math.max(1, Math.ceil(data.count / PAGE_SIZE));
    const setFilter = (key, value) => setFilters((prev) => ({ ...prev, [key]: value }));

    return (
        <div className="min-h-screen pb-20 px-4 md:px-8">
            <div className="flex flex-col md:flex-row justify-between items-start md:items-center mb-6 gap-4">
                <div>
                    <h1 className="text-2xl font-bold text-slate-800">Academic Tasks</h1>
                    <p className="text-slate-500 text-sm mt-1">Assign and track work for teachers, mentors and coordinators.</p>
                </div>
                {canCreate && (
                    <button onClick={() => setShowCreate(true)} className="flex items-center gap-2 px-4 py-2 bg-slate-800 text-white rounded-lg font-semibold text-sm hover:bg-slate-900 shadow-sm">
                        <Plus size={16} /> New Task
                    </button>
                )}
            </div>

            <div className="flex gap-1 p-1 bg-slate-100 rounded-xl w-fit mb-4">
                {tabs.map((t) => (
                    <button key={t.id} onClick={() => setTab(t.id)}
                        className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition-all ${tab === t.id ? 'bg-white text-indigo-600 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}>
                        {t.label}
                    </button>
                ))}
            </div>

            <div className="bg-white border border-slate-200 rounded-xl p-3 mb-4 grid grid-cols-1 md:grid-cols-6 gap-3 items-end">
                <div className="md:col-span-2">
                    <label className={labelCls}>Search</label>
                    <div className="relative">
                        <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                        <input value={filters.search} onChange={(e) => setFilter('search', e.target.value)} placeholder="Title, description or assignee" className={`${inputCls} pl-8`} />
                    </div>
                </div>
                <div>
                    <label className={labelCls}>Status</label>
                    <select value={filters.status} onChange={(e) => setFilter('status', e.target.value)} className={inputCls}>
                        <option value="OPEN,IN_PROGRESS">Active</option>
                        <option value="">All</option>
                        <option value="OPEN">Open</option>
                        <option value="IN_PROGRESS">In Progress</option>
                        <option value="DONE">Done</option>
                        <option value="CANCELLED">Cancelled</option>
                    </select>
                </div>
                <div>
                    <label className={labelCls}>Priority</label>
                    <select value={filters.priority} onChange={(e) => setFilter('priority', e.target.value)} className={inputCls}>
                        <option value="">All</option>
                        <option value="URGENT">Urgent</option>
                        <option value="HIGH">High</option>
                        <option value="MEDIUM">Medium</option>
                        <option value="LOW">Low</option>
                    </select>
                </div>
                <div>
                    <label className={labelCls}>Due from</label>
                    <input type="date" value={filters.due_after} onChange={(e) => setFilter('due_after', e.target.value)} className={inputCls} />
                </div>
                <div>
                    <label className={labelCls}>Due to</label>
                    <input type="date" value={filters.due_before} onChange={(e) => setFilter('due_before', e.target.value)} className={inputCls} />
                </div>
                <label className="md:col-span-6 flex items-center gap-2 text-xs font-semibold text-slate-600">
                    <input type="checkbox" checked={filters.overdue} onChange={(e) => setFilter('overdue', e.target.checked)} />
                    Overdue only
                </label>
            </div>

            {error && (
                <div className="flex items-center gap-2 p-3 mb-4 bg-rose-50 border border-rose-200 text-rose-700 rounded-lg text-sm"><AlertCircle size={16} /> {error}</div>
            )}

            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
                <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                        <thead className="bg-slate-50 text-[10px] uppercase tracking-wider text-slate-500">
                            <tr>
                                <th className="text-left font-semibold px-4 py-3">Task</th>
                                <th className="text-left font-semibold px-4 py-3">Assigned to</th>
                                <th className="text-left font-semibold px-4 py-3">Assigned by</th>
                                <th className="text-left font-semibold px-4 py-3">Priority</th>
                                <th className="text-left font-semibold px-4 py-3">Status</th>
                                <th className="text-left font-semibold px-4 py-3">Due</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {loading && (
                                <tr><td colSpan={6} className="px-4 py-10 text-center text-slate-400 text-sm">Loading...</td></tr>
                            )}
                            {!loading && data.results.length === 0 && (
                                <tr><td colSpan={6} className="px-4 py-10 text-center text-slate-400 text-sm">No tasks found.</td></tr>
                            )}
                            {!loading && data.results.map((t) => (
                                <tr key={t.id} onClick={() => navigate(`/academic-tasks/${t.id}`)}
                                    className={`cursor-pointer hover:bg-slate-50 ${t.is_overdue ? 'bg-rose-50/40' : ''}`}>
                                    <td className="px-4 py-3">
                                        <p className="font-semibold text-slate-800">{t.title}</p>
                                        <p className="text-[11px] text-slate-400 flex items-center gap-3 mt-0.5">
                                            {t.comment_count > 0 && <span className="flex items-center gap-1"><MessageSquare size={11} /> {t.comment_count}</span>}
                                            {t.attachment_count > 0 && <span className="flex items-center gap-1"><Paperclip size={11} /> {t.attachment_count}</span>}
                                        </p>
                                    </td>
                                    <td className="px-4 py-3 text-slate-600"><span className="flex items-center gap-1.5"><User size={13} className="text-slate-400" /> {t.assigned_to_name}</span></td>
                                    <td className="px-4 py-3 text-slate-500">{t.assigned_by_name || '—'}</td>
                                    <td className="px-4 py-3"><Badge className={PRIORITY_META[t.priority]}>{t.priority}</Badge></td>
                                    <td className="px-4 py-3">
                                        <span className="flex items-center gap-1.5">
                                            {t.status === 'DONE' ? <CheckCircle2 size={13} className="text-emerald-500" /> : <Clock size={13} className="text-slate-400" />}
                                            <Badge className={STATUS_META[t.status]?.cls}>{STATUS_META[t.status]?.label}</Badge>
                                        </span>
                                    </td>
                                    <td className={`px-4 py-3 whitespace-nowrap ${t.is_overdue ? 'text-rose-600 font-semibold' : 'text-slate-600'}`}>
                                        <span className="flex items-center gap-1.5">
                                            {t.is_overdue ? <AlertCircle size={13} /> : <Calendar size={13} className="text-slate-400" />}
                                            {t.due_date ? fmtDateTime(t.due_date) : '—'}
                                        </span>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                {data.count > PAGE_SIZE && (
                    <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100 text-xs text-slate-500">
                        <span>{data.count} tasks</span>
                        <div className="flex items-center gap-2">
                            <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="p-1.5 border border-slate-200 rounded-lg disabled:opacity-40"><ChevronLeft size={14} /></button>
                            <span>Page {page} of {totalPages}</span>
                            <button disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)} className="p-1.5 border border-slate-200 rounded-lg disabled:opacity-40"><ChevronRight size={14} /></button>
                        </div>
                    </div>
                )}
            </div>

            {showCreate && (
                <CreateTaskModal
                    onClose={() => setShowCreate(false)}
                    onCreated={() => { setShowCreate(false); setTab((isAdmin || isManager) ? 'created_by_me' : tab); fetchTasks(); }}
                />
            )}
            {taskId && (
                <TaskDrawer taskId={taskId} onClose={() => navigate('/academic-tasks')} onChanged={fetchTasks} />
            )}
        </div>
    );
};

export default AcademicTasksModule;
