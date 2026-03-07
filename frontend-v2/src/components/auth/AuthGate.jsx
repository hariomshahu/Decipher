import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import LoginModal from './LoginModal'

export default function AuthGate({ children }) {
  const { isAuthenticated, loading } = useAuth()
  const [showLogin, setShowLogin] = useState(false)

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50">
        <div className="flex flex-col items-center gap-3">
          <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-b-2 border-brand-green" />
          <p className="text-gray-500 text-sm font-medium">Loading...</p>
        </div>
      </div>
    )
  }

  if (!isAuthenticated) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-gradient-to-br from-gray-50 to-gray-100 p-4">
        <div className="text-center mb-8">
          <h1 className="text-2xl font-bold text-gray-900 mb-2">DECipher</h1>
          <p className="text-gray-500">Sign in to access the application</p>
        </div>
        <button
          onClick={() => setShowLogin(true)}
          className="px-6 py-2.5 text-white text-sm font-medium rounded-lg transition"
          style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
        >
          Sign In
        </button>
        <LoginModal open={showLogin} onClose={() => setShowLogin(false)} />
      </div>
    )
  }

  return children
}
