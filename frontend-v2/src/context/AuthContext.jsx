import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import authService from '../services/auth';
import { setAuthTokenGetter, setOnAuthExpired } from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  if (typeof setAuthTokenGetter === 'function') {
    setAuthTokenGetter(() => authService.getIdToken());
  }

  useEffect(() => {
    checkAuthState();

    setOnAuthExpired(() => {
      setUser(null);
    });

    const unsubscribe = authService.addSessionListener(setUser);
    return () => unsubscribe();
  }, []);

  const checkAuthState = async () => {
    try {
      setLoading(true);
      const currentUser = await authService.getCurrentUser();
      setUser(currentUser);
      setError(null);
    } catch (_) {
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  const signIn = useCallback(async (email, password) => {
    setError(null);
    const result = await authService.signInWithEmail(email, password);
    if (!result.success) setError(result.error);
    return result;
  }, []);

  const signUp = useCallback(async (email, password, name) => {
    setError(null);
    const result = await authService.signUpWithEmail(email, password, name);
    if (!result.success) setError(result.error);
    return result;
  }, []);

  const confirmSignUp = useCallback(async (email, code) => {
    setError(null);
    const result = await authService.confirmSignUp(email, code);
    if (!result.success) setError(result.error);
    else await checkAuthState();
    return result;
  }, []);

  const resendCode = useCallback(async (email) => {
    setError(null);
    const result = await authService.resendVerificationCode(email);
    if (!result.success) setError(result.error);
    return result;
  }, []);

  const signInWithGoogle = useCallback(async () => {
    setError(null);
    try { await authService.signInWithGoogle(); }
    catch (_) { setError('Google sign-in failed.'); }
  }, []);

  const signOut = useCallback(async () => {
    setError(null);
    const result = await authService.signOut();
    if (result.success) setUser(null);
    else setError(result.error);
    return result;
  }, []);

  const forgotPassword = useCallback(async (email) => {
    setError(null);
    const result = await authService.forgotPassword(email);
    if (!result.success) setError(result.error);
    return result;
  }, []);

  const confirmPasswordReset = useCallback(async (email, code, newPassword) => {
    setError(null);
    const result = await authService.confirmForgotPassword(email, code, newPassword);
    if (!result.success) setError(result.error);
    return result;
  }, []);

  const clearError = useCallback(() => setError(null), []);

  const value = {
    user,
    loading,
    error,
    isAuthenticated: !!user,
    signIn,
    signUp,
    confirmSignUp,
    resendCode,
    signInWithGoogle,
    signOut,
    forgotPassword,
    confirmPasswordReset,
    clearError,
    refreshAuth: checkAuthState,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
}

export default AuthContext;
