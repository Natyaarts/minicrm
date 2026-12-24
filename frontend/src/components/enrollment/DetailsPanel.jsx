import { useCallback, useEffect, useState } from 'react';
import { motion } from 'framer-motion';

const MotionDiv = motion.div;
import { Phone, X } from 'lucide-react';
import { enrollmentApi, errorText } from '../../api/enrollment';
import { toWaDigits, waLink } from '../mentor/mwaOutcomes';
import BodyPortal from './BodyPortal';
import StageBadge from './StageBadge';
import { STAGE_NAMES, fmtDateTime } from './stages';

const Fact = ({ label, children }) => (
    <div>
        <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">{label}</div>
        <div className="text-sm font-semibold text-slate-800 mt-0.5 break-words">{children || '—'}</div>
    </div>
);

const stageName = (value) => STAGE_NAMES[value] || value || '';

// Student facts, current stage and the full history (who, when, note). Read-only.
const DetailsPanel = ({ workflow, onClose }) => {
    const [history, setHistory] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const s = workflow.student || {};
    const wa = toWaDigits(s.mobile);

    const load = useCallback(async () => {
        setLoading(true);
        setError('');
        try {
            const res = await enrollmentApi.history(workflow.id);
            setHistory(res.data || []);
        } catch (err) {
            setError(errorText(err, 'Could not load the history.'));
        } finally {
            setLoading(false);
        }
    }, [workflow.id]);

    useEffect(() => { load(); }, [load]);

    return (
        <BodyPortal>
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex justify-end z-[70]" onClick={onClose}>
            <MotionDiv
                initial={{ x: 40, opacity: 0 }}
                animate={{ x: 0, opacity: 1 }}
                className="bg-white w-full max-w-lg h-full shadow-2xl overflow-y-auto p-5 sm:p-7"
                onClick={(e) => e.stopPropagation()}
            >
                <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                        <h2 className="text-xl font-bold text-slate-900 truncate">{s.name}</h2>
                        <div className="text-xs text-slate-500 mt-0.5">{s.crm_student_id}</div>
                    </div>
                    <button onClick={onClose} className="p-2 text-slate-400 hover:text-slate-600 rounded-lg" aria-label="Close">
                        <X size={20} />
                    </button>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-2">
                    <StageBadge stage={workflow.stage} label={workflow.stage_display} />
                    {s.mobile && (
                        <a href={`tel:${s.mobile}`} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-50 border border-slate-200 text-xs font-bold text-slate-700 hover:bg-slate-100">
                            <Phone size={13} /> {s.mobile}
                        </a>
                    )}
                    {wa && (
                        <a href={waLink(wa)} target="_blank" rel="noopener noreferrer" className="inline-flex items-center px-3 py-1.5 rounded-lg bg-emerald-50 border border-emerald-100 text-xs font-bold text-emerald-700 hover:bg-emerald-100">
                            WhatsApp
                        </a>
                    )}
                </div>

                <div className="mt-5 grid grid-cols-2 gap-4 p-4 rounded-2xl bg-slate-50 border border-slate-100">
                    <Fact label="Program">{s.program_name}</Fact>
                    <Fact label="Course">{s.course_name}</Fact>
                    <Fact label="Batch">{s.batch_name}</Fact>
                    <Fact label="Mentor now">{workflow.current_primary_mentor?.name}</Fact>
                    <Fact label="Mentor at enrollment">{workflow.mentor?.name}</Fact>
                    <Fact label="Enrolled">{fmtDateTime(workflow.enrolled_at)}</Fact>
                    {workflow.handed_over_at && <Fact label="Handed over">{fmtDateTime(workflow.handed_over_at)}</Fact>}
                    {workflow.onboarding_completed_at && (
                        <Fact label="Onboarding completed">
                            {fmtDateTime(workflow.onboarding_completed_at)}
                            {workflow.onboarding_completed_by?.name ? ` · ${workflow.onboarding_completed_by.name}` : ''}
                        </Fact>
                    )}
                </div>
                {!workflow.is_student_converted && (
                    <div className="mt-3 p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-xs">
                        This student is no longer Converted or active. Only an Admin can cancel the workflow.
                    </div>
                )}

                <h3 className="mt-6 text-sm font-bold text-slate-800">History</h3>
                {loading && <div className="mt-3 space-y-2">{[0, 1, 2].map((i) => <div key={i} className="h-14 rounded-xl bg-slate-100 animate-pulse" />)}</div>}
                {!loading && error && (
                    <div className="mt-3 p-3 rounded-xl bg-rose-50 border border-rose-100 text-rose-700 text-sm flex items-center justify-between gap-3">
                        <span>{error}</span>
                        <button onClick={load} className="font-bold underline">Retry</button>
                    </div>
                )}
                {!loading && !error && history.length === 0 && <p className="mt-3 text-sm text-slate-400">No history yet.</p>}
                {!loading && !error && history.length > 0 && (
                    <ol className="mt-3 space-y-3 border-l-2 border-slate-100 pl-4">
                        {history.map((h) => (
                            <li key={h.id} className="relative">
                                <span className="absolute -left-[21px] top-1.5 w-2.5 h-2.5 rounded-full bg-indigo-400" />
                                <div className="text-sm font-semibold text-slate-800">
                                    {h.action === 'STAGE_CHANGED' && h.from_stage
                                        ? `${stageName(h.from_stage)} → ${stageName(h.to_stage)}`
                                        : h.action_display}
                                    {h.action !== 'STAGE_CHANGED' && h.to_stage ? ` (${stageName(h.to_stage)})` : ''}
                                </div>
                                <div className="text-xs text-slate-500">{h.actor?.name || 'System'} · {fmtDateTime(h.created_at)}</div>
                                {h.note && <div className="mt-1 text-sm text-slate-700 bg-slate-50 rounded-lg p-2 whitespace-pre-wrap break-words">{h.note}</div>}
                            </li>
                        ))}
                    </ol>
                )}
            </MotionDiv>
        </div>
        </BodyPortal>
    );
};

export default DetailsPanel;
