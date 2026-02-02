from functools import wraps
from typing import Iterable, Optional
import json
from flask import request, jsonify
from google.api_core.exceptions import NotFound
from firebase_admin import auth as fb_auth, initialize_app
from utils import generate_signature
from models import model_registry

def session_info():
    session_info = {}
    session = request.headers.get('X-Session-Info', False)
    if session:
        session_info = json.loads(session)
    return session_info


# ===== Helpers chung =====
def _error(status: int, code: str, message: str):
    resp = jsonify({"ok": False, "error": {"code": code, "message": message}})
    resp.status_code = status
    return resp


# ====== 2) Verify HMAC-SHA256 Signature ======
def verify_hmac_signature() -> Optional[dict]:
    try:
        session = session_info()
        signature = session.get('signature')
        del session['signature']
        system_config = model_registry.Configuration.collection.filter().get()
        new_signature = generate_signature(session, system_config.zalo_secret_key)
        if new_signature == signature:
            return True
    except:
        return False
    return False


# ====== 3) Verify Firebase ID Token ======
def verify_firebase_token() -> Optional[dict]:
    """
    Verify Firebase ID token from X-Firebase-Token header.

    Returns:
        dict: Decoded Firebase token with user info if valid
        False: If token is invalid, expired, or missing
    """
    try:
        token = request.headers.get('X-Firebase-Token', False)
        if not token:
            return False

        # Verify token using Firebase Admin SDK
        decoded_token = fb_auth.verify_id_token(token.strip())

        # Extract user info
        return {
            'uid': decoded_token.get('uid'),
            'email': decoded_token.get('email'),
            'phone_number': decoded_token.get('phone_number'),
            'email_verified': decoded_token.get('email_verified', False)
        }

    except Exception as e:
        # Handle all Firebase exceptions (InvalidIdToken, ExpiredIdToken, etc.)
        return False


# ===== Decorator chính =====
def require_auth():
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if verify_hmac_signature():
                return f(*args, **kwargs)
            return _error(401, "UNAUTHORIZED", "Auth failed")
        return wrapper
    return deco