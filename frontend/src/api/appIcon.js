import api from './axios';

/* ---- SUPER_ADMIN: festival app icon schedules (mobile app launcher icon) ---- */
export const listAppIconSchedules = () => api.get('app-icon-schedules/');
export const listAppIconChoices = () => api.get('app-icon-schedules/choices/');
export const createAppIconSchedule = (data) => api.post('app-icon-schedules/', data);
export const updateAppIconSchedule = (id, data) => api.patch(`app-icon-schedules/${id}/`, data);
export const deleteAppIconSchedule = (id) => api.delete(`app-icon-schedules/${id}/`);

/** Public: the icon the mobile app gets today, {"icon": "<Name>"}. */
export const getAppConfig = () => api.get('app-config/');
