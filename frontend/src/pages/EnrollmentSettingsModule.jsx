// /admin/enrollment: Admin / Super Admin only. Workflow on/off and go-live time, Academic Admin Leads,
// "Start enrollment" for Converted students with no workflow, and every workflow (with Cancel).
import { useCallback, useEffect, useState } from 'react';
import { motion } from 'framer-motion';

const MotionDiv = motion.div;
import { Search, X } from 'lucide-react';
import { enrollmentApi, errorText } from '../api/enrollment';
import BodyPortal from '../components/enrollment/BodyPortal';
import EnrollmentList from '../components/enrollment/EnrollmentList';
import { CANCEL_ACTION, fmtDateTime } from '../components/enrollment/stages';
import { canSeeSettings, useEnrollmentMe } from '../components/enrollment/useEnrollmentMe';

const ALL_FILTERS = [
    { key: 'active', label: 'In progress', params: { view: 'active' }, emptyText: 'No workflows in progress.' },
    { key: 'done', label: 'Handed over', params: { view: 'handed_over' }, emptyText: 'No students handed over yet.' },
    { key: 'onboarded', label: 'Onboarding completed', params: { view: 'handed_over', stage: 'ONBOARDING_COMPLETED' }, readOnly: true, emptyText: 'No students have completed onboarding yet.' },
    { key: 'cancelled', label: 'Cancelled', params: { view: 'cancelled' }, readOnly: true, emptyText: 'No cancelled workflows.' },
    { key: 'all', label: 'All', params: { view: 'all' }, emptyText: 'No workflows yet.' },
];
const MIN_SEARCH = 2;

const pad = (n) => String(n).padStart(2, '0');
const toLocalInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const userName = (u) => `${u.first_name || ''} ${u.last_name || ''}`.trim() || u.username || u.name;

const Card = ({ title, subtitle, children }) => (
    <section className="bg-white rounded-2xl border border-slate-200 shadow-sm p-5 sm:p-6">
        <h2 className="text-lg font-bold text-slate-900">{title}</h2>
        {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        <div className="mt-4">{children}</div>
    </section>
);

// ------------------------------------------------------------------ settings
const SettingsCard = ({ onSaved }) => {
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState('');
    const [saved, setSaved] = useState(null);
    const [isOn, setIsOn] = useState(false);
    const [goLive, setGoLive] = useState('');
    const [leads, setLeads] = useState([]);
    const [staffQuery, setStaffQuery] = useState('');
    const [staffResults, setStaffResults] = useState([]);
    const [staffTotal, setStaffTotal] = useState(0);
    const [staffLoading, setStaffLoading] = useState(false);
    const [staffError, setStaffError] = useState(''); // the request failed (shown in red)
    const [staffNote, setStaffNote] = useState(''); // nobody matched / too short
    const [saving, setSaving] = useState(false);
    const [message, setMessage] = useState(null); // { kind, text }

    const apply = (data) => {
        setSaved(data);
        setIsOn(Boolean(data.go_live_at));
        setGoLive(toLocalInput(data.go_live_at));
        setLeads(data.academic_admin_leads || []);
    };

    const load = useCallback(async () => {
        setLoading(true);
        setLoadError('');
        try {
            const res = await enrollmentApi.getSettings();
            apply(res.data);
        } catch (err) {
            setLoadError(errorText(err, 'Could not load the settings.'));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => { load(); }, [load]);

    const searchStaff = async (e) => {
        e?.preventDefault();
        const q = staffQuery.trim();
        setStaffError('');
        setStaffNote('');
        if (q.length < MIN_SEARCH) {
            setStaffNote(`Type at least ${MIN_SEARCH} characters.`);
            return;
        }
        setStaffLoading(true);
        try {
            const res = await enrollmentApi.searchStaff(q);
            const rows = res.data?.results || [];
            setStaffResults(rows);
            setStaffTotal(res.data?.count ?? rows.length);
            if (rows.length === 0) setStaffNote('No active staff found.');
        } catch (err) {
            setStaffResults([]);
            setStaffTotal(0);
            setStaffError(errorText(err, 'Could not search staff. Please try again.'));
        } finally {
            setStaffLoading(false);
        }
    };

    const addLead = (u) => {
        if (!leads.some((l) => l.id === u.id)) setLeads([...leads, { id: u.id, name: u.name || userName(u), username: u.username, role: u.role, is_active: true }]);
    };

    const toggle = () => {
        if (!isOn && !goLive) setGoLive(toLocalInput(new Date().toISOString()));
        setIsOn(!isOn);
    };

    const save = async () => {
        if (saving) return;
        if (isOn && !goLive) {
            setMessage({ kind: 'error', text: 'Choose a go-live date and time, or turn the workflow off.' });
            return;
        }
        const date = isOn ? new Date(goLive) : null;
        if (isOn && Number.isNaN(date.getTime())) {
            setMessage({ kind: 'error', text: 'The go-live date and time is not valid.' });
            return;
        }
        setSaving(true);
        setMessage(null);
        try {
            const res = await enrollmentApi.saveSettings({
                go_live_at: isOn ? date.toISOString() : null,
                academic_admin_leads: leads.map((l) => l.id),
            });
            apply(res.data);
            setMessage({ kind: 'ok', text: 'Settings saved.' });
            onSaved?.();
        } catch (err) {
            setMessage({ kind: 'error', text: errorText(err, 'Could not save the settings.') });
        } finally {
            setSaving(false);
        }
    };

    if (loading) return <Card title="Settings"><div className="h-24 rounded-xl bg-slate-100 animate-pulse" /></Card>;
    if (loadError) {
        return (
            <Card title="Settings">
                <p className="text-rose-600 text-sm">{loadError}</p>
                <button onClick={load} className="mt-3 px-4 py-2 rounded-lg bg-slate-100 text-slate-700 text-sm font-bold hover:bg-slate-200">Retry</button>
            </Card>
        );
    }

    const wasOn = Boolean(saved?.go_live_at);
    return (
        <Card title="Settings" subtitle={saved?.updated_at ? `Last changed ${fmtDateTime(saved.updated_at)}` : 'Never saved: the workflow is off.'}>
            <div className="grid gap-5 lg:grid-cols-2">
                <div className="space-y-4">
                    <div className="flex items-center justify-between gap-3 p-3 rounded-xl bg-slate-50 border border-slate-100">
                        <div>
                            <div className="text-sm font-bold text-slate-800">Workflow</div>
                            <div className="text-xs text-slate-500">{isOn ? 'On from the go-live time' : 'Off: nothing new appears for anyone but Admins'}</div>
                        </div>
                        <button
                            onClick={toggle}
                            role="switch"
                            aria-checked={isOn}
                            className={`relative w-12 h-7 rounded-full transition-colors ${isOn ? 'bg-indigo-600' : 'bg-slate-300'}`}
                        >
                            <span className={`absolute top-1 left-1 w-5 h-5 rounded-full bg-white shadow transition-transform ${isOn ? 'translate-x-5' : ''}`} />
                        </button>
                    </div>
                    <div>
                        <label htmlFor="enrollment-go-live" className="block text-xs font-bold text-slate-600 mb-1.5">Go-live date and time</label>
                        <input
                            id="enrollment-go-live"
                            type="datetime-local"
                            value={goLive}
                            disabled={!isOn}
                            onChange={(e) => setGoLive(e.target.value)}
                            className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm disabled:bg-slate-50 disabled:text-slate-400"
                        />
                        <p className="text-[11px] text-slate-400 mt-1">Only students converted after this time start the workflow automatically.</p>
                    </div>
                    {wasOn && !isOn && (
                        <div className="p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-xs">
                            Turning off hides the enrollment screens and pop-ups, stops new workflows and blocks steps for everyone except Admins. The go-live time is cleared.
                        </div>
                    )}
                </div>

                <div>
                    <div className="text-xs font-bold text-slate-600 mb-1.5">Academic Admin Leads</div>
                    <div className="flex flex-wrap gap-2 min-h-[36px]">
                        {leads.map((l) => (
                            <span key={l.id} className={`inline-flex items-center gap-1.5 pl-3 pr-1.5 py-1 rounded-lg border text-xs font-bold ${l.is_active === false ? 'bg-rose-50 border-rose-100 text-rose-700' : 'bg-indigo-50 border-indigo-100 text-indigo-700'}`}>
                                {l.name}{l.username ? <span className="font-medium opacity-70">@{l.username}</span> : null}{l.is_active === false ? ' (inactive)' : ''}
                                <button onClick={() => setLeads(leads.filter((x) => x.id !== l.id))} className="p-0.5 rounded hover:bg-white/60" aria-label={`Remove ${l.name}`}>
                                    <X size={12} />
                                </button>
                            </span>
                        ))}
                        {leads.length === 0 && (
                            <div className="w-full p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-xs">
                                No Academic Admin Lead set: Admins get the follow-up alerts instead.
                            </div>
                        )}
                    </div>
                    <form onSubmit={searchStaff} className="mt-3 flex gap-2">
                        <input
                            value={staffQuery}
                            onChange={(e) => setStaffQuery(e.target.value)}
                            placeholder="Search staff by name or username"
                            className="flex-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                        />
                        <button type="submit" disabled={staffLoading} className="px-3 py-2 rounded-lg bg-slate-100 text-slate-700 text-sm font-bold hover:bg-slate-200 disabled:opacity-50">
                            {staffLoading ? '…' : 'Find'}
                        </button>
                    </form>
                    {staffError && <p className="mt-2 p-2 rounded-lg bg-rose-50 border border-rose-100 text-xs text-rose-700" role="alert">{staffError}</p>}
                    {staffNote && <p className="text-xs text-slate-500 mt-2">{staffNote}</p>}
                    {staffResults.length > 0 && (
                        <ul className="mt-2 max-h-48 overflow-y-auto border border-slate-100 rounded-xl divide-y divide-slate-50">
                            {staffResults.map((u) => (
                                <li key={u.id} className="flex items-center justify-between px-3 py-2 text-sm">
                                    <span className="min-w-0">
                                        <span className="font-semibold text-slate-800">{u.name || userName(u)}</span>{' '}
                                        <span className="text-xs text-slate-500">@{u.username}</span>{' '}
                                        <span className="text-xs text-slate-400">· {u.role_display || u.role}</span>
                                    </span>
                                    <button onClick={() => addLead(u)} disabled={leads.some((l) => l.id === u.id)} className="text-xs font-bold text-indigo-600 disabled:text-slate-300">
                                        {leads.some((l) => l.id === u.id) ? 'Added' : 'Add'}
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                    {staffResults.length > 0 && staffTotal > staffResults.length && (
                        <p className="text-xs text-slate-400 mt-1">Showing {staffResults.length} of {staffTotal}. Type more of the name to narrow the list.</p>
                    )}
                </div>
            </div>

            {message && (
                <div className={`mt-4 p-3 rounded-xl text-sm border ${message.kind === 'ok' ? 'bg-emerald-50 border-emerald-100 text-emerald-700' : 'bg-rose-50 border-rose-100 text-rose-700'}`} role="status">
                    {message.text}
                </div>
            )}
            <div className="mt-4 flex justify-end">
                <button onClick={save} disabled={saving} className="px-5 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-bold hover:bg-indigo-700 disabled:opacity-50">
                    {saving ? 'Saving…' : 'Save settings'}
                </button>
            </div>
        </Card>
    );
};

// ------------------------------------------------------------------ start enrollment
const StartCard = ({ enabled, onStarted }) => {
    const [query, setQuery] = useState('');
    const [searched, setSearched] = useState('');
    const [results, setResults] = useState(null);
    const [count, setCount] = useState(0);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const [confirm, setConfirm] = useState(null);
    const [starting, setStarting] = useState(false);
    const [startError, setStartError] = useState('');
    const [notice, setNotice] = useState('');

    const search = async (e) => {
        e?.preventDefault();
        const q = query.trim();
        if (q.length < MIN_SEARCH) {
            setError(`Type at least ${MIN_SEARCH} characters of a name, phone or ID.`);
            return;
        }
        setLoading(true);
        setError('');
        setNotice('');
        try {
            const res = await enrollmentApi.candidates({ search: q });
            setResults(res.data?.results || []);
            setCount(res.data?.count || 0);
            setSearched(q);
        } catch (err) {
            setError(errorText(err, 'Could not search.'));
        } finally {
            setLoading(false);
        }
    };

    const start = async () => {
        if (starting || !confirm) return;
        setStarting(true);
        setStartError('');
        try {
            await enrollmentApi.start(confirm.id);
            setResults((rows) => (rows || []).filter((r) => r.id !== confirm.id));
            setCount((c) => Math.max(0, c - 1));
            setNotice(`Enrollment started for ${confirm.name}.`);
            setConfirm(null);
            onStarted?.();
        } catch (err) {
            setStartError(errorText(err, 'Could not start the enrollment.'));
        } finally {
            setStarting(false);
        }
    };

    return (
        <Card title="Start enrollment" subtitle="Converted students with no workflow. Older students appear here too, so search for the student you mean.">
            {!enabled && (
                <div className="mb-3 p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-xs">The workflow is off. Turn it on to start enrollments.</div>
            )}
            <form onSubmit={search} className="flex gap-2">
                <div className="relative flex-1">
                    <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                    <input
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="Name, phone or student ID"
                        className="w-full pl-9 pr-3 py-2 border border-slate-200 rounded-lg text-sm"
                    />
                </div>
                <button type="submit" disabled={loading} className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-bold hover:bg-indigo-700 disabled:opacity-50">
                    {loading ? 'Searching…' : 'Search'}
                </button>
            </form>
            {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
            {notice && <p className="mt-2 text-sm text-emerald-700">{notice}</p>}

            {results && !loading && results.length === 0 && !error && (
                <p className="mt-4 text-sm text-slate-400">No Converted students without a workflow match “{searched}”.</p>
            )}
            {results && results.length > 0 && (
                <div className="mt-4 overflow-x-auto border border-slate-100 rounded-xl">
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="text-left text-[11px] uppercase tracking-wider text-slate-400 border-b border-slate-100">
                                <th className="px-4 py-2.5 font-bold">Student</th>
                                <th className="px-4 py-2.5 font-bold">Phone</th>
                                <th className="px-4 py-2.5 font-bold">Batch / Course</th>
                                <th className="px-4 py-2.5 font-bold">Mentor</th>
                                <th className="px-4 py-2.5" />
                            </tr>
                        </thead>
                        <tbody>
                            {results.map((r) => (
                                <tr key={r.id} className="border-b border-slate-50">
                                    <td className="px-4 py-2.5"><div className="font-bold text-slate-900">{r.name}</div><div className="text-xs text-slate-400">{r.crm_student_id}</div></td>
                                    <td className="px-4 py-2.5 text-slate-600">{r.mobile || '—'}</td>
                                    <td className="px-4 py-2.5 text-slate-600"><div>{r.batch_name || 'No batch'}</div><div className="text-xs text-slate-400">{r.course_name || ''}</div></td>
                                    <td className="px-4 py-2.5 text-slate-600">{r.primary_mentor_name || '—'}</td>
                                    <td className="px-4 py-2.5 text-right">
                                        <button onClick={() => { setStartError(''); setConfirm(r); }} disabled={!enabled} className="px-3 py-1.5 rounded-lg text-xs font-bold bg-indigo-50 text-indigo-700 border border-indigo-100 hover:bg-indigo-100 disabled:opacity-40">
                                            Start
                                        </button>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    {count > results.length && (
                        <p className="px-4 py-2 text-xs text-slate-400">Showing {results.length} of {count}. Narrow your search to see the rest.</p>
                    )}
                </div>
            )}

            {confirm && (
                <BodyPortal>
                <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[80]" onClick={starting ? undefined : () => setConfirm(null)}>
                    <MotionDiv initial={{ scale: 0.95, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="bg-white rounded-3xl p-6 w-full max-w-md shadow-2xl max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
                        <h2 className="text-xl font-bold text-slate-800">Start enrollment?</h2>
                        <p className="mt-2 text-sm text-slate-600">
                            <span className="font-bold">{confirm.name}</span> ({confirm.crm_student_id}{confirm.mobile ? `, ${confirm.mobile}` : ''})
                        </p>
                        <div className="mt-3 p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-xs">
                            The CRM does not record when a student converted, so older students appear in this list too. Start only for a new enrollment.
                            {confirm.batch_name ? ' Their batch mentor will be notified.' : ' They have no batch yet, so they wait for a mentor.'}
                        </div>
                        {startError && <div className="mt-3 p-3 rounded-xl bg-rose-50 border border-rose-100 text-rose-700 text-sm">{startError}</div>}
                        <div className="mt-5 grid grid-cols-2 gap-3">
                            <button onClick={() => setConfirm(null)} disabled={starting} className="py-3 bg-slate-100 text-slate-600 rounded-2xl font-bold hover:bg-slate-200 disabled:opacity-50">Back</button>
                            <button onClick={start} disabled={starting} className="py-3 bg-indigo-600 text-white rounded-2xl font-bold hover:bg-indigo-700 disabled:opacity-50">
                                {starting ? 'Starting…' : 'Start enrollment'}
                            </button>
                        </div>
                    </MotionDiv>
                </div>
                </BodyPortal>
            )}
        </Card>
    );
};

// ------------------------------------------------------------------ page
const EnrollmentSettingsModule = () => {
    const { me, status, refresh } = useEnrollmentMe();
    const [listKey, setListKey] = useState(0);

    let body;
    if (status === 'loading' || status === 'idle') {
        body = <div className="text-center p-10 text-slate-500 font-medium animate-pulse">Loading…</div>;
    } else if (status === 'error') {
        body = (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center">
                <p className="text-sm text-slate-600">Could not load this page.</p>
                <button onClick={refresh} className="mt-3 px-4 py-2 rounded-lg bg-slate-100 text-slate-700 text-sm font-bold hover:bg-slate-200">Retry</button>
            </div>
        );
    } else if (!canSeeSettings(me)) {
        body = <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-600">Only Admin or Super Admin can open Enrollment Settings.</div>;
    } else {
        body = (
            <>
                <SettingsCard onSaved={() => { refresh(); setListKey((k) => k + 1); }} />
                <StartCard enabled={Boolean(me.enabled)} onStarted={() => { refresh(); setListKey((k) => k + 1); }} />
                <Card title="All enrollment workflows" subtitle="Click a student for details and history. Admins can cancel a workflow that is not finished.">
                    <EnrollmentList key={listKey} filters={ALL_FILTERS} actions={CANCEL_ACTION} onChanged={refresh} />
                </Card>
            </>
        );
    }

    return (
        <div className="space-y-6 w-full pb-20">
            <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
                <h1 className="text-2xl font-bold text-slate-900 mb-0.5">Enrollment Settings</h1>
                <p className="text-xs text-slate-500 font-medium">Student enrollment workflow: mentor → Academic Admin Lead → Academics.</p>
            </div>
            {body}
        </div>
    );
};

export default EnrollmentSettingsModule;
