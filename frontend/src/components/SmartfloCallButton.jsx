import React, { useEffect, useState } from 'react';
import { PhoneCall } from 'lucide-react';
import { clickToCall, getTelephonyConfig, telephonyErrorMessage } from '../api/telephony';

/**
 * "Call via Smartflo" button. Renders nothing unless Smartflo is enabled for the signed-in user,
 * so pages look exactly as before for everyone else. The existing tel: link stays next to it.
 */
/**
 * variant="icon": a bare phone icon for tight spots such as table cells.
 * assignedTo: the lead owner's user id. Pass it (even null) to grey the button out for helpers (SUPER_ADMIN) when
 * no caller ID is available: the owner has no enabled Smartflo number and the helper has none of their own.
 */
export const NO_CALLER_ID_TOOLTIP = 'Assign this lead to a BDE to call via Smartflo';

export default function SmartfloCallButton({ leadId, compact = false, variant, assignedTo, className = '' }) {
    const [cfg, setCfg] = useState(null);
    const enabled = !!cfg?.enabled;
    const [busy, setBusy] = useState(false);
    const [toast, setToast] = useState(null);

    useEffect(() => {
        let alive = true;
        getTelephonyConfig().then((c) => alive && setCfg(c));
        return () => { alive = false; };
    }, []);

    useEffect(() => {
        if (!toast) return undefined;
        const t = setTimeout(() => setToast(null), toast.type === 'error' ? 6000 : 4000);
        return () => clearTimeout(t);
    }, [toast]);

    if (!enabled || !leadId) return null;

    // Salespeople always call with their own number, so only helpers can lack a caller ID
    const noCallerId = assignedTo !== undefined && !!cfg.helper && !cfg.did_number
        && !(assignedTo != null && (cfg.owner_caller_id_user_ids || []).map(String).includes(String(assignedTo)));
    const isIcon = variant === 'icon';

    const onClick = async (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (busy || noCallerId) return;
        setBusy(true);
        try {
            await clickToCall(leadId);
            setToast({ type: 'success', text: 'Your phone will ring first. Answer it to be connected to the lead.' });
        } catch (err) {
            setToast({ type: 'error', text: telephonyErrorMessage(err) });
        } finally {
            setBusy(false);
        }
    };

    return (
        <>
            <button
                type="button"
                onClick={onClick}
                disabled={busy}
                aria-disabled={noCallerId || busy}
                aria-label={noCallerId ? NO_CALLER_ID_TOOLTIP : 'Call via Smartflo'}
                title={noCallerId ? NO_CALLER_ID_TOOLTIP : 'Call via Smartflo (your phone rings first)'}
                className={isIcon
                    ? `inline-flex items-center justify-center p-1 rounded-md transition-colors ${noCallerId
                        ? 'text-slate-300 cursor-not-allowed'
                        : 'text-indigo-600 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-60'} ${className}`
                    : compact
                    ? `p-1.5 bg-indigo-600 border border-indigo-600 rounded-md text-white hover:bg-indigo-700 transition-colors shadow-sm disabled:opacity-60 ${className}`
                    : `inline-flex items-center gap-1 px-2 py-1 text-[11px] font-semibold bg-indigo-600 text-white rounded-md hover:bg-indigo-700 disabled:opacity-60 ${className}`}
            >
                <PhoneCall size={isIcon ? 13 : compact ? 14 : 12} />
                {!compact && !isIcon && <span>{busy ? 'Calling…' : 'Call via Smartflo'}</span>}
            </button>
            {toast && (
                <div
                    role="status"
                    className={`fixed bottom-6 right-6 z-[9999] max-w-sm px-4 py-3 rounded-xl shadow-lg text-sm font-medium text-white ${toast.type === 'error' ? 'bg-rose-600' : 'bg-emerald-600'}`}
                >
                    {toast.text}
                </div>
            )}
        </>
    );
}
