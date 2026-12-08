import React from 'react';

const DEFAULT_TRANSFER_HELP_TEXT =
    'Each lead becomes owned by the executive it is assigned to in this task. Leave unticked to keep the current owners: assignees can then work on the leads (status, notes, calls) until their task is done.';

// "Also transfer lead ownership to the task assignee" checkbox. Render it only for users allowed to
// transfer (see canTransferLeadOwnership in utils/leadOwnership).
export default function TransferOwnershipOption({ checked, onChange, disabled, children }) {
    return (
        <label className="flex items-start gap-2.5 p-3 bg-amber-50/60 border border-amber-200 rounded-xl cursor-pointer">
            <input
                type="checkbox"
                checked={checked}
                onChange={(e) => onChange(e.target.checked)}
                disabled={disabled}
                className="mt-0.5 accent-indigo-600"
            />
            <span className="text-xs text-slate-700">
                <strong className="block text-slate-800">Also transfer lead ownership to the task assignee</strong>
                {children ?? DEFAULT_TRANSFER_HELP_TEXT}
            </span>
        </label>
    );
}
