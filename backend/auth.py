"""Sign-in (Google or email + password) and login sessions.

Flow (Google Identity Services, OAuth 2.0 authorization-code flow in a popup):
1. The login page asks Google for a one-time code with prompt="select_account",
   so Google always shows its account chooser.
2. The browser POSTs that code to /api/auth/google.
3. This module swaps the code for an ID token at Google's token endpoint,
   verifies the token's signature, audience, issuer and expiry with google-auth,
   and stores/updates the user (keyed by Google's stable "sub" id).
4. A random session token is put in an HttpOnly cookie. Only its SHA-256 hash is
   stored in SQLite, so a copied database file cannot be used to log in.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
# google-auth and requests are imported only when Google sign-in is used, so the app still
# starts (with email sign-in) if they are missing from an older virtual environment.

from . import database
from .config import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, SESSION_DAYS

COOKIE = "risksight_session"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def configured() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


def verify_id_token(token: str) -> dict:
    """Check Google's signature, audience (our client id), issuer and expiry. Returns the profile."""
    try:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token as google_id_token
    except ImportError:
        raise HTTPException(503, "Google sign-in needs the google-auth package: run  pip install -r requirements.txt")
    try:
        info = google_id_token.verify_oauth2_token(token, google_requests.Request(), GOOGLE_CLIENT_ID, clock_skew_in_seconds=10)
    except ValueError as exc:
        raise HTTPException(401, f"Google sign-in could not be verified: {exc}")
    if not info.get("email_verified"):
        raise HTTPException(401, "Your Google email address is not verified.")
    return {"sub": info["sub"], "email": info.get("email", ""), "name": info.get("name") or info.get("email", ""),
            "picture": info.get("picture", "")}


def exchange_code(code: str) -> dict:
    """Swap the one-time code from the popup for tokens, then verify the ID token."""
    if not configured():
        raise HTTPException(503, "Google Sign-In is not set up. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env.")
    import requests
    try:
        r = requests.post(TOKEN_URL, timeout=15, data={
            "code": code, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": "postmessage", "grant_type": "authorization_code"})
    except requests.RequestException:
        raise HTTPException(502, "Could not reach Google to finish signing in. Check your internet connection.")
    if r.status_code != 200 or "id_token" not in r.json():
        raise HTTPException(401, "Google rejected the sign-in. Please try again.")
    return verify_id_token(r.json()["id_token"])


# ---------- email + password ----------
# Passwords are hashed with scrypt (memory-hard, in Python's standard library) and a random
# 16-byte salt per password. Only "scrypt$N$r$p$salt$hash" is stored, never the password.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MIN_PASSWORD = 8


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), h)


_DUMMY_HASH = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    return _DUMMY_HASH


def normalise_email(email: str) -> str:
    email = (email or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise HTTPException(422, "Please enter a valid email address.")
    return email


def check_new_password(password: str, email: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise HTTPException(422, f"Use at least {MIN_PASSWORD} characters for your password.")
    if len(password) > 128:
        raise HTTPException(422, "Passwords can be at most 128 characters.")
    if password.lower() == email or len(set(password)) < 4:
        raise HTTPException(422, "That password is too easy to guess. Try a longer, less predictable one.")


def sign_up(name: str, email: str, password: str) -> dict:
    """Create an email + password account. Returns the profile for database.upsert_user."""
    email = normalise_email(email)
    check_new_password(password, email)
    with database.db() as conn:
        if conn.execute("SELECT 1 FROM password_logins WHERE email=?", (email,)).fetchone():
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        if conn.execute("SELECT 1 FROM users WHERE lower(email)=? AND id NOT LIKE 'pw:%'", (email,)).fetchone():
            raise HTTPException(409, "This email already signs in with Google. Use Continue with Google.")
    profile = {"sub": "pw:" + secrets.token_hex(12), "email": email, "name": name.strip() or email.split("@")[0], "picture": ""}
    pw_hash = hash_password(password)
    user = database.upsert_user(profile)
    with database.db() as conn:
        conn.execute("INSERT INTO password_logins (email, user_id, password_hash, created_at) VALUES (?, ?, ?, ?)",
                     (email, user["id"], pw_hash, database.now_iso()))
    return user


def sign_in(email: str, password: str) -> dict:
    """Check email + password. The same message for a wrong email or a wrong password."""
    email = (email or "").strip().lower()
    with database.db() as conn:
        row = conn.execute("SELECT * FROM password_logins WHERE email=?", (email,)).fetchone()
    ok = check_password(password, row["password_hash"] if row else _dummy_hash())   # same work either way
    if not row or not ok:
        raise HTTPException(401, "Email or password is incorrect.")
    with database.db() as conn:
        conn.execute("UPDATE users SET last_login=? WHERE id=?", (database.now_iso(), row["user_id"]))
        return dict(conn.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone())


# ---------- sessions ----------

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with database.db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_hash(token), user_id, now.isoformat(), (now + timedelta(days=SESSION_DAYS)).isoformat()))
    return token


def user_from_request(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with database.db() as conn:
        row = conn.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                           "WHERE s.token_hash=? AND s.expires_at > ?", (_hash(token), database.now_iso())).fetchone()
    return dict(row) if row else None


def end_session(request: Request) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        with database.db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))


def public_user(u: dict) -> dict:
    return {**{k: u.get(k) for k in ("id", "email", "name", "picture")},
            "provider": "email" if str(u.get("id", "")).startswith("pw:") else "google"}
