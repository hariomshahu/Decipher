#!/usr/bin/env python3
"""
AWS Cognito Authentication Module

Production-grade authentication using AWS Cognito for:
- JWT token verification
- User identity extraction from tokens
- Authentication middleware for Flask routes

This module verifies Cognito ID tokens and extracts user information
for linking resources (like projects) to authenticated users.
"""

import os
import json
import time
import urllib.request
from functools import wraps
from typing import Optional, Dict, Any, Tuple

from flask import request, jsonify, g
from jose import jwt, jwk, JWTError
from jose.utils import base64url_decode

# ==========================================
# Configuration
# ==========================================

AWS_REGION = os.environ.get('AWS_REGION', 'eu-north-1')
COGNITO_USER_POOL_ID = os.environ.get('COGNITO_USER_POOL_ID', '')
COGNITO_CLIENT_ID = os.environ.get('COGNITO_CLIENT_ID', '')
ENVIRONMENT = os.environ.get('ENVIRONMENT', 'production')
_DEV_AUTH_BYPASS = (
    os.environ.get('ENABLE_DEV_AUTH_BYPASS', 'false').lower() == 'true'
    and ENVIRONMENT != 'production'
)

COGNITO_REGION = COGNITO_USER_POOL_ID.split('_')[0] if '_' in COGNITO_USER_POOL_ID else AWS_REGION

JWKS_URL = f'https://cognito-idp.{COGNITO_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}/.well-known/jwks.json'

# Cache for JWKS keys
_jwks_cache: Dict[str, Any] = {}
_jwks_cache_time: float = 0
JWKS_CACHE_DURATION = 3600  # 1 hour


# ==========================================
# JWKS Key Management
# ==========================================

def get_jwks_keys() -> Dict[str, Any]:
    """
    Fetch and cache JWKS keys from Cognito
    
    Returns:
        Dict containing the JWKS keys
    """
    global _jwks_cache, _jwks_cache_time
    
    current_time = time.time()
    
    # Return cached keys if still valid
    if _jwks_cache and (current_time - _jwks_cache_time) < JWKS_CACHE_DURATION:
        return _jwks_cache
    
    try:
        with urllib.request.urlopen(JWKS_URL, timeout=10) as response:
            _jwks_cache = json.loads(response.read().decode('utf-8'))
            _jwks_cache_time = current_time
            return _jwks_cache
    except Exception as e:
        print(f"Error fetching JWKS keys: {e}")
        # Return cached keys if available, even if expired
        if _jwks_cache:
            return _jwks_cache
        raise


def get_signing_key(token: str) -> Optional[Dict[str, Any]]:
    """
    Get the signing key for a given JWT token
    
    Args:
        token: The JWT token string
        
    Returns:
        The signing key dict or None if not found
    """
    try:
        # Get the kid from the token header
        headers = jwt.get_unverified_headers(token)
        kid = headers.get('kid')
        
        if not kid:
            return None
        
        # Get JWKS keys
        jwks = get_jwks_keys()
        
        # Find matching key
        for key in jwks.get('keys', []):
            if key.get('kid') == kid:
                return key
        
        return None
    except Exception as e:
        print(f"Error getting signing key: {e}")
        return None


# ==========================================
# Token Verification
# ==========================================

def verify_cognito_token(token: str) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """
    Verify a Cognito ID token
    
    Args:
        token: The JWT token string
        
    Returns:
        Tuple of (is_valid, claims_dict, error_message)
    """
    if not token:
        return False, None, "No token provided"
    
    if not COGNITO_USER_POOL_ID:
        if _DEV_AUTH_BYPASS:
            print("WARNING: Dev auth bypass active -- returning mock user. "
                  "NEVER enable ENABLE_DEV_AUTH_BYPASS in production.")
            return True, {
                'sub': 'dev-user',
                'email': 'dev@example.com',
                'name': 'Development User',
                'email_verified': True,
            }, None
        return False, None, "COGNITO_USER_POOL_ID is not configured"
    
    try:
        # Get the signing key
        signing_key = get_signing_key(token)
        
        if not signing_key:
            return False, None, "Unable to find signing key"
        
        # Construct the public key
        public_key = jwk.construct(signing_key)
        
        # Get the message and signature from the token
        message, encoded_signature = token.rsplit('.', 1)
        decoded_signature = base64url_decode(encoded_signature.encode('utf-8'))
        
        # Verify the signature
        if not public_key.verify(message.encode('utf-8'), decoded_signature):
            return False, None, "Signature verification failed"
        
        # Decode and verify claims
        claims = jwt.get_unverified_claims(token)
        
        # Verify expiration
        if time.time() > claims.get('exp', 0):
            return False, None, "Token has expired"
        
        # Verify audience (client_id)
        token_aud = claims.get('aud') or claims.get('client_id')
        if COGNITO_CLIENT_ID and token_aud != COGNITO_CLIENT_ID:
            return False, None, "Token was not issued for this application"
        
        # Verify issuer
        expected_issuer = f'https://cognito-idp.{COGNITO_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}'
        if claims.get('iss') != expected_issuer:
            return False, None, "Invalid token issuer"
        
        # Verify token use (should be 'id' for ID token)
        token_use = claims.get('token_use')
        if token_use not in ['id', 'access']:
            return False, None, "Invalid token use"
        
        return True, claims, None
        
    except JWTError as e:
        return False, None, f"JWT error: {str(e)}"
    except Exception as e:
        print(f"Token verification error: {e}")
        return False, None, f"Verification error: {str(e)}"


def extract_user_from_token(token: str) -> Optional[Dict[str, Any]]:
    """
    Extract user information from a verified token
    
    Args:
        token: The JWT token string
        
    Returns:
        Dict containing user info or None if invalid
    """
    is_valid, claims, error = verify_cognito_token(token)
    
    if not is_valid:
        return None
    
    # Extract user information from claims
    user_info = {
        'user_id': claims.get('sub'),
        'email': claims.get('email', '').lower(),
        'name': claims.get('name') or claims.get('cognito:username') or claims.get('email', '').split('@')[0],
        'email_verified': claims.get('email_verified', False),
        'picture': claims.get('picture'),
        'identities': claims.get('identities'),  # For federated identity (Google, etc.)
    }
    
    # If identity is from Google, extract additional info
    if user_info.get('identities'):
        try:
            identities = json.loads(user_info['identities']) if isinstance(user_info['identities'], str) else user_info['identities']
            for identity in identities:
                if identity.get('providerName') == 'Google':
                    user_info['auth_provider'] = 'google'
                    break
        except:
            pass
    
    if not user_info.get('auth_provider'):
        user_info['auth_provider'] = 'cognito'
    
    return user_info


# ==========================================
# Flask Middleware
# ==========================================

def require_auth(f):
    """
    Decorator to require authentication for a Flask route
    
    Sets g.user with user information if authentication succeeds
    Returns 401 if authentication fails
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        
        if not auth_header:
            return jsonify({
                'success': False,
                'error': 'Authentication required'
            }), 401
        
        # Extract token from "Bearer <token>"
        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return jsonify({
                'success': False,
                'error': 'Invalid authorization header format'
            }), 401
        
        token = parts[1]
        user = extract_user_from_token(token)
        
        if not user:
            return jsonify({
                'success': False,
                'error': 'Invalid or expired token'
            }), 401
        
        # Store user info in Flask's g object
        g.user = user
        g.user_email = user.get('email')
        g.user_id = user.get('user_id')
        
        return f(*args, **kwargs)
    
    return decorated_function


def optional_auth(f):
    """
    Decorator for optional authentication
    
    Sets g.user if valid token present, otherwise leaves it as None
    Does not reject requests without authentication
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        g.user = None
        g.user_email = None
        g.user_id = None
        
        auth_header = request.headers.get('Authorization')
        
        if auth_header:
            parts = auth_header.split()
            if len(parts) == 2 and parts[0].lower() == 'bearer':
                user = extract_user_from_token(parts[1])
                if user:
                    g.user = user
                    g.user_email = user.get('email')
                    g.user_id = user.get('user_id')
        
        return f(*args, **kwargs)
    
    return decorated_function


def get_current_user() -> Optional[Dict[str, Any]]:
    """
    Get the current authenticated user from Flask's g object
    
    Returns:
        User dict or None if not authenticated
    """
    return getattr(g, 'user', None)


def get_current_user_email() -> Optional[str]:
    """
    Get the email of the current authenticated user
    
    Returns:
        Email string or None if not authenticated
    """
    return getattr(g, 'user_email', None)


# ==========================================
# Utility Functions
# ==========================================

def is_cognito_configured() -> bool:
    """Check if Cognito is properly configured"""
    return bool(COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID)


def get_auth_config() -> Dict[str, Any]:
    """Get current auth configuration (for debugging)"""
    return {
        'region': AWS_REGION,
        'user_pool_id': COGNITO_USER_POOL_ID[:10] + '...' if COGNITO_USER_POOL_ID else None,
        'client_id': COGNITO_CLIENT_ID[:10] + '...' if COGNITO_CLIENT_ID else None,
        'configured': is_cognito_configured(),
    }


