"""
Authentication API - Google Sign-in and Email/Password Authentication
"""

import os
import json
import uuid
import bcrypt
import jwt
from datetime import datetime, timedelta
from functools import wraps
from flask import Blueprint, request, jsonify, g
import boto3
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

# ==========================================
# Configuration
# ==========================================

auth_bp = Blueprint('auth', __name__)

# JWT Configuration
JWT_SECRET = os.environ.get('JWT_SECRET', 'your-secret-key-change-in-production-' + str(uuid.uuid4()))
JWT_ALGORITHM = 'HS256'
JWT_EXPIRATION_HOURS = 24 * 7  # 7 days

# Google OAuth Configuration
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')

# S3 Configuration for user storage
S3_BUCKET = os.environ.get('S3_BUCKET', 'decipher-rag-documents')
USERS_PREFIX = 'auth/users'

# Initialize S3
s3_client = boto3.client('s3', region_name=os.environ.get('AWS_REGION', 'us-east-1'))

# ==========================================
# User Storage Functions (S3-based)
# ==========================================

def get_user_by_email(email: str) -> dict:
    """Get user data by email"""
    try:
        key = f"{USERS_PREFIX}/{email.lower()}.json"
        response = s3_client.get_object(Bucket=S3_BUCKET, Key=key)
        return json.loads(response['Body'].read().decode('utf-8'))
    except s3_client.exceptions.NoSuchKey:
        return None
    except Exception as e:
        print(f"Error getting user: {e}")
        return None


def save_user(user_data: dict) -> bool:
    """Save user data to S3"""
    try:
        email = user_data.get('email', '').lower()
        if not email:
            return False
        
        key = f"{USERS_PREFIX}/{email}.json"
        s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(user_data, default=str),
            ContentType='application/json'
        )
        return True
    except Exception as e:
        print(f"Error saving user: {e}")
        return False


def create_user(email: str, name: str, password_hash: str = None, auth_provider: str = 'email', picture: str = None) -> dict:
    """Create a new user"""
    user = {
        'user_id': str(uuid.uuid4()),
        'email': email.lower(),
        'name': name,
        'password_hash': password_hash,
        'auth_provider': auth_provider,  # 'email' or 'google'
        'picture': picture,
        'created_at': datetime.utcnow().isoformat(),
        'last_login': datetime.utcnow().isoformat()
    }
    
    if save_user(user):
        return user
    return None


# ==========================================
# JWT Token Functions
# ==========================================

def generate_token(user: dict) -> str:
    """Generate JWT token for user"""
    payload = {
        'user_id': user['user_id'],
        'email': user['email'],
        'name': user.get('name', ''),
        'picture': user.get('picture', ''),
        'exp': datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS),
        'iat': datetime.utcnow()
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> dict:
    """Verify JWT token and return payload"""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


# ==========================================
# Authentication Middleware
# ==========================================

def require_auth(f):
    """Decorator to require authentication"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        
        if not auth_header:
            return jsonify({'success': False, 'error': 'No authorization header'}), 401
        
        # Extract token from "Bearer <token>"
        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return jsonify({'success': False, 'error': 'Invalid authorization header format'}), 401
        
        token = parts[1]
        payload = verify_token(token)
        
        if not payload:
            return jsonify({'success': False, 'error': 'Invalid or expired token'}), 401
        
        # Store user info in Flask's g object for access in route handlers
        g.user = payload
        g.user_email = payload.get('email')
        g.user_id = payload.get('user_id')
        
        return f(*args, **kwargs)
    
    return decorated_function


def optional_auth(f):
    """Decorator for optional authentication - sets g.user if valid token present"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        
        if auth_header:
            parts = auth_header.split()
            if len(parts) == 2 and parts[0].lower() == 'bearer':
                payload = verify_token(parts[1])
                if payload:
                    g.user = payload
                    g.user_email = payload.get('email')
                    g.user_id = payload.get('user_id')
        
        return f(*args, **kwargs)
    
    return decorated_function


# ==========================================
# API Endpoints
# ==========================================

@auth_bp.route('/api/auth/google', methods=['POST'])
def google_signin():
    """Handle Google Sign-in"""
    try:
        data = request.get_json()
        credential = data.get('credential')
        
        if not credential:
            return jsonify({'success': False, 'error': 'No credential provided'}), 400
        
        # Verify the Google token
        try:
            idinfo = id_token.verify_oauth2_token(
                credential, 
                google_requests.Request(), 
                GOOGLE_CLIENT_ID
            )
            
            # Token is valid, extract user info
            email = idinfo.get('email')
            name = idinfo.get('name', email.split('@')[0])
            picture = idinfo.get('picture', '')
            
            if not email:
                return jsonify({'success': False, 'error': 'Email not found in Google token'}), 400
            
        except ValueError as e:
            # Invalid token
            print(f"Google token verification failed: {e}")
            return jsonify({'success': False, 'error': 'Invalid Google token'}), 401
        
        # Check if user exists
        user = get_user_by_email(email)
        
        if user:
            # Update last login and picture
            user['last_login'] = datetime.utcnow().isoformat()
            user['picture'] = picture or user.get('picture')
            user['name'] = name or user.get('name')
            save_user(user)
        else:
            # Create new user
            user = create_user(
                email=email,
                name=name,
                auth_provider='google',
                picture=picture
            )
            
            if not user:
                return jsonify({'success': False, 'error': 'Failed to create user'}), 500
        
        # Generate JWT token
        token = generate_token(user)
        
        return jsonify({
            'success': True,
            'token': token,
            'user': {
                'user_id': user['user_id'],
                'email': user['email'],
                'name': user['name'],
                'picture': user.get('picture', '')
            }
        })
        
    except Exception as e:
        print(f"Google sign-in error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@auth_bp.route('/api/auth/signup', methods=['POST'])
def email_signup():
    """Handle email/password signup"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        name = data.get('name', '').strip()
        
        # Validation
        if not email or not password:
            return jsonify({'success': False, 'error': 'Email and password are required'}), 400
        
        if len(password) < 8:
            return jsonify({'success': False, 'error': 'Password must be at least 8 characters'}), 400
        
        if not name:
            name = email.split('@')[0]
        
        # Check if user already exists
        existing_user = get_user_by_email(email)
        if existing_user:
            return jsonify({'success': False, 'error': 'An account with this email already exists'}), 409
        
        # Hash password
        password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Create user
        user = create_user(
            email=email,
            name=name,
            password_hash=password_hash,
            auth_provider='email'
        )
        
        if not user:
            return jsonify({'success': False, 'error': 'Failed to create user'}), 500
        
        # Generate JWT token
        token = generate_token(user)
        
        return jsonify({
            'success': True,
            'token': token,
            'user': {
                'user_id': user['user_id'],
                'email': user['email'],
                'name': user['name'],
                'picture': ''
            }
        })
        
    except Exception as e:
        print(f"Signup error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@auth_bp.route('/api/auth/login', methods=['POST'])
def email_login():
    """Handle email/password login"""
    try:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        if not email or not password:
            return jsonify({'success': False, 'error': 'Email and password are required'}), 400
        
        # Get user
        user = get_user_by_email(email)
        
        if not user:
            return jsonify({'success': False, 'error': 'Invalid email or password'}), 401
        
        # Check if user signed up with Google
        if user.get('auth_provider') == 'google' and not user.get('password_hash'):
            return jsonify({
                'success': False, 
                'error': 'This account uses Google Sign-in. Please sign in with Google.'
            }), 401
        
        # Verify password
        if not user.get('password_hash'):
            return jsonify({'success': False, 'error': 'Invalid email or password'}), 401
        
        if not bcrypt.checkpw(password.encode('utf-8'), user['password_hash'].encode('utf-8')):
            return jsonify({'success': False, 'error': 'Invalid email or password'}), 401
        
        # Update last login
        user['last_login'] = datetime.utcnow().isoformat()
        save_user(user)
        
        # Generate JWT token
        token = generate_token(user)
        
        return jsonify({
            'success': True,
            'token': token,
            'user': {
                'user_id': user['user_id'],
                'email': user['email'],
                'name': user['name'],
                'picture': user.get('picture', '')
            }
        })
        
    except Exception as e:
        print(f"Login error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@auth_bp.route('/api/auth/me', methods=['GET'])
@require_auth
def get_current_user():
    """Get current authenticated user"""
    return jsonify({
        'success': True,
        'user': {
            'user_id': g.user.get('user_id'),
            'email': g.user.get('email'),
            'name': g.user.get('name'),
            'picture': g.user.get('picture', '')
        }
    })


@auth_bp.route('/api/auth/verify', methods=['GET'])
def verify_auth():
    """Verify if token is valid"""
    auth_header = request.headers.get('Authorization')
    
    if not auth_header:
        return jsonify({'valid': False}), 200
    
    parts = auth_header.split()
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        return jsonify({'valid': False}), 200
    
    payload = verify_token(parts[1])
    
    if payload:
        return jsonify({
            'valid': True,
            'user': {
                'user_id': payload.get('user_id'),
                'email': payload.get('email'),
                'name': payload.get('name'),
                'picture': payload.get('picture', '')
            }
        })
    
    return jsonify({'valid': False}), 200
