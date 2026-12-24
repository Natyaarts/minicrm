import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';
import EnrollmentList from './EnrollmentList';
import { ACADEMICS_ACTIONS } from './stages';
import { canSeeAcademicTab, useEnrollmentMe } from './useEnrollmentMe';

const ACADEMIC_FILTERS = [
    { key: 'active', label: 'Active', params: { view: 'handed_over', stage: 'HANDED_OVER' }, emptyText: 'No students are waiting for onboarding.' },
    { key: 'completed', label: 'Completed', params: { view: 'handed_over', stage: 'ONBOARDING_COMPLETED' }, readOnly: true, emptyText: 'No students have completed onboarding yet.' },
];

// Tab button for the Academic page. Hidden unless the workflow is on and the
// user is in the Academics team, an Admin Lead or an Admin; hidden while `me` loads or if it fails.
// /academic?tab=enrollment (the hand-over notification on web) selects this tab once it is visible.
export const AcademicEnrollmentTabButton = ({ className, onSelect }) => {
    const { me } = useEnrollmentMe();
    const location = useLocation();
    const visible = canSeeAcademicTab(me);
    const onSelectRef = useRef(onSelect);

    useEffect(() => {
        onSelectRef.current = onSelect;
    });

    useEffect(() => {
        if (visible && new URLSearchParams(location.search).get('tab') === 'enrollment') onSelectRef.current();
    }, [visible, location.search, location.key]);

    if (!visible) return null;
    return <button onClick={onSelect} className={className}>Newly Enrolled</button>;
};

export const AcademicEnrollmentTab = () => {
    const { me } = useEnrollmentMe();
    if (!canSeeAcademicTab(me)) return null;
    return (
        <div className="space-y-4 animate-fadeIn">
            <div className="px-1">
                <h3 className="text-lg font-semibold text-slate-900">Newly Enrolled Students</h3>
                <p className="text-xs text-slate-500">Students who finished orientation and are now with the Academics team.</p>
            </div>
            {/* The button shows only where the API lists the step in allowed_moves (Academics team and Admins) */}
            <EnrollmentList filters={ACADEMIC_FILTERS} actions={ACADEMICS_ACTIONS} />
        </div>
    );
};
