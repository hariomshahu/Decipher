"""
AWS Cognito Authentication as FastAPI Dependencies.

Ported from cognito_auth.py -- pure Python JWT verification logic kept intact,
Flask decorators replaced with FastAPI Depends() callables.
"""

import json
import os
import time
import urllib.request
from typing import Any, Optional

from fastapi import Depends, Header, HTTPException
from jose import jwt, jwk
from jose.utils import base64url_decode

from app.config import settings

_ENVIRONMENT = os.environ.get("ENVIRONMENT", "production")
_DEV_AUTH_BYPASS = (
    os.environ.get("ENABLE_DEV_AUTH_BYPASS", "false").lower() == "true"
    and _ENVIRONMENT != "production"
)

_jwks_cache: dict[str, Any] = {}
_jwks_cache_time: float = 0
JWKS_CACHE_DURATION = 3600


def _cognito_region() -> str:
    pool = settings.cognito_user_pool_id
    return pool.split("_")[0] if "_" in pool else settings.aws_region


def _jwks_url() -> str:
    return (
        f"https://cognito-idp.{_cognito_region()}.amazonaws.com/"
        f"{settings.cognito_user_pool_id}/.well-known/jwks.json"
    )


def get_jwks_keys() -> dict[str, Any]:
    global _jwks_cache, _jwks_cache_time
    now = time.time()
    if _jwks_cache and (now - _jwks_cache_time) < JWKS_CACHE_DURATION:
        return _jwks_cache
    try:
        with urllib.request.urlopen(_jwks_url(), timeout=10) as resp:
            _jwks_cache = json.loads(resp.read().decode("utf-8"))
            _jwks_cache_time = now
            return _jwks_cache
    except Exception as e:
        print(f"Error fetching JWKS keys: {e}")
        if _jwks_cache:
            return _jwks_cache
        raise


def get_signing_key(token: str) -> Optional[dict[str, Any]]:
    try:
        headers = jwt.get_unverified_headers(token)
        kid = headers.get("kid")
        if not kid:
            return None
        jwks = get_jwks_keys()
        for key in jwks.get("keys", []):
            if key.get("kid") == kid:
                return key
        return None
    except Exception as e:
        print(f"Error getting signing key: {e}")
        return None


def verify_cognito_token(token: str) -> tuple[bool, Optional[dict], Optional[str]]:
    if not token:
        return False, None, "No token provided"

    if not settings.cognito_user_pool_id:
        if _DEV_AUTH_BYPASS:
            print("WARNING: Dev auth bypass active -- returning mock user. "
                  "NEVER enable ENABLE_DEV_AUTH_BYPASS in production.")
            return True, {
                "sub": "dev-user",
                "email": "dev@example.com",
                "name": "Development User",
                "email_verified": True,
            }, None
        return False, None, "COGNITO_USER_POOL_ID is not configured"

    try:
        signing_key = get_signing_key(token)
        if not signing_key:
            return False, None, "Unable to find signing key"

        public_key = jwk.construct(signing_key)
        message, encoded_signature = token.rsplit(".", 1)
        decoded_signature = base64url_decode(encoded_signature.encode("utf-8"))
        if not public_key.verify(message.encode("utf-8"), decoded_signature):
            return False, None, "Signature verification failed"

        claims = jwt.get_unverified_claims(token)

        if time.time() > claims.get("exp", 0):
            return False, None, "Token has expired"

        token_aud = claims.get("aud") or claims.get("client_id")
        if settings.cognito_client_id and token_aud != settings.cognito_client_id:
            return False, None, "Token was not issued for this application"

        region = _cognito_region()
        expected_issuer = (
            f"https://cognito-idp.{region}.amazonaws.com/"
            f"{settings.cognito_user_pool_id}"
        )
        if claims.get("iss") != expected_issuer:
            return False, None, "Invalid token issuer"

        if claims.get("token_use") not in ("id", "access"):
            return False, None, "Invalid token use"

        return True, claims, None
    except Exception as e:
        return False, None, f"Verification error: {e}"


def extract_user_from_token(token: str) -> Optional[dict[str, Any]]:
    is_valid, claims, _ = verify_cognito_token(token)
    if not is_valid or claims is None:
        return None

    user_info: dict[str, Any] = {
        "user_id": claims.get("sub"),
        "email": (claims.get("email") or "").lower(),
        "name": (
            claims.get("name")
            or claims.get("cognito:username")
            or (claims.get("email") or "").split("@")[0]
        ),
        "email_verified": claims.get("email_verified", False),
        "picture": claims.get("picture"),
        "identities": claims.get("identities"),
    }

    if user_info.get("identities"):
        try:
            identities = (
                json.loads(user_info["identities"])
                if isinstance(user_info["identities"], str)
                else user_info["identities"]
            )
            for identity in identities:
                if identity.get("providerName") == "Google":
                    user_info["auth_provider"] = "google"
                    break
        except Exception:
            pass

    if not user_info.get("auth_provider"):
        user_info["auth_provider"] = "cognito"

    return user_info


# ---------------------------------------------------------------------------
# FastAPI Dependencies
# ---------------------------------------------------------------------------

async def optional_auth(
    authorization: Optional[str] = Header(None),
) -> Optional[dict[str, Any]]:
    """Dependency: extracts user from Bearer token if present, else None."""
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return extract_user_from_token(parts[1])


async def require_auth(
    user: Optional[dict[str, Any]] = Depends(optional_auth),
) -> dict[str, Any]:
    """Dependency: requires a valid Bearer token or returns 401."""
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user
