// /enrollment: the Academic Admin Lead's page (Admins can open it too). Access comes from the Enrollment Settings
// list (me.is_admin_lead), never from a role name. It calls only enrollment APIs (all with skipForbidden), so no
// refused request elsewhere can send the user to the home page; without access it shows a message instead.
import EnrollmentList from '../components/enrollment/EnrollmentList';
import { LEAD_ACTIONS } from '../components/enrollment/stages';
import { canSeeLeadPage, useEnrollmentMe } from '../components/enrollment/useEnrollmentMe';

const LEAD_FILTERS = [
    { key: 'contact', label: 'To contact', params: { view: 'active', stage: 'MENTOR_COMPLETED' }, emptyText: 'No students are waiting for your first contact.' },
    { key: 'orientation', label: 'Orientation pending', params: { view: 'active', stage: 'ADMIN_CONTACTED' }, emptyText: 'No students are waiting for orientation.' },
    {
        key: 'mentor', label: 'Still with mentor (view only)', readOnly: true,
        params: { view: 'active', stage: 'AWAITING_MENTOR,PENDING_MENTOR,MENTOR_CONTACTED' },
        emptyText: 'No students are at the mentor stage.',
        readOnlyNote: 'View only: these students are still with their mentor. They move to "To contact" when the mentor completes.',
    },
    // Both students still with Academics and those whose onboarding is completed (view only)
    { key: 'done', label: 'Handed over', params: { view: 'handed_over' }, readOnly: true, emptyText: 'No students handed over yet.' },
];

const Message = ({ title, children }) => (
    <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-10 text-center">
        <h2 className="text-lg font-bold text-slate-800">{title}</h2>
        <div className="mt-2 text-sm text-slate-500">{children}</div>
    </div>
);

const EnrollmentModule = () => {
    const { me, status, refresh } = useEnrollmentMe();

    let body;
    if (status === 'loading' || status === 'idle') {
        body = <div className="text-center p-10 text-slate-500 font-medium animate-pulse">Loading…</div>;
    } else if (status === 'error') {
        body = (
            <Message title="Could not load this page">
                <button onClick={refresh} className="mt-2 px-4 py-2 rounded-lg bg-slate-100 text-slate-700 font-bold hover:bg-slate-200">Retry</button>
            </Message>
        );
    } else if (!me?.enabled && me?.is_admin) {
        body = <Message title="The enrollment workflow is off">Turn it on in Enrollment Settings.</Message>;
    } else if (!canSeeLeadPage(me)) {
        body = <Message title="Not available">This page is for the Academic Admin Lead chosen in Enrollment Settings.</Message>;
    } else {
        body = <EnrollmentList filters={LEAD_FILTERS} actions={LEAD_ACTIONS} onChanged={refresh} />;
    }

    return (
        <div className="space-y-6 w-full pb-20">
            <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
                <h1 className="text-2xl font-bold text-slate-900 mb-0.5">
                    <span className="text-teal-600">Newly Enrolled</span>{' '}
                    <span className="text-blue-600">Students</span>
                </h1>
                <p className="text-xs text-slate-500 font-medium">Contact each student after their mentor, then complete orientation to hand them over to Academics.</p>
            </div>
            {body}
        </div>
    );
};

export default EnrollmentModule;
