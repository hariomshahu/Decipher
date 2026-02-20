/**
 * Protected Route Component
 * 
 * Wraps routes that require authentication
 * Redirects to login page if user is not authenticated
 */

import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';

/**
 * Protected Route wrapper
 * @param {Object} props
 * @param {React.ReactNode} props.children - Child components to render
 * @param {boolean} props.requireAuth - Whether authentication is required (default: true)
 * @returns {React.ReactNode}
 */
function ProtectedRoute({ children, requireAuth = true }) {
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  // Show loading spinner while checking auth state
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-white to-[#00A17D]">
        <div className="flex flex-col items-center gap-4">
          <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-[#2A1055]"></div>
          <p className="text-[#2A1055]/70 font-medium">Loading...</p>
        </div>
      </div>
    );
  }

  // If auth is required and user is not authenticated, redirect to login
  if (requireAuth && !isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  // If auth is not required but user IS authenticated (e.g., login page)
  // This can be used to redirect authenticated users away from login page
  if (!requireAuth && isAuthenticated) {
    const from = location.state?.from?.pathname || '/analysis';
    return <Navigate to={from} replace />;
  }

  return children;
}

export default ProtectedRoute;











