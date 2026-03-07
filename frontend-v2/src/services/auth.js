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

Amplify.configure(amplifyConfig);

class AuthService {
  constructor() {
    this.currentUser = null;
    this.sessionListeners = new Set();
  }

  addSessionListener(callback) {
    this.sessionListeners.add(callback);
    return () => this.sessionListeners.delete(callback);
  }

  notifySessionChange(user) {
    this.currentUser = user;
    this.sessionListeners.forEach(cb => cb(user));
  }

  async signUpWithEmail(email, password, name) {
    try {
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

      return { success: true, isSignUpComplete: result.isSignUpComplete, nextStep: result.nextStep, userId: result.userId };
    } catch (error) {
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  async confirmSignUp(email, code) {
    try {
      const result = await confirmSignUp({ username: email.toLowerCase(), confirmationCode: code });
      if (result.isSignUpComplete) {
        try {
          await autoSignIn();
          const user = await this.getCurrentUser();
          this.notifySessionChange(user);
        } catch (_) {}
      }
      return { success: true, isSignUpComplete: result.isSignUpComplete };
    } catch (error) {
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  async resendVerificationCode(email) {
    try {
      await resendSignUpCode({ username: email.toLowerCase() });
      return { success: true };
    } catch (error) {
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  async signInWithEmail(email, password) {
    try {
      const result = await signIn({ username: email.toLowerCase(), password });
      if (result.isSignedIn) {
        const user = await this.getCurrentUser();
        this.notifySessionChange(user);
        return { success: true, user };
      }
      return { success: true, isSignedIn: result.isSignedIn, nextStep: result.nextStep };
    } catch (error) {
      if (error.name === 'UserNotConfirmedException') {
        return { success: false, error: 'Please verify your email address first.', needsConfirmation: true };
      }
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  async signInWithGoogle() {
    await signInWithRedirect({ provider: 'Google' });
  }

  async signOut(global = false) {
    try {
      await signOut({ global });
      this.notifySessionChange(null);
      this.currentUser = null;
      return { success: true };
    } catch (error) {
      this.notifySessionChange(null);
      this.currentUser = null;
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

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
        tokens: {
          accessToken: session.tokens?.accessToken?.toString(),
          idToken: session.tokens?.idToken?.toString(),
        },
      };
    } catch (_) {
      return null;
    }
  }

  async getSession() {
    try {
      const session = await fetchAuthSession();
      if (!session.tokens) return null;
      return {
        accessToken: session.tokens.accessToken?.toString(),
        idToken: session.tokens.idToken?.toString(),
        expiresAt: session.tokens.accessToken?.payload?.exp,
      };
    } catch (_) {
      return null;
    }
  }

  async getIdToken() {
    const session = await this.getSession();
    return session?.idToken || null;
  }

  async forgotPassword(email) {
    try {
      const result = await resetPassword({ username: email.toLowerCase() });
      return { success: true, nextStep: result.nextStep };
    } catch (error) {
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  async confirmForgotPassword(email, code, newPassword) {
    try {
      await confirmResetPassword({ username: email.toLowerCase(), confirmationCode: code, newPassword });
      return { success: true };
    } catch (error) {
      return { success: false, error: this.getErrorMessage(error) };
    }
  }

  getErrorMessage(error) {
    const map = {
      UserNotFoundException: 'No account found with this email.',
      NotAuthorizedException: 'Incorrect email or password.',
      UserNotConfirmedException: 'Please verify your email first.',
      UsernameExistsException: 'An account with this email already exists.',
      InvalidPasswordException: 'Password must be 8+ chars with uppercase, lowercase, number & special character.',
      CodeMismatchException: 'Invalid verification code.',
      ExpiredCodeException: 'Code expired. Please request a new one.',
      LimitExceededException: 'Too many attempts. Try again later.',
    };
    return map[error.name] || error.message || 'An unexpected error occurred.';
  }
}

const authService = new AuthService();
export default authService;
