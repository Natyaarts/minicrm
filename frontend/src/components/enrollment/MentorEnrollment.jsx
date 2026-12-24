import { useState } from 'react';
import { motion } from 'framer-motion';

const MotionDiv = motion.div;
import { useAuth } from '../../context/AuthContext';
import BodyPortal from './BodyPortal';
import EnrollmentList from './EnrollmentList';
import { MENTOR_ACTIONS } from './stages';
import { canSeeMentorTab, useEnrollmentMe } from './useEnrollmentMe';

const MENTOR_FILTERS = [
    { key: 'mine', label: 'Waiting for me', params: { view: 'active', needs_action: 'true' }, emptyText: 'No students are waiting for you.' },
    { key: 'active', label: 'All in progress', params: { view: 'active' }, emptyText: 'No newly enrolled students in progress.' },
    { key: 'done', label: 'Handed over', params: { view: 'handed_over' }, readOnly: true, emptyText: 'No students handed over yet.' },
];

// Tab button for the Mentor page. Renders nothing unless the workflow is on and this user mentors a batch
// (or is an Admin); hidden while `me` loads or if it fails.
export const MentorEnrollmentTabButton = ({ className, onClick }) => {
    const { me } = useEnrollmentMe();
    if (!canSeeMentorTab(me)) return null;
    return (
        <button onClick={onClick} className={className}>
            Newly Enrolled
            {me.pending_count > 0 && (
                <span className="ml-1.5 inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold">
                    {me.pending_count}
                </span>
            )}
        </button>
    );
};

export const MentorEnrollmentTab = () => {
    const { me, refresh } = useEnrollmentMe();
    if (!canSeeMentorTab(me)) return null;
    return (
        <div className="space-y-4">
            <div>
                <h2 className="text-lg font-bold text-slate-900">Newly Enrolled Students</h2>
                <p className="text-xs text-slate-500">Contact each new student, then mark your onboarding as complete.</p>
            </div>
            <EnrollmentList filters={MENTOR_FILTERS} actions={MENTOR_ACTIONS} onChanged={refresh} />
        </div>
    );
};

// Once per browser session per user: "N newly enrolled students are waiting". Decided the first time the user is
// eligible in this tab (sessionStorage); after Later / View it is not shown again in this session.
const popupDecisions = new Map();
const popupAllowed = (userId) => {
    if (popupDecisions.has(userId)) return popupDecisions.get(userId);
    const key = `enrollment_popup_shown_${userId}`;
    let show = true;
    try {
        show = sessionStorage.getItem(key) !== '1';
        sessionStorage.setItem(key, '1');
    } catch {
        show = true;
    }
    popupDecisions.set(userId, show);
    return show;
};

export const MentorEnrollmentPopup = ({ onView }) => {
    const { user } = useAuth();
    const { me } = useEnrollmentMe();
    const [closed, setClosed] = useState(false);
    const count = me?.pending_count || 0;
    const eligible = Boolean(user?.id && me?.enabled && me.has_mentor_scope && count > 0);
    const open = eligible && !closed && popupAllowed(user.id);

    const close = () => {
        popupDecisions.set(user.id, false);
        setClosed(true);
    };

    if (!open) return null;
    return (
        <BodyPortal>
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4 z-[60]">
            <MotionDiv initial={{ scale: 0.95, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="bg-white rounded-3xl p-6 sm:p-8 w-full max-w-sm shadow-2xl text-center max-h-[90vh] overflow-y-auto">
                <div className="w-14 h-14 mx-auto rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center text-2xl font-bold">{count}</div>
                <h2 className="mt-4 text-xl font-bold text-slate-800">
                    {count === 1 ? '1 newly enrolled student is waiting' : `${count} newly enrolled students are waiting`}
                </h2>
                <p className="mt-2 text-sm text-slate-500">Please contact them and record the steps you complete.</p>
                <div className="mt-6 grid grid-cols-2 gap-3">
                    <button onClick={close} className="py-3 bg-slate-100 text-slate-600 rounded-2xl font-bold hover:bg-slate-200">Later</button>
                    <button onClick={() => { close(); onView(); }} className="py-3 bg-indigo-600 text-white rounded-2xl font-bold hover:bg-indigo-700">View</button>
                </div>
            </MotionDiv>
        </div>
        </BodyPortal>
    );
};
