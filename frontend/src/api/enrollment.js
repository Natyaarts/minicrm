// Enrollment workflow API (backend: backend/enrollment/views.py).
// Every call sets skipForbidden: a refused enrollment request shows a message on its own screen and never triggers
// the Layout's "go home" reaction, so it can't move anyone off the page they are on.
import api from './axios';

const opts = { skipForbidden: true };
const W = 'enrollment/workflows/';

export const enrollmentApi = {
    me: () => api.get(`${W}me/`, opts),
    list: (params) => api.get(W, { ...opts, params }),
    history: (id) => api.get(`${W}${id}/history/`, opts),
    advance: (id, body) => api.post(`${W}${id}/advance/`, body, opts),
    candidates: (params) => api.get(`${W}candidates/`, { ...opts, params }),
    start: (studentId) => api.post(`${W}start/`, { student_id: studentId }, opts),
    getSettings: () => api.get('enrollment/settings/', opts),
    saveSettings: (body) => api.patch('enrollment/settings/', body, opts),
    // Existing Admin-only staff list (users/views.py UserViewSet), used to pick Academic Admin Leads
    searchStaff: (search) => api.get('auth/management/users/', { ...opts, params: { search, page: 1 } }),
};

export const errorText = (err, fallback = 'Something went wrong. Please try again.') => {
    const detail = err?.response?.data?.detail;
    if (typeof detail === 'string' && detail) return detail;
    if (!err?.response) return 'Network error. Check your connection and try again.';
    return fallback;
};
