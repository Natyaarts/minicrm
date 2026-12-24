import { useState } from 'react';
import { motion } from 'framer-motion';

const MotionDiv = motion.div;
import { X } from 'lucide-react';
import { enrollmentApi, errorText } from '../../api/enrollment';
import BodyPortal from './BodyPortal';
import StageBadge from './StageBadge';
import { ACTION_HELP, ACTION_LABELS, NOTE_MAX } from './stages';

// Confirm one step, with an optional note. The version number is always sent, so a second click or another
// person's change gets a 409 instead of a double move; the typed note is kept so it can be sent again.
const ActionModal = ({ workflow, toStage, onClose, onDone, onConflict }) => {
    const [note, setNote] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState('');
    const [current, setCurrent] = useState(workflow);
    const stillAllowed = (current.allowed_moves || []).includes(toStage);
    const isCancel = toStage === 'CANCELLED';

    const submit = async () => {
        if (submitting || !stillAllowed) return;
        setSubmitting(true);
        setError('');
        try {
            const res = await enrollmentApi.advance(current.id, { to_stage: toStage, note, version: current.version });
            onDone(res.data);
        } catch (err) {
            if (err?.response?.status === 409) {
                const fresh = err.response.data?.current;
                setError('Someone else updated this student. The details below have been refreshed. Check them before trying again.');
                if (fresh) {
                    setCurrent(fresh);
                    onConflict?.(fresh);
                }
            } else {
                setError(errorText(err, 'Could not save this change.'));
            }
            setSubmitting(false);
        }
    };

    return (
        <BodyPortal>
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[80]" onClick={submitting ? undefined : onClose}>
            <MotionDiv
                initial={{ scale: 0.95, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                className="bg-white rounded-3xl p-5 sm:p-7 w-full max-w-md shadow-2xl relative max-h-[90vh] overflow-y-auto"
                onClick={(e) => e.stopPropagation()}
            >
                <button onClick={onClose} disabled={submitting} className="absolute top-4 right-4 p-2 text-slate-400 hover:text-slate-600 rounded-lg disabled:opacity-40" aria-label="Close">
                    <X size={18} />
                </button>
                <h2 className="text-xl font-bold text-slate-800 pr-8">{ACTION_LABELS[toStage]}</h2>
                <p className="text-sm text-slate-500 mt-1">{ACTION_HELP[toStage]}</p>

                <div className="mt-4 p-3 rounded-2xl bg-slate-50 border border-slate-100 flex items-center justify-between gap-3">
                    <div className="min-w-0">
                        <div className="font-bold text-slate-900 truncate">{current.student?.name}</div>
                        <div className="text-xs text-slate-500">{current.student?.batch_name || 'No batch'}</div>
                    </div>
                    <StageBadge stage={current.stage} label={current.stage_display} />
                </div>

                <label className="block text-xs font-bold text-slate-600 mt-4 mb-1.5" htmlFor="enrollment-note">
                    Note <span className="font-medium text-slate-400">(optional)</span>
                </label>
                <textarea
                    id="enrollment-note"
                    value={note}
                    onChange={(e) => setNote(e.target.value.slice(0, NOTE_MAX))}
                    maxLength={NOTE_MAX}
                    rows={3}
                    disabled={submitting}
                    className="w-full px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                    placeholder="Anything the next person should know"
                />
                <div className="text-[11px] text-slate-400 text-right">{note.length}/{NOTE_MAX}</div>

                {error && <div className="mt-3 p-3 rounded-xl bg-rose-50 border border-rose-100 text-rose-700 text-sm" role="alert">{error}</div>}
                {!stillAllowed && (
                    <div className="mt-3 p-3 rounded-xl bg-amber-50 border border-amber-100 text-amber-800 text-sm">
                        This step is no longer available for this student.
                    </div>
                )}

                <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <button onClick={onClose} disabled={submitting} className="py-3 px-4 leading-tight bg-slate-100 text-slate-600 rounded-2xl font-bold hover:bg-slate-200 transition-colors disabled:opacity-50">
                        {stillAllowed ? 'Back' : 'Close'}
                    </button>
                    <button
                        onClick={submit}
                        disabled={submitting || !stillAllowed}
                        className={`py-3 px-4 leading-tight rounded-2xl font-bold text-white transition-colors disabled:opacity-50 ${isCancel ? 'bg-rose-600 hover:bg-rose-700' : 'bg-indigo-600 hover:bg-indigo-700'}`}
                    >
                        {submitting ? 'Saving…' : ACTION_LABELS[toStage]}
                    </button>
                </div>
            </MotionDiv>
        </div>
        </BodyPortal>
    );
};

export default ActionModal;
