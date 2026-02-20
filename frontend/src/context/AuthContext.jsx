/**
 * Authentication Context
 * 
 * Provides authentication state and methods to the entire application
 * Uses AWS Cognito through the auth service
 */

import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import authService from '../services/auth';
import { setAuthTokenGetter } from '../services/api';

// Create the context
const AuthContext = createContext(null);

/**
 * Authentication Provider Component
 * Wraps the application and provides auth state and methods
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Set up auth token getter IMMEDIATELY (not in useEffect)
  // This ensures API calls can get tokens before any component mounts
  if (typeof setAuthTokenGetter === 'function') {
    setAuthTokenGetter(() => authService.getIdToken());
  }

  // Check for existing session on mount
  useEffect(() => {
    checkAuthState();
    
    // Listen for session changes
    const unsubscribe = authService.addSessionListener((newUser) => {
      setUser(newUser);
    });

    return () => unsubscribe();
  }, []);

  /**
   * Check current authentication state
   */
  const checkAuthState = async () => {
    try {
      setLoading(true);
      const currentUser = await authService.getCurrentUser();
      setUser(currentUser);
      setError(null);
    } catch (err) {
      console.error('Auth state check error:', err);
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  /**
   * Sign up with email and password
   */
  const signUp = useCallback(async (email, password, name) => {
    setError(null);
    const result = await authService.signUpWithEmail(email, password, name);
    if (!result.success) {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Confirm sign up with verification code
   */
  const confirmSignUp = useCallback(async (email, code) => {
    setError(null);
    const result = await authService.confirmSignUp(email, code);
    if (!result.success) {
      setError(result.error);
    } else {
      await checkAuthState();
    }
    return result;
  }, []);

  /**
   * Resend verification code
   */
  const resendCode = useCallback(async (email) => {
    setError(null);
    const result = await authService.resendVerificationCode(email);
    if (!result.success) {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Sign in with email and password
   */
  const signIn = useCallback(async (email, password) => {
    setError(null);
    const result = await authService.signInWithEmail(email, password);
    if (!result.success) {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Sign in with Google
   */
  const signInWithGoogle = useCallback(async () => {
    setError(null);
    try {
      await authService.signInWithGoogle();
    } catch (err) {
      setError('Failed to sign in with Google. Please try again.');
    }
  }, []);

  /**
   * Sign out
   */
  const signOut = useCallback(async () => {
    setError(null);
    const result = await authService.signOut();
    if (result.success) {
      setUser(null);
    } else {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Initiate password reset
   */
  const forgotPassword = useCallback(async (email) => {
    setError(null);
    const result = await authService.forgotPassword(email);
    if (!result.success) {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Confirm password reset
   */
  const confirmPasswordReset = useCallback(async (email, code, newPassword) => {
    setError(null);
    const result = await authService.confirmForgotPassword(email, code, newPassword);
    if (!result.success) {
      setError(result.error);
    }
    return result;
  }, []);

  /**
   * Get current auth token for API calls
   */
  const getAuthToken = useCallback(async () => {
    return await authService.getIdToken();
  }, []);

  /**
   * Clear any auth errors
   */
  const clearError = useCallback(() => {
    setError(null);
  }, []);

  // Context value
  const value = {
    // State
    user,
    loading,
    error,
    isAuthenticated: !!user,
    
    // Methods
    signUp,
    confirmSignUp,
    resendCode,
    signIn,
    signInWithGoogle,
    signOut,
    forgotPassword,
    confirmPasswordReset,
    getAuthToken,
    clearError,
    refreshAuth: checkAuthState,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

/**
 * Custom hook to use auth context
 * @returns {Object} Auth context value
 */
export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export default AuthContext;

