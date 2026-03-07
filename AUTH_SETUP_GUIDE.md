# AWS Cognito Authentication Setup Guide

This guide explains how to set up AWS Cognito authentication for the Decipher application, including Google Sign-In and Email/Password authentication.

## Table of Contents

1. [Overview](#overview)
2. [AWS Cognito Setup](#aws-cognito-setup)
3. [Google OAuth Setup](#google-oauth-setup)
4. [Frontend Configuration](#frontend-configuration)
5. [Backend Configuration](#backend-configuration)
6. [Testing](#testing)
7. [Troubleshooting](#troubleshooting)

## Overview

The authentication system supports:
- **Email/Password Sign-Up & Sign-In** - Traditional authentication with email verification
- **Google Sign-In** - OAuth 2.0 integration via Cognito
- **JWT Token Management** - Secure session handling
- **Project Ownership** - Analysis projects linked to user emails

## AWS Cognito Setup

### Step 1: Create a User Pool

1. Go to AWS Console → Cognito → User Pools
2. Click "Create user pool"
3. Configure sign-in options:
   - Select "Email" as a sign-in option
   - Enable "Federated identity providers" → Google
4. Configure security requirements:
   - Password minimum length: 8 characters
   - Require uppercase, lowercase, numbers, special characters
5. Configure sign-up experience:
   - Enable self-registration
   - Select "Send email message to verify email"
6. Configure messaging:
   - Use Cognito's default email for testing
   - For production, configure Amazon SES
7. Name your user pool (e.g., "decipher-users")

### Step 2: Create an App Client

1. In your User Pool, go to "App integration" tab
2. Click "Create app client"
3. Configure:
   - App type: "Public client"
   - App client name: "decipher-web"
   - **Don't generate a client secret** (public web apps don't use secrets)
4. Under "Hosted UI":
   - Add callback URLs: `http://localhost:3000`, `https://your-production-domain.com`
   - Add sign-out URLs: `http://localhost:3000`, `https://your-production-domain.com`
   - Select OAuth 2.0 grant types: "Authorization code grant"
   - Select OpenID Connect scopes: `email`, `openid`, `profile`
5. Save the **User Pool ID** and **App Client ID**

### Step 3: Configure Domain

1. In "App integration" → "Domain"
2. Create a Cognito domain: `your-app-name` (will become `your-app-name.auth.region.amazoncognito.com`)
3. Save the full domain URL

## Google OAuth Setup

### Step 1: Create Google OAuth Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a new project or select existing
3. Go to "APIs & Services" → "Credentials"
4. Click "Create Credentials" → "OAuth 2.0 Client IDs"
5. Configure consent screen:
   - App name: "Decipher"
   - User support email: your email
   - Authorized domains: your production domain
6. Create OAuth Client ID:
   - Application type: "Web application"
   - Name: "Decipher Web Client"
   - Authorized JavaScript origins:
     - `http://localhost:3000`
     - `https://your-production-domain.com`
   - Authorized redirect URIs:
     - `https://your-cognito-domain.auth.region.amazoncognito.com/oauth2/idpresponse`
7. Save the **Client ID** and **Client Secret**

### Step 2: Configure Google as Identity Provider in Cognito

1. In Cognito User Pool → "Sign-in experience" → "Federated identity provider sign-in"
2. Click "Add identity provider" → "Google"
3. Enter:
   - Client ID: Your Google OAuth Client ID
   - Client secret: Your Google OAuth Client Secret
   - Authorized scopes: `profile email openid`
4. Under "Attribute mapping":
   - Map `email` → `email`
   - Map `name` → `name`
   - Map `picture` → `picture`
5. Save

### Step 3: Update App Client

1. Go to your App Client settings
2. Under "Identity providers", enable "Google"
3. Save changes

## Frontend Configuration

### Step 1: Create Environment File

Copy `frontend/env.example.txt` to `frontend/.env` and fill in:

```bash
# API Backend URL
VITE_API_URL=http://localhost:5000

# AWS Region
VITE_AWS_REGION=us-east-1

# Cognito User Pool ID
VITE_COGNITO_USER_POOL_ID=us-east-1_XXXXXXXXX

# Cognito App Client ID
VITE_COGNITO_CLIENT_ID=xxxxxxxxxxxxxxxxxxxxxxxxxx

# Cognito Domain (without https://)
VITE_COGNITO_DOMAIN=your-app.auth.us-east-1.amazoncognito.com

# OAuth Redirect URLs (must match Cognito settings)
VITE_OAUTH_REDIRECT_SIGN_IN=http://localhost:3000
VITE_OAUTH_REDIRECT_SIGN_OUT=http://localhost:3000
```

### Step 2: Build and Run

```bash
cd frontend
npm install
npm run dev
```

## Backend Configuration

### Step 1: Create Environment File

Add Cognito settings to your backend `.env`:

```bash
# AWS Region
AWS_REGION=us-east-1

# Cognito User Pool ID
COGNITO_USER_POOL_ID=us-east-1_XXXXXXXXX

# Cognito App Client ID
COGNITO_CLIENT_ID=xxxxxxxxxxxxxxxxxxxxxxxxxx
```

### Step 2: Verify Integration

The backend `cognito_auth.py` module automatically:
- Fetches and caches JWKS keys from Cognito
- Verifies JWT tokens on protected routes
- Extracts user email for project ownership

## Testing

### Test Email Sign-Up

1. Navigate to `/login`
2. Click "Sign up"
3. Enter email, password (min 8 chars), and name
4. Check email for verification code
5. Enter code to verify
6. You should be automatically signed in

### Test Google Sign-In

1. Navigate to `/login`
2. Click "Continue with Google"
3. Select your Google account
4. Grant permissions
5. You should be redirected back and signed in

### Test Project Ownership

1. Sign in with User A
2. Create a project in Analysis
3. Sign out
4. Sign in with User B
5. Verify User B cannot see User A's projects

## API Authentication

All authenticated API requests require the `Authorization` header:

```
Authorization: Bearer <id_token>
```

The frontend automatically includes this header via the `api.js` service.

## Troubleshooting

### "Invalid token" errors

- Verify Cognito User Pool ID and Client ID match
- Check that tokens haven't expired (default: 1 hour)
- Verify JWKS URL is accessible

### Google Sign-In not working

- Check redirect URIs match exactly (including trailing slashes)
- Verify Google OAuth Client ID/Secret in Cognito
- Check Cognito domain is properly configured

### "User not found" after sign-up

- Email verification may be pending
- Check spam folder for verification email
- Try resending verification code

### CORS errors

- Verify frontend URL is in Cognito callback URLs
- Check backend CORS configuration allows Authorization header

## Security Best Practices

1. **Use HTTPS in production** - Required for OAuth
2. **Rotate Cognito domain** periodically
3. **Enable MFA** for sensitive applications
4. **Monitor CloudWatch** for failed authentication attempts
5. **Set token expiration** appropriately (default: 1 hour for access tokens)

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Frontend                              │
│  ┌─────────────┐   ┌─────────────┐   ┌─────────────┐       │
│  │   Login     │   │  AuthContext│   │   api.js    │       │
│  │  Component  │──▶│   Provider  │──▶│  (tokens)   │       │
│  └─────────────┘   └─────────────┘   └─────────────┘       │
└───────────────────────────┬─────────────────────────────────┘
                            │
                            │ JWT Token
                            ▼
┌─────────────────────────────────────────────────────────────┐
│                        Backend                               │
│  ┌─────────────┐   ┌─────────────┐   ┌─────────────┐       │
│  │ cognito_auth│◀──│   Flask     │──▶│  document_  │       │
│  │    .py      │   │   Routes    │   │ analysis_api│       │
│  └─────────────┘   └─────────────┘   └─────────────┘       │
│         │                                    │               │
│         │ Verify Token                       │               │
│         ▼                                    ▼               │
│  ┌─────────────┐                    ┌─────────────┐         │
│  │   Cognito   │                    │  S3 Projects│         │
│  │    JWKS     │                    │ (user_email)│         │
│  └─────────────┘                    └─────────────┘         │
└─────────────────────────────────────────────────────────────┘
```

## Files Modified/Created

### Frontend
- `src/config/cognito.js` - Cognito configuration
- `src/services/auth.js` - Authentication service
- `src/context/AuthContext.jsx` - React auth context
- `src/components/Auth/Login.jsx` - Login/Signup UI
- `src/components/Auth/ProtectedRoute.jsx` - Route protection
- `src/components/Navbar.jsx` - Updated with auth UI
- `src/App.jsx` - Updated with auth routing
- `src/services/api.js` - Updated with auth headers

### Backend
- `cognito_auth.py` - JWT verification module
- `document_analysis_api.py` - Updated with auth decorators

---

For support, check the AWS Cognito documentation or open an issue in the project repository.











