"""Request-aware application logging with pathlib-backed text files.

The backend serves multiple users concurrently, so a process-wide file per
component is not sufficient: records from different requests would be mixed
together.  A context variable identifies the authenticated session and the
current request, while the handlers select the correct file for each record.
Important events are stored under ``terminal_logs/users/<user>/<component>``;
debug/data-dump messages stay on the console and are not persisted.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from datetime import datetime
import logging
from pathlib import Path
import re
import sys
from threading import RLock
from typing import Any
from uuid import uuid4

from app.core import config as app_config


BACKEND_DIR = Path(__file__).resolve().parents[2]
TERMINAL_LOG_DIR = Path(app_config.LOG_ROOT)
USERS_LOG_DIR = TERMINAL_LOG_DIR / "users"
_PROCESS_STARTED = datetime.now().astimezone()
_SYSTEM_DIR = TERMINAL_LOG_DIR / (
    f"system/process_{_PROCESS_STARTED.strftime('%Y%m%d_%H%M%S_%f')}"
)

_COMPONENT_PREFIXES = {
    "AUTH": (
        "app.routes.auth",
        "app.services.auth",
    ),
    "RCOA": (
        "app.routes.rcoa",
        "app.services.rcoa",
        "app.db.db",
    ),
}

# Component names are deliberately mapped to lower-case directory names so
# the resulting layout is predictable on both Windows and Linux:
# terminal_logs/users/<user>/rcoa and terminal_logs/users/<user>/auth.
_COMPONENT_DIRECTORY_NAMES = {
    "APP": "app",
    "AUTH": "auth",
    "RCOA": "rcoa",
}

_COMPONENT_PATHS = {
    "AUTH": frozenset({"/login", "/refresh", "/logout", "/me"}),
    "RCOA": frozenset(
        {
            "/rcoa-metadata",
            "/start-reporting",
            "/end-reporting",
            "/generate-rcoa-report",
            "/update-gl-sl-mapping",
            "/view-gl-sl-mapping",
            "/view-term-deposits",
            "/update-term-deposits",
            "/view-loan-type",
            "/update-loan-type",
            "/view-sl-rcoa",
            "/update-sl-rcoa",
            "/view-tfcs-sukus",
            "/update-tfcs-sukus",
            "/view-rcoa-manual-data",
            "/update-rcoa-manual-data",
            "/view-adjustments-format",
            "/update-adjustments-format",
            "/insert-adjustments-format",
            "/insert-rcoa-manual-data",
            "/insert-tfcs-sukus",
            "/batch-update-rcoa",
            "/batch-update-rcoa-all",
        }
    ),
}

_SENSITIVE_PATTERNS = (
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|access_token|refresh_token|authorization)"
            r"\s*[=:]\s*[^,\s;]+"
        ),
        r"\1=<redacted>",
    ),
    (
        re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~-]+"),
        "Bearer <redacted>",
    ),
)

_FILE_LOCK = RLock()
_CONFIG_LOCK = RLock()
_configured_paths: dict[str, Path] | None = None


@dataclass(frozen=True)
class LogContext:
    username: str
    session_id: str
    session_started_at: str
    request_id: str
    request_started_at: str
    endpoint: str
    component: str
    outcome_reason: str | None = None
    request_state: Any | None = None


_LOG_CONTEXT: ContextVar[LogContext | None] = ContextVar(
    "regalytics_log_context",
    default=None,
)


def _set_log_context(context: LogContext) -> Token[LogContext | None]:
    token = _LOG_CONTEXT.set(context)
    if context.request_state is not None:
        setattr(context.request_state, "_regalytics_log_context", context)
    return token


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _safe_path_value(value: object, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
    return (text[:96] or fallback).strip("._") or fallback


def _folder_timestamp(value: str | None) -> str:
    try:
        parsed = datetime.fromisoformat(value or "")
    except ValueError:
        parsed = datetime.now().astimezone()
    return parsed.astimezone().strftime("%Y%m%d_%H%M%S_%f")


def _normalize_username(value: object) -> str:
    username = str(value or "").strip()
    if "\\" in username:
        username = username.rsplit("\\", 1)[-1]
    return _safe_path_value(username, "anonymous")


def component_for_path(path: str) -> str:
    """Return the report component associated with a request path."""
    for component, paths in _COMPONENT_PATHS.items():
        if path in paths:
            return component
    return "APP"


def normalize_request_id(value: object) -> str:
    candidate = str(value or "").strip()
    if re.fullmatch(r"[A-Za-z0-9._-]{1,96}", candidate):
        return candidate
    return uuid4().hex


def begin_request_context(
    request_id: str,
    endpoint: str,
    component: str,
) -> Token[LogContext | None]:
    """Bind an anonymous request context before FastAPI resolves dependencies."""
    started_at = _now_iso()
    context = LogContext(
        username="anonymous",
        session_id="anonymous",
        session_started_at=started_at,
        request_id=normalize_request_id(request_id),
        request_started_at=started_at,
        endpoint=endpoint,
        component=component,
    )
    return _LOG_CONTEXT.set(context)


def reset_request_context(token: Token[LogContext | None]) -> None:
    _LOG_CONTEXT.reset(token)


def bind_request_state(state: Any) -> None:
    """Keep downstream ContextVar updates visible to the outer middleware."""
    context = _LOG_CONTEXT.get()
    if context is not None:
        _set_log_context(replace(context, request_state=state))


def current_log_context() -> LogContext | None:
    return _LOG_CONTEXT.get()


def activate_log_context(context: LogContext) -> Token[LogContext | None]:
    """Reactivate a request context inside a deferred streaming iterator."""
    return _set_log_context(context)


def current_request_id() -> str | None:
    context = _LOG_CONTEXT.get()
    return context.request_id if context else None


def set_log_component(component: str) -> None:
    context = _LOG_CONTEXT.get()
    if context is not None:
        _set_log_context(replace(context, component=component))


def set_request_outcome_reason(reason: object | None) -> None:
    """Store a safe final outcome detail for the active request."""
    context = _LOG_CONTEXT.get()
    if context is not None:
        _set_log_context(replace(context, outcome_reason=safe_log_text(reason)))


def _token_time(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value).astimezone().isoformat(
            timespec="milliseconds"
        )
    return None


def bind_authenticated_user(user_name: object, token_data: dict[str, Any]) -> None:
    """Attach the validated JWT identity to the active request context."""
    context = _LOG_CONTEXT.get()
    if context is None:
        started_at = _now_iso()
        context = LogContext(
            username="anonymous",
            session_id="anonymous",
            session_started_at=started_at,
            request_id="request",
            request_started_at=started_at,
            endpoint="",
            component="APP",
        )

    session_started_at = (
        str(token_data.get("session_started_at"))
        if token_data.get("session_started_at")
        else _token_time(token_data.get("iat")) or context.session_started_at
    )
    authenticated = replace(
        context,
        username=_normalize_username(user_name),
        session_id=_safe_path_value(
            token_data.get("sid") or token_data.get("jti"),
            "session",
        ),
        session_started_at=session_started_at,
    )
    _set_log_context(authenticated)
    _ensure_session_metadata(authenticated)


def _user_directory(context: LogContext) -> Path:
    return USERS_LOG_DIR / _safe_path_value(context.username, "anonymous")


def _component_directory(context: LogContext | None, component: str) -> Path:
    component_name = _COMPONENT_DIRECTORY_NAMES.get(component.upper(), "app")
    if context is None:
        return _SYSTEM_DIR / component_name
    return _user_directory(context) / component_name


def _component_log_path(context: LogContext | None, component: str) -> Path:
    component_directory = _component_directory(context, component)
    if context is None:
        file_name = (
            f"process_{_PROCESS_STARTED.strftime('%Y%m%d_%H%M%S_%f')}.txt"
        )
    else:
        file_name = (
            f"{_folder_timestamp(context.request_started_at)}_"
            f"{_safe_path_value(context.request_id, 'request')}.txt"
        )
    return component_directory / file_name


def _session_directory(context: LogContext) -> Path:
    """Return the user parent folder used by the current session."""
    if context.username == "system":
        return _SYSTEM_DIR
    return _user_directory(context)


def _request_directory(context: LogContext) -> Path:
    """Return the current component folder for compatibility with callers."""
    return _component_directory(context, context.component)


def _write_text_if_missing(path: Path, lines: list[str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        # Logging must never make a report request fail.
        pass


def _ensure_session_metadata(context: LogContext) -> None:
    user_dir = _session_directory(context)
    try:
        for component_directory in _COMPONENT_DIRECTORY_NAMES.values():
            (user_dir / component_directory).mkdir(parents=True, exist_ok=True)
    except OSError:
        return

    session_file = (
        user_dir
        / (
            f"session_{_folder_timestamp(context.session_started_at)}_"
            f"{_safe_path_value(context.session_id, 'session')[:32]}.txt"
        )
    )
    _write_text_if_missing(
        session_file,
        [
            f"timestamp={_now_iso()}",
            f"username={context.username}",
            f"session_id={context.session_id}",
            f"session_started_at={context.session_started_at}",
            f"log_directory={user_dir}",
        ],
    )


def _request_metadata(context: LogContext) -> dict[str, Any]:
    return {
        "username": context.username,
        "session_id": context.session_id,
        "session_started_at": context.session_started_at,
        "request_id": context.request_id,
        "request_started_at": context.request_started_at,
        "endpoint": context.endpoint,
        "component": context.component,
    }


def _ensure_request_metadata(context: LogContext) -> Path:
    return _component_log_path(context, context.component)


def finish_request_context(
    status: str,
    status_code: int | None = None,
    reason: object | None = None,
    context: LogContext | None = None,
) -> None:
    """Record an explicit request outcome and its reason."""
    active_context = context or _LOG_CONTEXT.get()
    if active_context is None:
        return
    if active_context.username == "anonymous" and status != "failed":
        return

    request_path = _ensure_request_metadata(active_context)
    status_suffix = f" status_code={status_code}" if status_code is not None else ""
    outcome = "failure" if status == "failed" or (status_code or 0) >= 400 else "success"
    outcome_reason = safe_log_text(reason or active_context.outcome_reason)
    if not outcome_reason:
        success_reason = (
            "RCOA report generated successfully."
            if active_context.component == "RCOA"
            and "generate-rcoa-report" in active_context.endpoint
            else f"{active_context.component} request completed successfully."
        )
        outcome_reason = (
            f"{active_context.component} request returned HTTP {status_code}"
            if (status_code or 0) >= 400
            else success_reason
        )
    try:
        with _FILE_LOCK:
            _append_timestamped_lines(
                request_path,
                "REQUEST",
                [
                    f"Request outcome={outcome} status={status}{status_suffix} "
                    f"endpoint={active_context.endpoint} reason={outcome_reason}"
                ],
                active_context,
            )
    except OSError:
        # Logging must never make a report request fail.
        pass


def _redact(text: str) -> str:
    for pattern, replacement in _SENSITIVE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def safe_log_text(value: object | None) -> str:
    """Normalize and bound dynamic text before it is written to request logs."""
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    return _redact(text)[:500]


def _matches_component(logger_name: str, component: str) -> bool:
    return any(
        logger_name == prefix or logger_name.startswith(f"{prefix}.")
        for prefix in _COMPONENT_PREFIXES[component]
    )


def _record_label(
    record: logging.LogRecord | None,
    context: LogContext | None,
) -> str:
    if record is not None:
        for component in ("AUTH", "RCOA"):
            if _matches_component(record.name, component):
                return component
    if context and context.component in _COMPONENT_DIRECTORY_NAMES:
        return context.component
    return "APP"


def _is_important_record(
    record: logging.LogRecord,
    context: LogContext | None,
    label: str,
) -> bool:
    """Keep major operational events without persisting debug/data dumps."""
    if record.levelno >= logging.WARNING:
        return True
    if record.levelno < logging.INFO:
        return False

    message = record.getMessage().lower()
    if label == "AUTH":
        return any(
            marker in message
            for marker in (
                "authentication",
                "token refreshed",
                "session logged out",
                "ldap",
            )
        )
    if label == "RCOA":
        return True

    # Application-owned INFO records are useful; third-party access/debug
    # records are intentionally left to the console and not persisted here.
    return record.name.startswith("app.")


def _append_timestamped_lines(
    path: Path,
    label: str,
    lines: list[str],
    context: LogContext | None,
) -> None:
    active = context or LogContext(
        username="system",
        session_id="process",
        session_started_at=_PROCESS_STARTED.isoformat(),
        request_id="startup",
        request_started_at=_PROCESS_STARTED.isoformat(),
        endpoint="process",
        component="APP",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    username = _safe_path_value(active.username, "system")
    session_id = _safe_path_value(active.session_id, "session")[:32]
    request_id = _safe_path_value(active.request_id, "request")
    with path.open("a", encoding="utf-8") as log_file:
        for line in lines:
            timestamp = _now_iso()
            log_file.write(
                f"{timestamp} user={username} session={session_id} "
                f"request={request_id} [{label}] {_redact(line)}\n"
            )


def _path_for_channel(context: LogContext | None, channel: str) -> Path:
    component = channel.upper()
    if component == "OUTPUT":
        component = _record_label(None, context)
    return _component_log_path(context, component)


def _is_important_terminal_line(line: str) -> bool:
    message = str(line).strip().lower()
    if not message or message.startswith("debug"):
        return False
    return True


class _RoutingFileHandler(logging.Handler):
    def __init__(self, channel: str | None = None) -> None:
        super().__init__()
        self.channel = channel
        self._regalytics_file_handler = True

    def emit(self, record: logging.LogRecord) -> None:
        context = _LOG_CONTEXT.get()
        label = _record_label(record, context)
        if self.channel and self.channel.lower() not in {"output", label.lower()}:
            return
        if not _is_important_record(record, context, label):
            return

        try:
            rendered = _redact(self.format(record))
            lines = rendered.splitlines() or [""]
            with _FILE_LOCK:
                _append_timestamped_lines(
                    _path_for_channel(context, label),
                    label,
                    lines,
                    context,
                )
        except OSError:
            self.handleError(record)


class _TimestampedTee:
    """Preserve terminal output while mirroring important lines to `.txt` files."""

    def __init__(self, stream) -> None:
        self._stream = stream
        self._buffer = ""
        self._regalytics_terminal_tee = True

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            value = str(value)

        with _FILE_LOCK:
            written = self._stream.write(value)
            self._buffer += value
            lines: list[str] = []
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                lines.append(line[:-1] if line.endswith("\r") else line)
            if lines:
                try:
                    context = _LOG_CONTEXT.get()
                    lines = [
                        line
                        for line in lines
                        if _is_important_terminal_line(line)
                    ]
                    if not lines:
                        return written if isinstance(written, int) else len(value)
                    _append_timestamped_lines(
                        _path_for_channel(context, "output"),
                        "TERMINAL",
                        lines,
                        context,
                    )
                except OSError:
                    pass
        return written if isinstance(written, int) else len(value)

    def flush(self) -> None:
        with _FILE_LOCK:
            self._stream.flush()
            if self._buffer:
                try:
                    context = _LOG_CONTEXT.get()
                    if _is_important_terminal_line(self._buffer):
                        _append_timestamped_lines(
                            _path_for_channel(context, "output"),
                            "TERMINAL",
                            [self._buffer],
                            context,
                        )
                except OSError:
                    pass
                self._buffer = ""

    def isatty(self) -> bool:
        return self._stream.isatty()

    def fileno(self) -> int:
        return self._stream.fileno()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def configure_terminal_logging() -> dict[str, Path]:
    """Configure request-aware files while keeping normal console output."""
    global _configured_paths

    with _CONFIG_LOCK:
        if _configured_paths is not None:
            return dict(_configured_paths)

        TERMINAL_LOG_DIR.mkdir(parents=True, exist_ok=True)
        USERS_LOG_DIR.mkdir(parents=True, exist_ok=True)
        _SYSTEM_DIR.mkdir(parents=True, exist_ok=True)

        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        formatter = logging.Formatter("%(levelname)s [%(name)s] %(message)s")

        handler = _RoutingFileHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)

        original_stdout = sys.stdout
        original_stderr = sys.stderr
        if not getattr(original_stdout, "_regalytics_terminal_tee", False):
            sys.stdout = _TimestampedTee(original_stdout)
        if not getattr(original_stderr, "_regalytics_terminal_tee", False):
            sys.stderr = _TimestampedTee(original_stderr)

        if not any(
            getattr(handler, "_regalytics_console", False)
            for handler in root_logger.handlers
        ):
            console_stream = getattr(sys, "__stderr__", None) or original_stderr
            console_handler = logging.StreamHandler(console_stream)
            console_handler.setLevel(logging.INFO)
            console_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s %(levelname)s [%(name)s] %(message)s"
                )
            )
            console_handler._regalytics_console = True
            root_logger.addHandler(console_handler)

        _configured_paths = {
            "SYSTEM": _SYSTEM_DIR,
            "USERS": USERS_LOG_DIR,
            "OUTPUT": _component_log_path(None, "APP"),
        }
        return dict(_configured_paths)
