import React, { useEffect, useState } from 'react';
import { UserPlus } from 'lucide-react';
import { createLeadFromCall, getUnmatchedSmartfloCalls, telephonyErrorMessage } from '../api/telephony';

/**
 * "Create lead from this call" for an unmatched Smartflo call row. Renders nothing unless the row's
 * LeadInteraction (interactionId) is one of the user's unmatched Smartflo calls. The new lead is assigned
 * to the salesperson who owns the Smartflo number; an existing lead with this number is linked instead.
 */
export default function CreateLeadFromCallButton({ interactionId, onCreated }) {
    const [call, setCall] = useState(null);
    const [open, setOpen] = useState(false);
    const [firstName, setFirstName] = useState('');
    const [lastName, setLastName] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [done, setDone] = useState(null);

    useEffect(() => {
        let alive = true;
        getUnmatchedSmartfloCalls().then((map) => alive && setCall(map.get(interactionId) || null));
        return () => { alive = false; };
    }, [interactionId]);

    if (done) {
        return <span className="text-[10px] font-semibold text-emerald-600">{done}</span>;
    }
    if (!call) return null;

    const submit = async (e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        try {
            const res = await createLeadFromCall(call.id, firstName, lastName);
            setDone(res.data?.created ? `Lead created (${res.data.crm_id})` : 'Linked to existing lead');
            setOpen(false);
            if (onCreated) onCreated(res.data);
        } catch (err) {
            setError(telephonyErrorMessage(err, 'Could not create the lead.'));
        } finally {
            setBusy(false);
        }
    };

    return (
        <span className="relative inline-block">
            <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                className="inline-flex items-center gap-1 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 bg-indigo-50 border border-indigo-200 rounded hover:bg-indigo-100"
            >
                <UserPlus size={11} /> Create lead
            </button>
            {open && (
                <form
                    onSubmit={submit}
                    className="absolute z-50 left-0 mt-1 w-64 p-3 bg-white border border-slate-200 rounded-lg shadow-lg flex flex-col gap-2"
                >
                    <p className="text-[11px] text-slate-500">New lead for {call.customer_number}, assigned to the salesperson who took the call.</p>
                    <input
                        className="border border-slate-200 rounded px-2 py-1 text-xs"
                        placeholder="First name"
                        value={firstName}
                        onChange={(e) => setFirstName(e.target.value)}
                        autoFocus
                    />
                    <input
                        className="border border-slate-200 rounded px-2 py-1 text-xs"
                        placeholder="Last name (optional)"
                        value={lastName}
                        onChange={(e) => setLastName(e.target.value)}
                    />
                    {error && <p className="text-[11px] text-rose-600">{error}</p>}
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setOpen(false)} className="px-2 py-1 text-xs text-slate-500">Cancel</button>
                        <button type="submit" disabled={busy} className="px-2 py-1 text-xs font-semibold text-white bg-indigo-600 rounded disabled:opacity-60">
                            {busy ? 'Creating…' : 'Create lead'}
                        </button>
                    </div>
                </form>
            )}
        </span>
    );
}
