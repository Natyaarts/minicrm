// Stage colours and button labels (stage names come from the API's stage_display).
export const STAGES = {
    AWAITING_MENTOR: { cls: 'bg-slate-100 text-slate-600 border-slate-200' },
    PENDING_MENTOR: { cls: 'bg-amber-50 text-amber-700 border-amber-100' },
    MENTOR_CONTACTED: { cls: 'bg-blue-50 text-blue-700 border-blue-100' },
    MENTOR_COMPLETED: { cls: 'bg-indigo-50 text-indigo-700 border-indigo-100' },
    ADMIN_CONTACTED: { cls: 'bg-violet-50 text-violet-700 border-violet-100' },
    ORIENTATION_COMPLETED: { cls: 'bg-teal-50 text-teal-700 border-teal-100' },
    HANDED_OVER: { cls: 'bg-emerald-50 text-emerald-700 border-emerald-100' },
    ONBOARDING_COMPLETED: { cls: 'bg-green-100 text-green-800 border-green-200' },
    CANCELLED: { cls: 'bg-rose-50 text-rose-700 border-rose-100' },
};

// Same names as EnrollmentWorkflow.STAGE_CHOICES (used for history rows, which carry only the stage code)
export const STAGE_NAMES = {
    AWAITING_MENTOR: 'Awaiting mentor (no batch / mentor yet)',
    PENDING_MENTOR: 'Pending mentor contact',
    MENTOR_CONTACTED: 'Mentor contacted',
    MENTOR_COMPLETED: 'Mentor completed',
    ADMIN_CONTACTED: 'Academic Admin contacted',
    ORIENTATION_COMPLETED: 'Orientation completed',
    HANDED_OVER: 'Handed over to Academics',
    ONBOARDING_COMPLETED: 'Onboarding completed',
    CANCELLED: 'Cancelled',
};

export const MENTOR_ACTIONS = ['MENTOR_CONTACTED', 'MENTOR_COMPLETED'];
export const LEAD_ACTIONS = ['ADMIN_CONTACTED', 'ORIENTATION_COMPLETED'];
export const ACADEMICS_ACTIONS = ['ONBOARDING_COMPLETED'];
export const CANCEL_ACTION = ['CANCELLED'];

export const ACTION_LABELS = {
    MENTOR_CONTACTED: 'Contacted',
    MENTOR_COMPLETED: 'Completed',
    ADMIN_CONTACTED: 'Contacted',
    ORIENTATION_COMPLETED: 'Orientation completed',
    ONBOARDING_COMPLETED: 'Onboarding Completed',
    CANCELLED: 'Cancel workflow',
};

export const ACTION_HELP = {
    MENTOR_CONTACTED: 'Mark that you have contacted this student.',
    MENTOR_COMPLETED: 'Mark your onboarding steps as complete. The Academic Admin Lead is told next.',
    ADMIN_CONTACTED: 'Mark that you have contacted this student.',
    ORIENTATION_COMPLETED: 'Mark orientation as complete. The student is then handed over to the Academics team.',
    ONBOARDING_COMPLETED: 'Mark onboarding as complete for this student. This is the last step and cannot be undone here.',
    CANCELLED: 'Stop this workflow. It is kept in the history and cannot be restarted from here.',
};

export const NOTE_MAX = 2000;

export const fmtDateTime = (value) => {
    if (!value) return '—';
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' });
};

export const fmtDate = (value) => {
    if (!value) return '—';
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};
