import { useState, useEffect, useRef } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import Navbar from './Navbar';
import Sidebar from './Sidebar';
import FestiveGreetingModal from './FestiveGreetingModal';
import { onForbidden } from '../auth/forbiddenBus';
import { forbiddenReaction } from '../auth/access';
import { useAuth } from '../context/AuthContext';

function Layout() {
    const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
    const [toast, setToast] = useState('');
    const toastTimer = useRef(null);
    const { pathname } = useLocation();
    const navigate = useNavigate();
    const { user, refreshUser } = useAuth();

    // The listener is registered once; it reads the latest values through a ref.
    const latest = useRef({ pathname, user, refreshUser, navigate });
    useEffect(() => {
        latest.current = { pathname, user, refreshUser, navigate };
    });

    // 403s emitted by the axios interceptor (requests with skipForbidden are not emitted)
    useEffect(() => {
        const unsubscribe = onForbidden(({ method }) => {
            const { pathname: path, user: currentUser, refreshUser: refresh, navigate: go } = latest.current;
            const reaction = forbiddenReaction({ method, pathname: path, user: currentUser });
            if (reaction.redirectTo) go(reaction.redirectTo, { replace: true });
            setToast(reaction.toast);
            clearTimeout(toastTimer.current);
            toastTimer.current = setTimeout(() => setToast(''), 4000);
            if (reaction.refreshUser) refresh?.();
        });
        return () => {
            unsubscribe();
            clearTimeout(toastTimer.current);
        };
    }, []);

    return (
        <div className="flex h-screen w-full bg-slate-50 text-slate-900 font-sans overflow-hidden">
            <Sidebar isMobileMenuOpen={isMobileMenuOpen} setIsMobileMenuOpen={setIsMobileMenuOpen} />
            <div className="flex-1 flex flex-col min-w-0 w-full overflow-hidden relative">
                <Navbar onMenuClick={() => setIsMobileMenuOpen(true)} />
                <main className="flex-1 w-full overflow-x-hidden overflow-y-auto p-4 md:p-6 bg-slate-50/50">
                    <Outlet />
                </main>
            </div>
            <FestiveGreetingModal />

            {/* Permission toast */}
            {toast && (
                <div role="alert" className="fixed bottom-6 right-6 z-[100] bg-red-600 text-white text-sm font-semibold px-4 py-3 rounded-xl shadow-lg">
                    {toast}
                </div>
            )}
        </div>
    );
}

export default Layout;
