"""
Centralised RCOA configuration loaded from environment variables and app/.env.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# backend/app/core/config.py -> backend/app
APP_DIR = Path(__file__).resolve().parent.parent
# backend/
BACKEND_DIR = APP_DIR.parent

# Load .env (kept OUTSIDE source control) once, at import time.
load_dotenv(APP_DIR / ".env")


def _get(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.getenv(name, default)
    if required and (value is None or value == ""):
        raise RuntimeError(
            f"Required environment variable '{name}' is not set. "
            f"Copy .env.example to .env and fill it in."
        )
    return value if value is not None else ""


# --- JWT / signing ----------------------------------------------------------
# RS256: sign with the private key, verify with the public key.
JWT_ALGORITHM = "RS256"
JWT_PRIVATE_KEY_PATH = _get("JWT_PRIVATE_KEY_PATH", str(BACKEND_DIR / "keys" / "jwt_private.pem"))
JWT_PUBLIC_KEY_PATH = _get("JWT_PUBLIC_KEY_PATH", str(BACKEND_DIR / "keys" / "jwt_public.pem"))

# Issuer / audience are validated on every token so a token minted for some
# other service (or a stale token) can't be replayed here.
JWT_ISSUER = _get("JWT_ISSUER", "regalytics-auth")
JWT_AUDIENCE = _get("JWT_AUDIENCE", "regalytics-api")

# Short-lived access token + longer refresh token (see security.py).
ACCESS_TOKEN_EXPIRE_MINUTES = int(_get("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_MINUTES = int(_get("REFRESH_TOKEN_EXPIRE_MINUTES", "720"))  # 12h

# --- CORS -------------------------------------------------------------------
# Comma-separated allow-list. NEVER use "*" together with credentials.
_origins = _get(
    "CORS_ALLOW_ORIGINS",
    "http://127.0.0.1:8080,http://127.0.0.1:8081,http://127.0.0.1:8082,http://localhost:8080,http://localhost:8081,http://localhost:8082",
)
CORS_ALLOW_ORIGINS = [o.strip() for o in _origins.split(",") if o.strip()]


# --- Rate limiting / lockout ------------------------------------------------
LOGIN_RATE_MAX_ATTEMPTS = int(_get("LOGIN_RATE_MAX_ATTEMPTS", "5"))
LOGIN_RATE_WINDOW_SECONDS = int(_get("LOGIN_RATE_WINDOW_SECONDS", "60"))
LOGIN_LOCKOUT_SECONDS = int(_get("LOGIN_LOCKOUT_SECONDS", "900"))  # 15 min

# --- LDAP authentication -----------------------------------------------------
LDAP_HOST = _get("LDAP_HOST", "")
LDAP_DOMAIN = _get("LDAP_DOMAIN", "pkubl")
LDAP_CONNECT_TIMEOUT_SECONDS = float(_get("LDAP_CONNECT_TIMEOUT_SECONDS", "5"))
LDAP_RECEIVE_TIMEOUT_SECONDS = float(_get("LDAP_RECEIVE_TIMEOUT_SECONDS", "10"))
LDAP_AUTH_TIMEOUT_SECONDS = float(_get("LDAP_AUTH_TIMEOUT_SECONDS", "15"))
LDAP_MAX_CONCURRENT = int(_get("LDAP_MAX_CONCURRENT", "8"))
LDAP_QUEUE_TIMEOUT_SECONDS = float(_get("LDAP_QUEUE_TIMEOUT_SECONDS", "2"))

# --- Teradata ---------------------------------------------------------------
# TERADATA_REGA_* is the RCOA connection configuration.
TERADATA_REGA_HOST = _get("TERADATA_REGA_HOST", "")
TERADATA_REGA_USER = _get("TERADATA_REGA_USER", "")
TERADATA_REGA_PASSWORD = _get("TERADATA_REGA_PASSWORD", "")
TERADATA_REGA_DATABASE = _get("TERADATA_REGA_DATABASE", "")
TERADATA_REGA_LOGMECH = _get("TERADATA_REGA_LOGMECH", "TD2")

# Aliases used by the connection pool and retry helpers.
TERADATA_HOST = TERADATA_REGA_HOST
TERADATA_USER = TERADATA_REGA_USER
TERADATA_PASSWORD = TERADATA_REGA_PASSWORD
TERADATA_DATABASE = TERADATA_REGA_DATABASE
TERADATA_LOGMECH = TERADATA_REGA_LOGMECH
TERADATA_POOL_SIZE = int(_get("TERADATA_POOL_SIZE", "10"))
TERADATA_POOL_MAX_OVERFLOW = int(_get("TERADATA_POOL_MAX_OVERFLOW", "20"))
TERADATA_POOL_TIMEOUT_SECONDS = int(_get("TERADATA_POOL_TIMEOUT_SECONDS", "3600"))
TERADATA_POOL_RECYCLE_SECONDS = int(_get("TERADATA_POOL_RECYCLE_SECONDS", "3600"))
TERADATA_POOL_PRE_PING = _get("TERADATA_POOL_PRE_PING", "true").lower() == "true"
TERADATA_CONNECT_TIMEOUT_MS = int(_get("TERADATA_CONNECT_TIMEOUT_MS", "60000"))
TERADATA_LOGON_TIMEOUT_SECONDS = int(_get("TERADATA_LOGON_TIMEOUT_SECONDS", "120"))
TERADATA_CONNECTION_MAX_WAIT_SECONDS = int(_get("TERADATA_CONNECTION_MAX_WAIT_SECONDS", "3600"))
TERADATA_CONNECTION_RETRY_DELAY_SECONDS = float(
    _get("TERADATA_CONNECTION_RETRY_DELAY_SECONDS", "5")
)
TERADATA_CONNECTION_MAX_ATTEMPTS = max(
    1,
    int(_get("TERADATA_CONNECTION_MAX_ATTEMPTS", "30")),
)

# --- Misc -------------------------------------------------------------------
# Toggle HSTS only when the app is actually served over HTTPS at the edge.
ENABLE_HSTS = _get("ENABLE_HSTS", "true").lower() == "true"

# Server-side operational logs. Relative paths are resolved from the backend
# directory so the location is stable regardless of the process working dir.
# terminal_logging.py creates users/<user>/<component>/*.txt below this root.
LOG_ROOT = Path(_get("LOG_ROOT", str(BACKEND_DIR / "terminal_logs")))
if not LOG_ROOT.is_absolute():
    LOG_ROOT = BACKEND_DIR / LOG_ROOT

# RCOA connection-pool aliases.
TD_HOST = TERADATA_HOST
TD_USER = TERADATA_USER
TD_PASSWORD = TERADATA_PASSWORD
TD_DATABASE = TERADATA_DATABASE
TD_LOGMECH = TERADATA_LOGMECH
TD_POOL_SIZE = TERADATA_POOL_SIZE
TD_POOL_MAX_OVERFLOW = TERADATA_POOL_MAX_OVERFLOW
TD_POOL_TIMEOUT_SECONDS = TERADATA_POOL_TIMEOUT_SECONDS
TD_POOL_RECYCLE_SECONDS = TERADATA_POOL_RECYCLE_SECONDS
TD_POOL_PRE_PING = TERADATA_POOL_PRE_PING
