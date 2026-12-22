import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronDown, Edit2, Info, Plus, Shield, Smartphone, Trash2, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
    createAppIconSchedule, deleteAppIconSchedule, getAppConfig, listAppIconChoices, listAppIconSchedules,
    updateAppIconSchedule,
} from '../api/appIcon';

const EMPTY_FORM = { icon: '', start: '', end: '', note: '' };

const inputClass = 'w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg focus:bg-white focus:ring-2 focus:ring-indigo-100 focus:border-indigo-400 outline-none text-sm text-slate-700 transition-all';
const iconButton = 'inline-flex items-center justify-center w-8 h-8 bg-white border border-slate-200 text-slate-500 rounded-lg transition-colors shadow-sm';

// Dates come as 'YYYY-MM-DD' (IST calendar dates). Format them without going through UTC.
const formatDay = (value) => {
    if (!value) return '—';
    const [y, m, d] = value.split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};

const errorOf = (err, fallback) => err?.response?.data?.error || fallback;

// DRF validation errors are { field: [messages] }; anything else becomes a form-level message.
const formErrorsOf = (err, fallback) => {
    const data = err?.response?.data;
    if (err?.response?.status === 400 && data && typeof data === 'object' && !data.error) {
        return Object.fromEntries(Object.entries(data).map(([k, v]) => [k, Array.isArray(v) ? v : [String(v)]]));
    }
    return { non_field_errors: [errorOf(err, fallback)] };
};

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

const AppIconModule = () => {
    const { user } = useAuth();
    const [schedules, setSchedules] = useState([]);
    const [choices, setChoices] = useState([]);
    const [liveIcon, setLiveIcon] = useState(null); // null = loading, '' = unknown
    const [loading, setLoading] = useState(true);
    const [accessDenied, setAccessDenied] = useState(false);
    const [notice, setNotice] = useState(null); // { type: 'error' | 'success', text }

    const [formOpen, setFormOpen] = useState(false);
    const [editing, setEditing] = useState(null); // schedule row or null (= add)
    const [form, setForm] = useState(EMPTY_FORM);
    const [formErrors, setFormErrors] = useState({});
    const [saving, setSaving] = useState(false);

    const [deleteTarget, setDeleteTarget] = useState(null);
    const [busyId, setBusyId] = useState(null);

    const loadLiveIcon = useCallback(async () => {
        try {
            const res = await getAppConfig();
            setLiveIcon(res.data?.icon || '');
        } catch {
            setLiveIcon('');
        }
    }, []);

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const [schedulesRes, choicesRes] = await Promise.all([listAppIconSchedules(), listAppIconChoices()]);
            setSchedules(Array.isArray(schedulesRes.data) ? schedulesRes.data : (schedulesRes.data?.results || []));
            setChoices(Array.isArray(choicesRes.data) ? choicesRes.data : []);
        } catch (err) {
            if (err?.response?.status === 403) setAccessDenied(true);
            else setNotice({ type: 'error', text: errorOf(err, 'Could not load app icon schedules.') });
        } finally {
            setLoading(false);
        }
        loadLiveIcon();
    }, [loadLiveIcon]);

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
                <p className="text-slate-600 text-sm">Only Super Admins can manage the app icon.</p>
            </div>
        );
    }

    const labelOf = (value) => choices.find((c) => c.value === value)?.label || value;
    const activeSchedule = schedules.find((s) => s.is_active_now);

    // Keep a stored icon selectable when editing even if it is no longer in the app's list.
    const iconOptions = editing && editing.icon && !choices.some((c) => c.value === editing.icon)
        ? [...choices, { value: editing.icon, label: `${editing.icon} (not in the app)` }]
        : choices;

    const openAdd = () => {
        setEditing(null);
        setForm(EMPTY_FORM);
        setFormErrors({});
        setFormOpen(true);
    };

    const openEdit = (schedule) => {
        setEditing(schedule);
        setForm({ icon: schedule.icon, start: schedule.start, end: schedule.end, note: schedule.note || '' });
        setFormErrors({});
        setFormOpen(true);
    };

    const handleSave = async (e) => {
        e.preventDefault();
        if (form.start && form.end && form.start > form.end) {
            setFormErrors({ end: ['End date must be on or after the start date.'] });
            return;
        }
        setSaving(true);
        setFormErrors({});
        const payload = { icon: form.icon, start: form.start, end: form.end, note: form.note };
        try {
            if (editing) {
                await updateAppIconSchedule(editing.id, payload);
                setNotice({ type: 'success', text: 'Schedule saved.' });
            } else {
                await createAppIconSchedule(payload);
                setNotice({ type: 'success', text: 'Schedule added.' });
            }
            setFormOpen(false);
            load();
        } catch (err) {
            setFormErrors(formErrorsOf(err, 'Could not save the schedule.'));
        } finally {
            setSaving(false);
        }
    };

    const confirmDelete = async () => {
        const schedule = deleteTarget;
        setBusyId(schedule.id);
        try {
            await deleteAppIconSchedule(schedule.id);
            setDeleteTarget(null);
            setNotice({ type: 'success', text: 'Schedule deleted.' });
            load();
        } catch (err) {
            setDeleteTarget(null);
            setNotice({ type: 'error', text: errorOf(err, 'Could not delete the schedule.') });
        } finally {
            setBusyId(null);
        }
    };

    const fieldError = (name) => formErrors[name]?.[0];
    const formLevelError = formErrors.non_field_errors?.[0] || formErrors.error?.[0];

    return (
        <div className="p-6 max-w-6xl mx-auto space-y-6 animate-fadeIn">
            <header className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
                <div>
                    <h1 className="text-2xl font-bold text-slate-800 tracking-tight">App Icon</h1>
                    <p className="text-slate-500 mt-1 text-xs">
                        Schedule festival icons for the Natya 360 Android app. Dates are India time (IST), start and end included.
                    </p>
                </div>
                <button
                    onClick={openAdd}
                    className="flex items-center gap-1.5 px-4 py-2 bg-indigo-600 text-white font-semibold rounded-lg shadow-sm transition-colors hover:bg-indigo-700 active:scale-95 text-xs"
                >
                    <Plus size={15} />
                    Add schedule
                </button>
            </header>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex items-center gap-4">
                    <div className="w-12 h-12 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center border border-indigo-100">
                        <Smartphone size={22} />
                    </div>
                    <div>
                        <p className="text-xs font-semibold uppercase text-slate-400 tracking-wider">Live icon today</p>
                        <p className="text-lg font-bold text-slate-800 leading-tight mt-0.5">
                            {liveIcon === null ? 'Loading…' : (liveIcon ? labelOf(liveIcon) : 'Unavailable')}
                        </p>
                        <p className="text-xs text-slate-400 mt-0.5">
                            {activeSchedule
                                ? `From schedule ${formatDay(activeSchedule.start)} – ${formatDay(activeSchedule.end)}`
                                : (liveIcon ? 'No schedule covers today, so the app shows the default icon.' : '')}
                        </p>
                    </div>
                </div>
                <div className="flex gap-3 px-4 py-4 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-sm">
                    <Info size={18} className="shrink-0 mt-0.5" />
                    <span>
                        New icon designs need an app update. Only icons included in the app appear here.
                        <span className="block text-xs text-amber-700/80 mt-1">
                            Phones switch icon the next time the app is opened and then closed.
                        </span>
                    </span>
                </div>
            </div>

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
                    <table className="w-full text-left border-collapse min-w-[720px]">
                        <thead>
                            <tr className="bg-slate-50 border-b border-slate-200">
                                {['Icon', 'Start', 'End', 'Note'].map((h) => (
                                    <th key={h} className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider">{h}</th>
                                ))}
                                <th className="px-6 py-3 text-xs font-semibold uppercase text-slate-500 tracking-wider text-right">Control</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {loading && schedules.length === 0 && (
                                <tr><td colSpan={5} className="px-6 py-10 text-center text-sm text-slate-400">Loading…</td></tr>
                            )}
                            {!loading && schedules.length === 0 && (
                                <tr><td colSpan={5} className="px-6 py-10 text-center text-sm text-slate-400">No schedules yet. The app shows the default icon.</td></tr>
                            )}
                            {schedules.map((s) => (
                                <tr key={s.id} className="hover:bg-slate-50/50 transition-colors">
                                    <td className="px-6 py-4">
                                        <div className="flex items-center gap-2">
                                            <span className="font-semibold text-slate-800 text-sm">{labelOf(s.icon)}</span>
                                            {s.is_active_now && (
                                                <span className="px-2.5 py-1 rounded-md text-xs font-semibold tracking-wide inline-block bg-emerald-50 border border-emerald-100 text-emerald-600">
                                                    Active now
                                                </span>
                                            )}
                                        </div>
                                    </td>
                                    <td className="px-6 py-4 text-sm text-slate-700 whitespace-nowrap">{formatDay(s.start)}</td>
                                    <td className="px-6 py-4 text-sm text-slate-700 whitespace-nowrap">{formatDay(s.end)}</td>
                                    <td className="px-6 py-4 text-sm text-slate-500">{s.note || '—'}</td>
                                    <td className="px-6 py-4 text-right space-x-2 whitespace-nowrap">
                                        <button title="Edit" onClick={() => openEdit(s)} className={`${iconButton} hover:text-indigo-600 hover:border-indigo-300`}>
                                            <Edit2 size={14} />
                                        </button>
                                        <button
                                            title="Delete"
                                            disabled={busyId === s.id}
                                            onClick={() => setDeleteTarget(s)}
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

            {/* Add / edit */}
            <Modal
                open={formOpen}
                onClose={() => setFormOpen(false)}
                title={editing ? 'Edit icon schedule' : 'Add icon schedule'}
                subtitle="If schedules overlap, the one with the latest start date is used."
            >
                <form onSubmit={handleSave} className="px-6 py-5 space-y-4">
                    {formLevelError && (
                        <div className="px-3 py-2 rounded-lg bg-rose-50 border border-rose-100 text-rose-700 text-xs">{formLevelError}</div>
                    )}
                    <div>
                        <label className="block text-xs font-semibold text-slate-500 mb-1">Icon</label>
                        <div className="relative">
                            <select
                                required
                                value={form.icon}
                                onChange={(e) => setForm({ ...form, icon: e.target.value })}
                                className={`${inputClass} appearance-none`}
                            >
                                <option value="">Choose an icon…</option>
                                {iconOptions.map((c) => (
                                    <option key={c.value} value={c.value}>{c.label}</option>
                                ))}
                            </select>
                            <ChevronDown className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" size={14} />
                        </div>
                        {fieldError('icon') && <p className="text-xs text-rose-600 mt-1">{fieldError('icon')}</p>}
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block text-xs font-semibold text-slate-500 mb-1">Start date</label>
                            <input type="date" required className={inputClass} value={form.start}
                                onChange={(e) => setForm({ ...form, start: e.target.value })} />
                            {fieldError('start') && <p className="text-xs text-rose-600 mt-1">{fieldError('start')}</p>}
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-500 mb-1">End date</label>
                            <input type="date" required className={inputClass} value={form.end} min={form.start || undefined}
                                onChange={(e) => setForm({ ...form, end: e.target.value })} />
                            {fieldError('end') && <p className="text-xs text-rose-600 mt-1">{fieldError('end')}</p>}
                        </div>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-slate-500 mb-1">Note (optional)</label>
                        <input className={inputClass} value={form.note} maxLength={200} placeholder="e.g. Christmas 2026"
                            onChange={(e) => setForm({ ...form, note: e.target.value })} />
                        {fieldError('note') && <p className="text-xs text-rose-600 mt-1">{fieldError('note')}</p>}
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                        <button type="button" onClick={() => setFormOpen(false)}
                            className="px-4 py-2 text-sm font-medium text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors">
                            Cancel
                        </button>
                        <button type="submit" disabled={saving}
                            className="px-5 py-2 text-sm font-semibold text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors flex items-center gap-2 disabled:opacity-60">
                            {editing ? 'Save changes' : <><Plus size={15} /> Add schedule</>}
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Delete confirmation */}
            <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete icon schedule?">
                {deleteTarget && (
                    <div className="px-6 py-5 space-y-4">
                        <p className="text-sm text-slate-600">
                            You are deleting the <span className="font-semibold text-slate-800">{labelOf(deleteTarget.icon)}</span> schedule
                            {' '}({formatDay(deleteTarget.start)} – {formatDay(deleteTarget.end)}).
                        </p>
                        {deleteTarget.is_active_now && (
                            <p className="text-sm text-amber-700">
                                This schedule is active now. Phones go back to the icon of any other schedule covering today, or the default icon, the next time the app is opened and closed.
                            </p>
                        )}
                        <div className="flex justify-end gap-2 pt-2">
                            <button type="button" onClick={() => setDeleteTarget(null)}
                                className="px-4 py-2 text-sm font-medium text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors">
                                Cancel
                            </button>
                            <button type="button" onClick={confirmDelete} disabled={busyId === deleteTarget.id}
                                className="px-5 py-2 text-sm font-semibold text-white bg-rose-600 hover:bg-rose-700 rounded-lg transition-colors flex items-center gap-2 disabled:opacity-60">
                                <Trash2 size={15} /> Delete schedule
                            </button>
                        </div>
                    </div>
                )}
            </Modal>
        </div>
    );
};

export default AppIconModule;
