import { useState, useEffect } from 'react'
import { useAuth } from '../../context/AuthContext'

const TABS = { SIGN_IN: 'signin', SIGN_UP: 'signup', VERIFY: 'verify', FORGOT: 'forgot', RESET: 'reset' }

export default function LoginModal({ open, onClose, inline }) {
  const { signIn, signUp, confirmSignUp, resendCode, signInWithGoogle, forgotPassword, confirmPasswordReset, error, clearError, isAuthenticated } = useAuth()

  const [tab, setTab] = useState(TABS.SIGN_IN)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [loading, setLoading] = useState(false)
  const [localError, setLocalError] = useState('')
  const [success, setSuccess] = useState('')

  useEffect(() => {
    if (isAuthenticated && open && onClose) onClose()
  }, [isAuthenticated, open, onClose])

  useEffect(() => {
    clearError()
    setLocalError('')
    setSuccess('')
  }, [tab, clearError])

  if (!inline && !open) return null

  const displayError = localError || error

  const handleSignIn = async (e) => {
    e.preventDefault()
    setLocalError('')
    setLoading(true)
    try {
      const result = await signIn(email, password)
      if (result.success && onClose) onClose()
      else if (result.needsConfirmation) setTab(TABS.VERIFY)
    } catch (err) { setLocalError(err.message) }
    finally { setLoading(false) }
  }

  const handleSignUp = async (e) => {
    e.preventDefault()
    setLocalError('')
    if (password !== confirmPw) { setLocalError('Passwords do not match'); return }
    if (password.length < 8) { setLocalError('Password must be at least 8 characters'); return }
    if (!name.trim()) { setLocalError('Please enter your name'); return }
    setLoading(true)
    try {
      const result = await signUp(email, password, name)
      if (result.success && !result.isSignUpComplete) {
        setSuccess('Verification code sent to your email')
        setTab(TABS.VERIFY)
      }
    } catch (err) { setLocalError(err.message) }
    finally { setLoading(false) }
  }

  const handleVerify = async (e) => {
    e.preventDefault()
    setLocalError('')
    setLoading(true)
    try {
      const result = await confirmSignUp(email, code)
      if (result.success) { setSuccess('Verified! Signing in...') }
    } catch (err) { setLocalError(err.message) }
    finally { setLoading(false) }
  }

  const handleForgot = async (e) => {
    e.preventDefault()
    setLocalError('')
    setLoading(true)
    try {
      const result = await forgotPassword(email)
      if (result.success) { setSuccess('Reset code sent'); setTab(TABS.RESET) }
    } catch (err) { setLocalError(err.message) }
    finally { setLoading(false) }
  }

  const handleReset = async (e) => {
    e.preventDefault()
    setLocalError('')
    if (password !== confirmPw) { setLocalError('Passwords do not match'); return }
    setLoading(true)
    try {
      const result = await confirmPasswordReset(email, code, password)
      if (result.success) { setSuccess('Password reset! Please sign in.'); setTab(TABS.SIGN_IN); setPassword(''); setConfirmPw(''); setCode('') }
    } catch (err) { setLocalError(err.message) }
    finally { setLoading(false) }
  }

  const inputClass = "w-full px-3.5 py-2.5 bg-gray-50 border border-gray-200 rounded-lg text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:border-brand-green focus:ring-1 focus:ring-brand-green/20 transition"
  const labelClass = "block text-sm font-medium text-gray-700 mb-1.5"
  const btnClass = "w-full py-2.5 px-4 text-white text-sm font-medium rounded-lg transition disabled:opacity-50 disabled:cursor-not-allowed"

  const formContent = (
    <div className={`bg-white rounded-2xl w-full max-w-md p-6 relative ${inline ? 'shadow-lg border border-gray-100' : 'shadow-2xl'}`} onClick={e => e.stopPropagation()}>
      {!inline && (
        <button onClick={onClose} className="absolute top-4 right-4 p-1 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
          </svg>
        </button>
      )}

      {/* Header */}
        <div className="text-center mb-6">
          <div className="flex items-center justify-center gap-2 mb-2">
            <img src="/Decipher_fav_icon.svg" alt="DECipher" width={28} height={28} />
            <span className="text-xl font-semibold text-gray-900 tracking-tight">DECipher</span>
          </div>
          <p className="text-sm text-gray-500">
            {tab === TABS.SIGN_IN && 'Sign in to your account'}
            {tab === TABS.SIGN_UP && 'Create a new account'}
            {tab === TABS.VERIFY && `Enter the code sent to ${email}`}
            {tab === TABS.FORGOT && 'Enter your email to get a reset code'}
            {tab === TABS.RESET && 'Enter the code and your new password'}
          </p>
        </div>

        {/* Messages */}
        {success && (
          <div className="mb-4 p-3 rounded-lg bg-green-50 border border-green-200 text-green-700 text-sm flex items-center gap-2">
            <svg width="16" height="16" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd"/></svg>
            {success}
          </div>
        )}
        {displayError && (
          <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-red-600 text-sm flex items-center gap-2">
            <svg width="16" height="16" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd"/></svg>
            {displayError}
          </div>
        )}

        {/* Sign In */}
        {tab === TABS.SIGN_IN && (
          <form onSubmit={handleSignIn} className="space-y-4">
            <div>
              <label className={labelClass}>Email</label>
              <input type="email" value={email} onChange={e => setEmail(e.target.value)} className={inputClass} placeholder="you@example.com" required autoComplete="email"/>
            </div>
            <div>
              <label className={labelClass}>Password</label>
              <div className="relative">
                <input type={showPw ? 'text' : 'password'} value={password} onChange={e => setPassword(e.target.value)} className={`${inputClass} pr-10`} placeholder="Enter password" required autoComplete="current-password"/>
                <button type="button" onClick={() => setShowPw(!showPw)} className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/></svg>
                </button>
              </div>
              <div className="flex justify-end mt-1.5">
                <button type="button" onClick={() => setTab(TABS.FORGOT)} className="text-xs text-brand-green hover:underline">Forgot password?</button>
              </div>
            </div>
            <button type="submit" disabled={loading} className={btnClass} style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}>
              {loading ? 'Signing in...' : 'Sign In'}
            </button>
            <div className="relative my-4"><div className="absolute inset-0 flex items-center"><div className="w-full border-t border-gray-200"/></div><div className="relative flex justify-center text-xs"><span className="px-3 bg-white text-gray-400">or</span></div></div>
            <button type="button" onClick={signInWithGoogle} className="w-full py-2.5 px-4 bg-white border border-gray-200 text-gray-700 text-sm font-medium rounded-lg hover:bg-gray-50 transition flex items-center justify-center gap-2.5">
              <svg width="16" height="16" viewBox="0 0 24 24"><path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/><path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/></svg>
              Continue with Google
            </button>
            <p className="text-center text-sm text-gray-500 mt-4">
              Don't have an account? <button type="button" onClick={() => setTab(TABS.SIGN_UP)} className="text-brand-green font-medium hover:underline">Sign up</button>
            </p>
          </form>
        )}

        {/* Sign Up */}
        {tab === TABS.SIGN_UP && (
          <form onSubmit={handleSignUp} className="space-y-4">
            <div>
              <label className={labelClass}>Full Name</label>
              <input type="text" value={name} onChange={e => setName(e.target.value)} className={inputClass} placeholder="Your name" required autoComplete="name"/>
            </div>
            <div>
              <label className={labelClass}>Email</label>
              <input type="email" value={email} onChange={e => setEmail(e.target.value)} className={inputClass} placeholder="you@example.com" required autoComplete="email"/>
            </div>
            <div>
              <label className={labelClass}>Password</label>
              <input type="password" value={password} onChange={e => setPassword(e.target.value)} className={inputClass} placeholder="8+ characters" required minLength={8} autoComplete="new-password"/>
              <p className="text-xs text-gray-400 mt-1">Uppercase, lowercase, number & special character</p>
            </div>
            <div>
              <label className={labelClass}>Confirm Password</label>
              <input type="password" value={confirmPw} onChange={e => setConfirmPw(e.target.value)} className={inputClass} placeholder="Repeat password" required autoComplete="new-password"/>
            </div>
            <button type="submit" disabled={loading} className={btnClass} style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}>
              {loading ? 'Creating account...' : 'Create Account'}
            </button>
            <p className="text-center text-sm text-gray-500 mt-4">
              Already have an account? <button type="button" onClick={() => setTab(TABS.SIGN_IN)} className="text-brand-green font-medium hover:underline">Sign in</button>
            </p>
          </form>
        )}

        {/* Verify */}
        {tab === TABS.VERIFY && (
          <form onSubmit={handleVerify} className="space-y-4">
            <div>
              <label className={labelClass}>Verification Code</label>
              <input type="text" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} className={`${inputClass} text-center text-lg tracking-[0.3em]`} placeholder="000000" required maxLength={6} autoComplete="one-time-code"/>
            </div>
            <button type="submit" disabled={loading || code.length !== 6} className={btnClass} style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}>
              {loading ? 'Verifying...' : 'Verify Email'}
            </button>
            <p className="text-center text-sm text-gray-500">
              <button type="button" onClick={() => { resendCode(email); setSuccess('Code resent!') }} className="text-brand-green hover:underline">Resend code</button>
            </p>
          </form>
        )}

        {/* Forgot */}
        {tab === TABS.FORGOT && (
          <form onSubmit={handleForgot} className="space-y-4">
            <div>
              <label className={labelClass}>Email</label>
              <input type="email" value={email} onChange={e => setEmail(e.target.value)} className={inputClass} placeholder="you@example.com" required autoComplete="email"/>
            </div>
            <button type="submit" disabled={loading} className={btnClass} style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}>
              {loading ? 'Sending...' : 'Send Reset Code'}
            </button>
            <p className="text-center text-sm text-gray-500">
              <button type="button" onClick={() => setTab(TABS.SIGN_IN)} className="text-gray-600 hover:underline">Back to sign in</button>
            </p>
          </form>
        )}

        {/* Reset */}
        {tab === TABS.RESET && (
          <form onSubmit={handleReset} className="space-y-4">
            <div>
              <label className={labelClass}>Code</label>
              <input type="text" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} className={`${inputClass} text-center text-lg tracking-[0.3em]`} placeholder="000000" required maxLength={6}/>
            </div>
            <div>
              <label className={labelClass}>New Password</label>
              <input type="password" value={password} onChange={e => setPassword(e.target.value)} className={inputClass} placeholder="8+ characters" required minLength={8} autoComplete="new-password"/>
            </div>
            <div>
              <label className={labelClass}>Confirm Password</label>
              <input type="password" value={confirmPw} onChange={e => setConfirmPw(e.target.value)} className={inputClass} placeholder="Repeat password" required autoComplete="new-password"/>
            </div>
            <button type="submit" disabled={loading} className={btnClass} style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}>
              {loading ? 'Resetting...' : 'Reset Password'}
            </button>
          </form>
        )}
    </div>
  )

  if (inline) return formContent

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm animate-fade-in" onClick={onClose}>
      {formContent}
    </div>
  )
}
