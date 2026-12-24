// One shared GET /enrollment/workflows/me/ per logged-in user, used by the menu, the notification bell and the
// enrollment screens. While it is loading, or if it fails, `me` is null: every enrollment item stays hidden and
// every existing page and notification behaves exactly as before.
import { useEffect, useSyncExternalStore } from 'react';
import { useAuth } from '../../context/AuthContext';
import { enrollmentApi } from '../../api/enrollment';

let state = { userId: null, status: 'idle', me: null };
let inflight = null;
const listeners = new Set();

const setState = (next) => {
    state = { ...state, ...next };
    listeners.forEach((fn) => fn());
};
const subscribe = (fn) => {
    listeners.add(fn);
    return () => listeners.delete(fn);
};
const getSnapshot = () => state;

export function loadEnrollmentMe(user, { force = false } = {}) {
    const userId = user?.id ?? null;
    if (!userId || user.role === 'STUDENT') {
        if (state.userId !== userId || state.status !== 'none') setState({ userId, status: 'none', me: null });
        return Promise.resolve(null);
    }
    if (state.userId !== userId) {
        inflight = null;
        setState({ userId, status: 'idle', me: null });
    }
    if (inflight) return inflight;
    if (!force && (state.status === 'ready' || state.status === 'error')) return Promise.resolve(state.me);
    setState({ status: 'loading' });
    const request = enrollmentApi.me()
        .then((res) => {
            if (state.userId === userId) setState({ status: 'ready', me: res.data });
            return res.data;
        })
        .catch(() => {
            if (state.userId === userId) setState({ status: 'error', me: null });
            return null;
        })
        .finally(() => {
            if (inflight === request) inflight = null;
        });
    inflight = request;
    return request;
}

export function useEnrollmentMe() {
    const { user } = useAuth();
    const snapshot = useSyncExternalStore(subscribe, getSnapshot);

    useEffect(() => {
        loadEnrollmentMe(user);
    }, [user]);

    const mine = snapshot.userId === (user?.id ?? null);
    return {
        me: mine ? snapshot.me : null,
        status: mine ? snapshot.status : 'loading',
        refresh: () => loadEnrollmentMe(user, { force: true }),
    };
}

// Who sees what (the backend enforces the same rules on every request)
export const canSeeMentorTab = (me) => Boolean(me?.enabled && (me.has_mentor_scope || me.is_admin));
export const canSeeLeadPage = (me) => Boolean(me?.enabled && (me.is_admin_lead || me.is_admin));
export const canSeeAcademicTab = (me) =>
    Boolean(me?.enabled && (me.is_academics_team || me.is_admin || me.is_admin_lead));
export const canSeeSettings = (me) => Boolean(me?.is_admin);

// Web-only link for an enrollment notification. The stored link stays /academic (the mobile app opens Academic
// Hierarchy for it); titles come from the server (enrollment/notify.py). Returns null for every other notification,
// and whenever `me` is not loaded, so those open exactly as before.
export function enrollmentNotificationTarget(notification, me) {
    if (!me?.enabled || !notification || notification.target_url !== '/academic') return null;
    const titles = me.notification_titles || {};
    if (titles.admin_lead && notification.title === titles.admin_lead && me.is_admin_lead) return '/enrollment';
    if (titles.handed_over && notification.title === titles.handed_over && canSeeAcademicTab(me)) {
        return '/academic?tab=enrollment';
    }
    return null;
}

// Sidebar items marked { enrollment: 'lead' | 'admin' } (hidden while `me` loads or if it fails)
export const enrollmentMenuVisible = (kind, me) => {
    if (kind === 'lead') return canSeeLeadPage(me);
    if (kind === 'admin') return canSeeSettings(me);
    return false;
};
