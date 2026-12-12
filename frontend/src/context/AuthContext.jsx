import { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import api from '../api/axios';
import { encryptFields } from '../api/secureLogin';
import { buildVerifiedUser, isCryptoAvailable, UserClaimsError } from '../auth/userClaims';
import { TRUSTED_PUBLIC_KEYS } from '../auth/userClaimsKeys';

const AuthContext = createContext();

const SESSION_INVALID_MESSAGE = 'Session invalid, please log in again';
const SECURE_CONTEXT_MESSAGE = 'This page must be opened over HTTPS (or on localhost) to sign in.';
// refreshUser() (used after a 403) re-fetches /auth/me/ at most once per this interval
const REFRESH_MIN_INTERVAL_MS = 10_000;

// The user is built ONLY from the verified signed claims (see src/auth/userClaims.js); the plain
// fields must match them, otherwise the session is rejected.
const verifiedUserFrom = (plainUser, claimsToken) => buildVerifiedUser(plainUser, claimsToken, { keys: TRUSTED_PUBLIC_KEYS });

const logSecureContextError = () => {
    console.error(
        '[Auth] window.crypto.subtle is unavailable, so the signed user claims cannot be verified. ' +
        'WebCrypto only exists in secure contexts: serve the app over HTTPS, or open it on ' +
        'http://localhost / http://127.0.0.1 during development (a LAN IP over plain HTTP does not qualify).'
    );
};

// Best effort: revoke a token whose user data was rejected. The header is passed explicitly because the
// token may already be gone from localStorage when the request interceptor runs.
const revokeToken = (token) => {
    if (!token) return;
    api.post('auth/logout/', null, { headers: { Authorization: `Token ${token}` }, skipForbidden: true }).catch(() => {});
};

export const AuthProvider = ({ children }) => {
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);
    const [authNotice, setAuthNotice] = useState('');
    const lastRefreshAt = useRef(0);

    // Missing/invalid claims or plain fields that don't match them: log out and tell the user.
    const rejectSession = useCallback((err) => {
        if (err?.code === 'crypto_unavailable') {
            // Not tampering: keep the token, show why, and don't bounce between pages.
            logSecureContextError();
            setUser(null);
            setAuthNotice(SECURE_CONTEXT_MESSAGE);
            return;
        }
        console.error(`[Auth] User data rejected (${err?.code || 'error'}). Logging out.`);
        const token = localStorage.getItem('token');
        localStorage.removeItem('token');
        revokeToken(token);
        setUser(null);
        setAuthNotice(SESSION_INVALID_MESSAGE);
    }, []);

    const loadUserFromServer = useCallback(async (config) => {
        const response = await api.get('auth/me/', config);
        return verifiedUserFrom(response.data, response.data?.user_claims);
    }, []);

    useEffect(() => {
        const checkAuth = async () => {
            const token = localStorage.getItem('token');
            if (token) {
                if (!isCryptoAvailable()) {
                    rejectSession(new UserClaimsError('crypto_unavailable'));
                } else {
                    // Always re-fetch /me on load; nothing about the user is cached in the browser.
                    try {
                        setUser(await loadUserFromServer());
                    } catch (error) {
                        if (error instanceof UserClaimsError) {
                            rejectSession(error);
                        } else {
                            console.error('Auth check failed:', error);
                            // Offline / network error: keep the token so the next load can retry.
                            if (error.response) localStorage.removeItem('token');
                            setUser(null);
                        }
                    }
                }
            }
            setLoading(false);
        };

        checkAuth();
    }, [loadUserFromServer, rejectSession]);

    // Re-fetch /me (e.g. after a 403) so a changed role/permission updates the menus. Rate-limited.
    const refreshUser = useCallback(async () => {
        if (!localStorage.getItem('token')) return;
        const now = Date.now();
        if (now - lastRefreshAt.current < REFRESH_MIN_INTERVAL_MS) return;
        lastRefreshAt.current = now;
        try {
            setUser(await loadUserFromServer({ skipForbidden: true }));
        } catch (error) {
            if (error instanceof UserClaimsError) rejectSession(error);
            // Network errors: keep the current (already verified) user.
        }
    }, [loadUserFromServer, rejectSession]);

    const login = async (username, password) => {
        if (!isCryptoAvailable()) {
            logSecureContextError();
            return { success: false, error: SECURE_CONTEXT_MESSAGE };
        }
        try {
            const response = await api.post('auth/login/', await encryptFields({ username, password }));
            const { token, user: plainUser, user_claims: claimsToken } = response.data;
            let verified;
            try {
                verified = await verifiedUserFrom(plainUser, claimsToken);
            } catch (claimsError) {
                console.error(`[Auth] Login response rejected (${claimsError?.code || 'error'}).`);
                revokeToken(token);
                return { success: false, error: SESSION_INVALID_MESSAGE };
            }
            localStorage.setItem('token', token);
            setAuthNotice('');
            setUser(verified);
            return { success: true, user: verified };
        } catch (error) {
            console.error('Login failed:', error);
            return {
                success: false,
                error: error.response?.data?.error || 'Login failed'
            };
        }
    };

    const logout = async () => {
        try {
            await api.post('auth/logout/');
        } catch (error) {
            console.error('Server logout error:', error);
        } finally {
            localStorage.removeItem('token');
            setUser(null);
        }
    };

    const clearAuthNotice = useCallback(() => setAuthNotice(''), []);

    return (
        <AuthContext.Provider value={{ user, login, logout, loading, refreshUser, authNotice, clearAuthNotice }}>
            {!loading && children}
        </AuthContext.Provider>
    );
};

export const useAuth = () => useContext(AuthContext);
