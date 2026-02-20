import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import Navbar from './components/Navbar';
import LandingPage from './components/LandingPage';
import Chat from './components/Chat';
import StatsDashboard from './components/StatsDashboard';
import Decfinder from './components/Decfinder';
import MelAgent from './components/MelAgent';
import FARAgent from './components/FARAgent';
import ProposalNavigator from './components/ProposalNavigator';
import DocumentAnalysis from './components/DocumentAnalysis';
import EvidenceTracing from './components/EvidenceTracing';
import { Login, ProtectedRoute } from './components/Auth';

/**
 * Main App Layout for authenticated users
 * Shows navbar and content
 */
function AuthenticatedLayout({ children }) {
  return (
    <div className="min-h-screen bg-gradient-to-br from-white to-[#00A17D]">
      <Navbar />
      {children}
    </div>
  );
}

/**
 * Home route handler
 * Shows landing page for guests, redirects to chat for authenticated users
 */
function HomeRoute() {
  const { isAuthenticated, loading } = useAuth();
  
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-purple-900 to-slate-900">
        <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-emerald-500"></div>
      </div>
    );
  }
  
  if (isAuthenticated) {
    return <Navigate to="/chat" replace />;
  }
  
  return <LandingPage />;
}

function App() {
  return (
    <AuthProvider>
    <Router>
        <Routes>
          {/* Public routes */}
          <Route path="/" element={<HomeRoute />} />
          
          {/* Login route - no navbar, redirects if already authenticated */}
          <Route 
            path="/login" 
            element={
              <ProtectedRoute requireAuth={false}>
                <Login />
              </ProtectedRoute>
            } 
          />
          
          {/* Protected routes - require authentication */}
          <Route 
            path="/chat" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <Chat />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/stats" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <StatsDashboard />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/decfinder" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <Decfinder />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/mel" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <MelAgent />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/far" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <FARAgent />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/proposals" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <ProposalNavigator />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/analysis" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <DocumentAnalysis />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          <Route 
            path="/evidence-tracing" 
            element={
              <ProtectedRoute>
                <AuthenticatedLayout>
                  <EvidenceTracing />
                </AuthenticatedLayout>
              </ProtectedRoute>
            } 
          />
          
          {/* Catch-all redirect to home */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
    </Router>
    </AuthProvider>
  );
}

export default App;
