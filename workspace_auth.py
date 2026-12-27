"""Stateless workspace sessions; no credentials or session tokens stored in CSV or logs."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

COOKIE_NAME = "feedback_session"
SESSION_SECONDS = 8 * 3600
_attempts = {}
_lock = threading.Lock()


def accounts():
    result = {}
    code = os.getenv("CLAUDE_DEMO_ACCESS_CODE", "")
    if 24 <= len(code) <= 256 and code.strip() == code:
        result["workspace"] = code
    try:
        extra = json.loads(os.getenv("FEEDBACK_ACCOUNTS", "{}"))
        if isinstance(extra, dict):
            for name, password in extra.items():
                if (isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", name)
                        and name != "workspace" and isinstance(password, str)
                        and 24 <= len(password) <= 256 and password.strip() == password):
                    result[name] = password
    except (ValueError, TypeError):
        pass
    return result


def signing_key():
    secret = os.getenv("FEEDBACK_SESSION_SECRET", "")
    if len(secret) >= 32:
        return hashlib.sha256(secret.encode()).digest()
    # Deterministic key for serverless instances, rotated when configured access codes change.
    values = accounts()
    if not values:
        return None
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).digest()


def authenticate(username, code):
    expected = accounts().get(username)
    return bool(expected and isinstance(code, str) and secrets.compare_digest(code.encode(), expected.encode()))


def allow_login_attempt(client):
    now = time.monotonic()
    key = hashlib.sha256(client.encode()).hexdigest()
    with _lock:
        for item in list(_attempts):
            if _attempts[item][0] + 60 < now:
                del _attempts[item]
        if len(_attempts) > 2048 and key not in _attempts:
            return False
        start, count = _attempts.get(key, (now, 0))
        if count >= 10:
            return False
        _attempts[key] = (start, count + 1)
    return True


def issue_session(username):
    key = signing_key()
    if not key or username not in accounts():
        raise ValueError("Workspace unavailable.")
    content = json.dumps({"sub": username, "exp": int(time.time()) + SESSION_SECONDS,
                          "nonce": secrets.token_hex(12)}, separators=(",", ":")).encode()
    payload = base64.urlsafe_b64encode(content).decode().rstrip("=")
    return payload + "." + hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def verify_session(token):
    key = signing_key()
    if not key or not token or len(token) > 1024:
        return None
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
        if not secrets.compare_digest(signature, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] <= time.time() or data["sub"] not in accounts():
            return None
        return data["sub"]
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None
