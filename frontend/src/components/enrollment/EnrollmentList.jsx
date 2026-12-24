import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw, Search } from 'lucide-react';
import { enrollmentApi, errorText } from '../../api/enrollment';
import ActionModal from './ActionModal';
import DetailsPanel from './DetailsPanel';
import StageBadge from './StageBadge';
import { ACTION_LABELS, fmtDate } from './stages';

/**
 * Workflow list shared by every enrollment screen: filter chips, search, pages, loading / empty / error states,
 * row details and step buttons.
 *   filters: [{ key, label, params, emptyText, readOnly }]
 *   actions: the steps this screen may offer (each row still shows only what the API lists in allowed_moves)
 *   onChanged: called after a step is saved (to refresh counts)
 */
const EnrollmentList = ({ filters, actions = [], onChanged }) => {
    const [filterKey, setFilterKey] = useState(filters[0].key);
    const [search, setSearch] = useState('');
    const [query, setQuery] = useState('');
    const [page, setPage] = useState(1);
    const [data, setData] = useState({ results: [], count: 0, next: null, previous: null });
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [detail, setDetail] = useState(null);
    const [pending, setPending] = useState(null); // { workflow, toStage }
    const [notice, setNotice] = useState('');
    const requestId = useRef(0);
    const filter = filters.find((f) => f.key === filterKey) || filters[0];

    useEffect(() => {
        const t = setTimeout(() => {
            setQuery(search.trim());
            setPage(1);
        }, 350);
        return () => clearTimeout(t);
    }, [search]);

    const load = useCallback(async () => {
        const id = ++requestId.current;
        setLoading(true);
        setError('');
        try {
            const params = { ...filter.params, page };
            if (query) params.search = query;
            const res = await enrollmentApi.list(params);
            if (id !== requestId.current) return;
            setData(res.data?.results ? res.data : { results: res.data || [], count: (res.data || []).length });
        } catch (err) {
            if (id !== requestId.current) return;
            setError(errorText(err, 'Could not load the students.'));
        } finally {
            if (id === requestId.current) setLoading(false);
        }
    }, [filter, page, query]);

    useEffect(() => { load(); }, [load]);

    const replaceRow = (row) => setData((d) => ({ ...d, results: d.results.map((r) => (r.id === row.id ? row : r)) }));

    const handleDone = (row) => {
        setPending(null);
        setNotice(`${row.student?.name}: ${row.stage_display}`);
        replaceRow(row);
        onChanged?.();
        load();
    };

    const chooseFilter = (key) => {
        setFilterKey(key);
        setPage(1);
    };

    const rowActions = (row) => (filter.readOnly ? [] : actions.filter((a) => (row.allowed_moves || []).includes(a)));

    return (
        <div className="space-y-4">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                <div className="flex flex-wrap gap-2">
                    {filters.map((f) => (
                        <button
                            key={f.key}
                            onClick={() => chooseFilter(f.key)}
                            className={`px-4 py-2 rounded-lg text-xs font-bold transition-all whitespace-nowrap ${f.key === filter.key ? 'bg-indigo-600 text-white shadow-sm' : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'}`}
                        >
                            {f.label}
                        </button>
                    ))}
                </div>
                <div className="flex gap-2">
                    <div className="relative flex-1 lg:w-72">
                        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                        <input
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            placeholder="Search name, phone or ID"
                            className="w-full pl-9 pr-3 py-2 border border-slate-200 rounded-lg text-sm bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                        />
                    </div>
                    <button onClick={load} disabled={loading} className="p-2 border border-slate-200 rounded-lg bg-white text-slate-500 hover:text-slate-700 disabled:opacity-50" title="Refresh" aria-label="Refresh">
                        <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
                    </button>
                </div>
            </div>

            {filter.readOnly && filter.readOnlyNote && (
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-slate-600 text-xs">{filter.readOnlyNote}</div>
            )}
            {notice && (
                <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-100 text-emerald-700 text-sm flex justify-between gap-3">
                    <span>Saved. {notice}</span>
                    <button onClick={() => setNotice('')} className="font-bold" aria-label="Dismiss">×</button>
                </div>
            )}

            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
                {loading && data.results.length === 0 && (
                    <div className="p-4 space-y-3">{[0, 1, 2, 3].map((i) => <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />)}</div>
                )}
                {!loading && error && (
                    <div className="p-8 text-center">
                        <p className="text-rose-600 text-sm font-medium">{error}</p>
                        <button onClick={load} className="mt-3 px-4 py-2 rounded-lg bg-slate-100 text-slate-700 text-sm font-bold hover:bg-slate-200">Retry</button>
                    </div>
                )}
                {!loading && !error && data.results.length === 0 && (
                    <div className="p-10 text-center text-slate-400 text-sm font-medium">
                        {query ? 'No students match your search.' : (filter.emptyText || 'No students here.')}
                    </div>
                )}
                {!error && data.results.length > 0 && (
                    <div className={`overflow-x-auto ${loading ? 'opacity-60' : ''}`}>
                        <table className="w-full text-sm">
                            <thead>
                                <tr className="text-left text-[11px] uppercase tracking-wider text-slate-400 border-b border-slate-100">
                                    <th className="px-4 py-3 font-bold">Student</th>
                                    <th className="px-4 py-3 font-bold">Phone</th>
                                    <th className="px-4 py-3 font-bold">Batch / Course</th>
                                    <th className="px-4 py-3 font-bold">Mentor</th>
                                    <th className="px-4 py-3 font-bold">Stage</th>
                                    <th className="px-4 py-3 font-bold">Enrolled</th>
                                    <th className="px-4 py-3 font-bold text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data.results.map((row) => (
                                    <tr key={row.id} className="border-b border-slate-50 hover:bg-slate-50/70 cursor-pointer" onClick={() => setDetail(row)}>
                                        <td className="px-4 py-3">
                                            <div className="font-bold text-slate-900">{row.student?.name}</div>
                                            <div className="text-xs text-slate-400">{row.student?.crm_student_id}</div>
                                        </td>
                                        <td className="px-4 py-3 text-slate-600 whitespace-nowrap">{row.student?.mobile || '—'}</td>
                                        <td className="px-4 py-3 text-slate-600">
                                            <div>{row.student?.batch_name || 'No batch'}</div>
                                            <div className="text-xs text-slate-400">{row.student?.course_name || ''}</div>
                                        </td>
                                        <td className="px-4 py-3 text-slate-600">{row.current_primary_mentor?.name || '—'}</td>
                                        <td className="px-4 py-3"><StageBadge stage={row.stage} label={row.stage_display} /></td>
                                        <td className="px-4 py-3 text-slate-500 whitespace-nowrap">{fmtDate(row.enrolled_at)}</td>
                                        <td className="px-4 py-3">
                                            <div className="flex justify-end gap-2">
                                                {rowActions(row).map((toStage) => (
                                                    <button
                                                        key={toStage}
                                                        onClick={(e) => { e.stopPropagation(); setPending({ workflow: row, toStage }); }}
                                                        className={`px-3 py-1.5 rounded-lg text-xs font-bold whitespace-nowrap border transition-colors ${toStage === 'CANCELLED' ? 'bg-rose-50 text-rose-700 border-rose-100 hover:bg-rose-100' : 'bg-indigo-50 text-indigo-700 border-indigo-100 hover:bg-indigo-100'}`}
                                                    >
                                                        {ACTION_LABELS[toStage]}
                                                    </button>
                                                ))}
                                                {rowActions(row).length === 0 && <span className="text-xs text-slate-300">View</span>}
                                            </div>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
                {!error && (data.next || data.previous) && (
                    <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100 text-xs text-slate-500">
                        <span>{data.count} students</span>
                        <div className="flex gap-2">
                            <button disabled={!data.previous || loading} onClick={() => setPage((p) => Math.max(1, p - 1))} className="px-3 py-1.5 rounded-lg border border-slate-200 font-bold disabled:opacity-40">Previous</button>
                            <span className="px-2 py-1.5">Page {page}</span>
                            <button disabled={!data.next || loading} onClick={() => setPage((p) => p + 1)} className="px-3 py-1.5 rounded-lg border border-slate-200 font-bold disabled:opacity-40">Next</button>
                        </div>
                    </div>
                )}
            </div>

            {detail && <DetailsPanel workflow={detail} onClose={() => setDetail(null)} />}
            {pending && (
                <ActionModal
                    workflow={pending.workflow}
                    toStage={pending.toStage}
                    onClose={() => setPending(null)}
                    onDone={handleDone}
                    onConflict={replaceRow}
                />
            )}
        </div>
    );
};

export default EnrollmentList;
