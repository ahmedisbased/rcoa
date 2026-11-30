"""
Authentication & authorization service.

Security fixes applied (see remediation document for full rationale):
  - JWT now uses RS256 (private-key sign / public-key verify) via app.core.security,
    instead of HS256 with a hardcoded, log-printed secret. Forged/altered tokens
    are rejected because the attacker does not hold the private key.
  - AUTHENTICATION happens BEFORE AUTHORIZATION, and every authentication failure
    returns an identical generic 401. This removes the username-enumeration
    oracle (previously: unknown user -> 403 "Not authorized", known user/bad
    password -> 401 "Invalid credentials").
  - Tokens are short-lived; logout/refresh and server-side revocation live in
    app.core.security.
  - All print() calls that leaked the secret key / tokens have been removed.
"""
import json
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import ldap3
from ldap3.core.exceptions import LDAPException
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core import config as app_config
from app.core import security
from app.core.terminal_logging import bind_authenticated_user

security_scheme = HTTPBearer(auto_error=True)
logger = logging.getLogger(__name__)

# ldap3 is synchronous. Keep its network calls out of the event loop and out
# of the executor used by database work, while bounding concurrent LDAP binds.
_LDAP_EXECUTOR = ThreadPoolExecutor(
    max_workers=max(1, app_config.LDAP_MAX_CONCURRENT),
    thread_name_prefix="ldap-auth",
)
_AUTH_FILE_EXECUTOR = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="auth-file",
)
_LDAP_SLOTS = asyncio.Semaphore(max(1, app_config.LDAP_MAX_CONCURRENT))

BASE_DIR = Path(__file__).resolve().parent.parent
PERMISSIONS_FILE = BASE_DIR / "services" / "user_permissions.json"

# Identical credentials error for every auth failure (no enumeration oracle).
_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid username or password",
    headers={"WWW-Authenticate": "Bearer"},
)

USER_PERMISSIONS: dict = {}
_LAST_MTIME = None


# ---------------------------------------------------------------------------
# Permission catalogue loading (unchanged behaviour, just tidied)
# ---------------------------------------------------------------------------
def _load_permissions() -> None:
    global USER_PERMISSIONS
    with open(PERMISSIONS_FILE, "r", encoding="utf-8") as f:
        USER_PERMISSIONS = json.load(f)


def ensure_permissions_loaded() -> None:
    global _LAST_MTIME
    try:
        mtime = PERMISSIONS_FILE.stat().st_mtime
    except FileNotFoundError as exc:
        raise RuntimeError("Permissions file not found") from exc
    if _LAST_MTIME is None or mtime != _LAST_MTIME:
        _load_permissions()
        _LAST_MTIME = mtime


def _normalize_username(user_name: str) -> str:
    """Normalize directory identities to the usernames in the permission file."""
    if "\\" in user_name:
        user_name = user_name.split("\\")[-1]
    return user_name


def get_user_permissions(user_name: str):
    ensure_permissions_loaded()
    record = USER_PERMISSIONS.get(_normalize_username(user_name), {})
    values = list(record.values())
    permissions = values[0] if values else []
    return [permission for permission in permissions if permission in {"RCOA", "ROCA"}]


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
def _ldap_login(username: str, password: str) -> bool:
    """Real authentication against the corporate LDAP/AD server."""
    if not app_config.LDAP_HOST:
        return False

    try:
        server = ldap3.Server(
            app_config.LDAP_HOST,
            get_info=ldap3.NONE,
            connect_timeout=app_config.LDAP_CONNECT_TIMEOUT_SECONDS,
        )
        with ldap3.Connection(
            server,
            user=username,
            password=password,
            auto_referrals=False,
            receive_timeout=app_config.LDAP_RECEIVE_TIMEOUT_SECONDS,
        ) as conn:
            return bool(conn.bound)
    except (LDAPException, OSError, TimeoutError) as exc:
        logger.warning("LDAP authentication failed: %s", type(exc).__name__)
        return False


async def _run_ldap_login(username: str, password: str) -> bool:
    """Run the synchronous LDAP client without blocking the event loop."""
    try:
        await asyncio.wait_for(
            _LDAP_SLOTS.acquire(),
            timeout=app_config.LDAP_QUEUE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is busy. Try again shortly.",
        ) from exc

    loop = asyncio.get_running_loop()
    try:
        auth_context = copy_context()
        ldap_future = loop.run_in_executor(
            _LDAP_EXECUTOR,
            auth_context.run,
            _authenticate,
            username,
            password,
        )
    except BaseException:
        _LDAP_SLOTS.release()
        raise

    slot_released = False

    def release_slot(_future) -> None:
        nonlocal slot_released
        if not slot_released:
            slot_released = True
            _LDAP_SLOTS.release()

    # A timeout/cancellation must not release the slot while the synchronous
    # LDAP operation is still using its executor worker.
    ldap_future.add_done_callback(release_slot)
    try:
        return await asyncio.wait_for(
            asyncio.shield(ldap_future),
            timeout=app_config.LDAP_AUTH_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as exc:
        logger.warning("LDAP authentication timed out")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service timed out. Try again shortly.",
        ) from exc


def close_auth_executor() -> None:
    """Stop accepting authentication work during application shutdown."""
    _LDAP_EXECUTOR.shutdown(wait=False, cancel_futures=True)
    _AUTH_FILE_EXECUTOR.shutdown(wait=False, cancel_futures=True)


def _authenticate(employee_id: str, password: str) -> bool:
    """Verify the user's credentials against the configured directory."""
    return _ldap_login(employee_id, password)


async def authenticate_and_authorize_user(employee_id: str, password: str) -> dict:
    """
    Step 1: AUTHENTICATE. On failure -> generic 401 (no info about why).
    Step 2: AUTHORIZE (permissions). Only reachable once authenticated, so a
            403 here can no longer be used to enumerate valid usernames.
    Step 3: Issue short-lived access + refresh tokens.
    """
    employee_id = _normalize_username(employee_id)
    domain_id = f"{app_config.LDAP_DOMAIN}\\{employee_id}" if app_config.LDAP_DOMAIN else employee_id
    # Step 1 - authentication
    

    if not await _run_ldap_login(domain_id, password):
        raise _INVALID_CREDENTIALS
    # Step 2 - authorization
    # Permission loading is local file I/O. Keep it out of both the event loop
    # and the LDAP executor so a slow read cannot delay another LDAP bind or
    # make login depend on the report workers' default executor.
    loop = asyncio.get_running_loop()
    permissions = await loop.run_in_executor(
        _AUTH_FILE_EXECUTOR,
        get_user_permissions,
        employee_id,
    )
    if not permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    # Step 3 - tokens
    session_id = uuid4().hex
    session_started_at = datetime.now(timezone.utc).isoformat()
    access_token = security.create_access_token(
        domain_id,
        session_id=session_id,
        session_started_at=session_started_at,
    )
    refresh_token = security.create_refresh_token(
        domain_id,
        session_id=session_id,
        session_started_at=session_started_at,
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "permissions": permissions,
    }


# ---------------------------------------------------------------------------
# Token handling for protected routes
# ---------------------------------------------------------------------------
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
) -> dict:
    """Validate the bearer token and bind its identity to the request context.

    This dependency must remain asynchronous because ``bind_authenticated_user``
    updates a ``ContextVar`` used by the request-aware log handlers. FastAPI runs
    synchronous dependencies in a worker thread, and a context update made there
    would not be visible to the request or its report-generation workers.
    """
    try:
        payload = security.decode_token(credentials.credentials, expected_type="access")
    except security.TokenError:
        raise _INVALID_CREDENTIALS

    user_id = payload.get("sub")
    user = await asyncio.to_thread(
        get_user,
        user_id,
    )  # confirms the subject still exists / is permitted
    bind_authenticated_user(user, payload)
    return {"user": user, "token_data": payload}


def get_user(user_name: str) -> str:
    ensure_permissions_loaded()
    normalized = _normalize_username(user_name or "")
    if not get_user_permissions(normalized):
        raise _INVALID_CREDENTIALS
    return normalized


def logout(access_token: str, refresh_token: str | None = None) -> None:
    """Revoke the presented tokens server-side (by jti)."""
    for token, ttype in ((access_token, "access"), (refresh_token, "refresh")):
        if not token:
            continue
        try:
            payload = security.decode_token(token, expected_type=ttype)
            security.revoke(payload.get("jti"))
        except security.TokenError:
            # Already invalid/expired -> nothing to revoke.
            pass


def refresh_access_token(refresh_token: str) -> dict:
    """Exchange a valid refresh token for a new access token."""
    try:
        payload = security.decode_token(refresh_token, expected_type="refresh")
    except security.TokenError:
        raise _INVALID_CREDENTIALS
    subject = payload.get("sub")
    get_user(subject)  # ensure the user is still valid/permitted
    session_id = payload.get("sid") or payload.get("jti")
    session_started_at = payload.get("session_started_at")
    if not session_started_at and payload.get("iat"):
        session_started_at = datetime.fromtimestamp(
            payload["iat"],
            tz=timezone.utc,
        ).isoformat()
    return {
        "access_token": security.create_access_token(
            subject,
            session_id=session_id,
            session_started_at=session_started_at,
        )
    }
