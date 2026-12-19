import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { canAccessRoute, homePathFor } from '../auth/access';

// Guards an admin route with the same rule the Sidebar uses to show its menu item (src/auth/access.js).
// Unauthorised users go to /student (students) or / (everyone else). UI only; the API answers 403 anyway.
const AccessRoute = ({ path, children }) => {
    const { user } = useAuth();
    const location = useLocation();

    if (!user) {
        return <Navigate to="/login" state={{ from: location }} replace />;
    }
    if (!canAccessRoute(user, path)) {
        return <Navigate to={homePathFor(user)} replace />;
    }
    return children;
};

export default AccessRoute;
