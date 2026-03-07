/**
 * AWS Cognito Authentication Service
 * 
 * Production-grade authentication service using AWS Cognito
 * Supports:
 * - Email/Password sign-up and sign-in
 * - Google OAuth sign-in
 * - Token management and refresh
 * - Session persistence
 */

import { Amplify } from 'aws-amplify';
import {
  signUp,
  confirmSignUp,
  signIn,
  signOut,
  getCurrentUser,
  fetchUserAttributes,
  fetchAuthSession,
  resendSignUpCode,
  resetPassword,
  confirmResetPassword,
  signInWithRedirect,
  autoSignIn,
} from 'aws-amplify/auth';
import { amplifyConfig } from '../config/cognito';

// Initialize Amplify with Cognito configuration
Amplify.configure(amplifyConfig);

/**
 * Authentication Service Class
 */
class AuthService {
  constructor() {
    this.currentUser = null;
    this.sessionListeners = new Set();
  }

  /**
   * Add a listener for session changes
   * @param {Function} callback - Callback function when session changes
   */
  addSessionListener(callback) {
    this.sessionListeners.add(callback);
    return () => this.sessionListeners.delete(callback);
  }

  /**
   * Notify all listeners of session change
   */
  notifySessionChange(user) {
    this.currentUser = user;
    this.sessionListeners.forEach(callback => callback(user));
  }

  /**
   * Sign up with email and password
   * @param {string} email - User email
   * @param {string} password - User password
   * @param {string} name - User's full name
   * @returns {Promise<Object>} Sign up result
   */
  async signUpWithEmail(email, password, name) {
    try {
      // Split name into given_name and family_name for Cognito
      const nameParts = (name || '').trim().split(/\s+/);
      const givenName = nameParts[0] || email.split('@')[0];
      const familyName = nameParts.slice(1).join(' ') || givenName;

      const result = await signUp({
        username: email.toLowerCase(),
        password,
        options: {
          userAttributes: {
            email: email.toLowerCase(),
            name: name || email.split('@')[0],
            given_name: givenName,
            family_name: familyName,
          },
          autoSignIn: true,
        },
      });

      return {
        success: true,
        isSignUpComplete: result.isSignUpComplete,
        nextStep: result.nextStep,
        userId: result.userId,
      };
    } catch (error) {
      console.error('Sign up error:', error);
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Confirm sign up with verification code
   * @param {string} email - User email
   * @param {string} code - Verification code
   * @returns {Promise<Object>} Confirmation result
   */
  async confirmSignUp(email, code) {
    try {
      const result = await confirmSignUp({
        username: email.toLowerCase(),
        confirmationCode: code,
      });

      // Try auto sign-in after confirmation
      if (result.isSignUpComplete) {
        try {
          await autoSignIn();
          const user = await this.getCurrentUser();
          this.notifySessionChange(user);
        } catch (autoSignInError) {
          if (import.meta.env.DEV) {
            console.debug('Auto sign-in not available:', autoSignInError);
          }
        }
      }

      return {
        success: true,
        isSignUpComplete: result.isSignUpComplete,
      };
    } catch (error) {
      console.error('Confirm sign up error:', error);
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Resend verification code
   * @param {string} email - User email
   * @returns {Promise<Object>} Result
   */
  async resendVerificationCode(email) {
    try {
      await resendSignUpCode({
        username: email.toLowerCase(),
      });
      return { success: true };
    } catch (error) {
      console.error('Resend code error:', error);
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Sign in with email and password
   * @param {string} email - User email
   * @param {string} password - User password
   * @returns {Promise<Object>} Sign in result
   */
  async signInWithEmail(email, password) {
    try {
      const result = await signIn({
        username: email.toLowerCase(),
        password,
      });

      if (result.isSignedIn) {
        const user = await this.getCurrentUser();
        this.notifySessionChange(user);
        return {
          success: true,
          user,
        };
      }

      // Handle MFA or other challenges
      return {
        success: true,
        isSignedIn: result.isSignedIn,
        nextStep: result.nextStep,
      };
    } catch (error) {
      console.error('Sign in error:', error);
      
      // Check if user needs to confirm sign up
      if (error.name === 'UserNotConfirmedException') {
        return {
          success: false,
          error: 'Please verify your email address first.',
          needsConfirmation: true,
        };
      }
      
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Sign in with Google (OAuth redirect)
   * @returns {Promise<void>}
   */
  async signInWithGoogle() {
    try {
      await signInWithRedirect({
        provider: 'Google',
      });
    } catch (error) {
      console.error('Google sign in error:', error);
      throw error;
    }
  }

  /**
   * Sign out current user
   * @param {boolean} global - Sign out from all devices
   * @returns {Promise<Object>} Sign out result
   */
  async signOut(global = false) {
    try {
      await signOut({ global });
      this.notifySessionChange(null);
      // Clear any cached auth data
      this.currentUser = null;
      return { success: true };
    } catch (error) {
      console.error('Sign out error:', error);
      // Even if signOut fails, clear local state
      this.notifySessionChange(null);
      this.currentUser = null;
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Get current authenticated user
   * @returns {Promise<Object|null>} User object or null
   */
  async getCurrentUser() {
    try {
      const user = await getCurrentUser();
      const attributes = await fetchUserAttributes();
      const session = await fetchAuthSession();

      return {
        userId: user.userId,
        username: user.username,
        email: attributes.email,
        name: attributes.name || attributes.email?.split('@')[0] || 'User',
        picture: attributes.picture || null,
        emailVerified: attributes.email_verified === 'true',
        identities: attributes.identities ? JSON.parse(attributes.identities) : [],
        tokens: {
          accessToken: session.tokens?.accessToken?.toString(),
          idToken: session.tokens?.idToken?.toString(),
        },
      };
    } catch (error) {
      // User not authenticated
      return null;
    }
  }

  /**
   * Get current auth session with tokens
   * @returns {Promise<Object|null>} Session with tokens
   */
  async getSession() {
    try {
      const session = await fetchAuthSession();
      if (!session.tokens) {
        return null;
      }
      return {
        accessToken: session.tokens.accessToken?.toString(),
        idToken: session.tokens.idToken?.toString(),
        expiresAt: session.tokens.accessToken?.payload?.exp,
      };
    } catch (error) {
      return null;
    }
  }

  /**
   * Get ID token for API authentication
   * @returns {Promise<string|null>} ID token string
   */
  async getIdToken() {
    const session = await this.getSession();
    const token = session?.idToken || null;
    if (import.meta.env.DEV) {
      console.debug('[AUTH] getIdToken - session:', !!session, 'token:', !!token);
    }
    return token;
  }

  /**
   * Get access token for API authentication
   * @returns {Promise<string|null>} Access token string
   */
  async getAccessToken() {
    const session = await this.getSession();
    return session?.accessToken || null;
  }

  /**
   * Initiate password reset
   * @param {string} email - User email
   * @returns {Promise<Object>} Result
   */
  async forgotPassword(email) {
    try {
      const result = await resetPassword({
        username: email.toLowerCase(),
      });
      return {
        success: true,
        nextStep: result.nextStep,
      };
    } catch (error) {
      console.error('Forgot password error:', error);
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Confirm password reset with code
   * @param {string} email - User email
   * @param {string} code - Verification code
   * @param {string} newPassword - New password
   * @returns {Promise<Object>} Result
   */
  async confirmForgotPassword(email, code, newPassword) {
    try {
      await confirmResetPassword({
        username: email.toLowerCase(),
        confirmationCode: code,
        newPassword,
      });
      return { success: true };
    } catch (error) {
      console.error('Confirm forgot password error:', error);
      return {
        success: false,
        error: this.getErrorMessage(error),
      };
    }
  }

  /**
   * Check if user is authenticated
   * @returns {Promise<boolean>}
   */
  async isAuthenticated() {
    const user = await this.getCurrentUser();
    return user !== null;
  }

  /**
   * Get user-friendly error message
   * @param {Error} error - Error object
   * @returns {string} User-friendly error message
   */
  getErrorMessage(error) {
    console.error('Auth error details:', error.name, error.message, error);
    
    // First check by error name for most accurate messages
    const errorMessages = {
      'UserNotFoundException': 'No account found with this email address. Please sign up first.',
      'NotAuthorizedException': 'Incorrect email or password. Please try again.',
      'UserNotConfirmedException': 'Please verify your email address first.',
      'UsernameExistsException': 'An account with this email already exists.',
      'InvalidPasswordException': 'Password does not meet requirements. Must be at least 8 characters with uppercase, lowercase, numbers, and special characters.',
      'CodeMismatchException': 'Invalid verification code. Please try again.',
      'ExpiredCodeException': 'Verification code has expired. Please request a new one.',
      'LimitExceededException': 'Too many attempts. Please try again later.',
    };

    // Return specific error if we have a mapping
    if (errorMessages[error.name]) {
      return errorMessages[error.name];
    }

    // For InvalidParameterException, check for specific issues
    if (error.name === 'InvalidParameterException') {
      const msg = error.message?.toLowerCase() || '';
      if (msg.includes('password')) {
        return 'Password must be at least 8 characters with uppercase, lowercase, numbers, and special characters (!@#$%^&*).';
      }
      return error.message || 'Invalid input. Please check your information.';
    }

    return error.message || 'An unexpected error occurred. Please try again.';
  }
}

// Export singleton instance
const authService = new AuthService();
export default authService;

// Export individual methods for convenience
export const {
  signUpWithEmail,
  confirmSignUp: confirmSignUpCode,
  resendVerificationCode,
  signInWithEmail,
  signInWithGoogle,
  signOut: logout,
  getCurrentUser: getUser,
  getSession,
  getIdToken,
  getAccessToken,
  forgotPassword,
  confirmForgotPassword,
  isAuthenticated,
} = {
  signUpWithEmail: (...args) => authService.signUpWithEmail(...args),
  confirmSignUp: (...args) => authService.confirmSignUp(...args),
  resendVerificationCode: (...args) => authService.resendVerificationCode(...args),
  signInWithEmail: (...args) => authService.signInWithEmail(...args),
  signInWithGoogle: () => authService.signInWithGoogle(),
  signOut: (...args) => authService.signOut(...args),
  getCurrentUser: () => authService.getCurrentUser(),
  getSession: () => authService.getSession(),
  getIdToken: () => authService.getIdToken(),
  getAccessToken: () => authService.getAccessToken(),
  forgotPassword: (...args) => authService.forgotPassword(...args),
  confirmForgotPassword: (...args) => authService.confirmForgotPassword(...args),
  isAuthenticated: () => authService.isAuthenticated(),
};


