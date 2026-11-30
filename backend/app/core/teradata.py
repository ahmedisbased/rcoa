"""Shared Teradata connection retry handling.

The Teradata Python driver is synchronous. Callers already run this helper in
their database worker threads, so retrying here does not block the FastAPI
event loop while the VPN/network route changes.
"""

import logging
import re
import time
from collections.abc import Mapping
from typing import Any

import teradatasql

from app.core import config as app_config


logger = logging.getLogger(__name__)


def _connection_target(connection_config: Mapping[str, Any]) -> str:
    """Return useful connection metadata without exposing credentials."""
    host = connection_config.get("host") or "<unset>"
    database = connection_config.get("database") or "<default>"
    logmech = connection_config.get("logmech") or "<default>"
    return f"host={host} database={database} logmech={logmech}"


def _error_text(error: BaseException) -> str:
    text = " ".join(str(error).split())
    text = re.sub(
        r"(?i)(password|passwd|pwd|access_token|refresh_token|authorization)"
        r"\s*[=:]\s*[^,\s;]+",
        r"\1=<redacted>",
        text,
    )
    return text[:500] or error.__class__.__name__


def _is_retryable_connection_error(error: Exception) -> bool:
    message = str(error).lower()
    return any(
        marker in message
        for marker in (
            "timeout",
            "timed out",
            "failed to connect",
            "failure receiving",
            "network",
            "socket",
        )
    )


def connect_with_retry(
    connection_config: Mapping[str, Any],
    *,
    service: str,
):
    """Keep trying a transient Teradata connection failure for a long window.

    Retries stop after the configured maximum number of attempts or when the
    maximum wait window expires, whichever happens first.
    """
    max_wait = app_config.TERADATA_CONNECTION_MAX_WAIT_SECONDS
    max_attempts = min(
        30,
        max(1, app_config.TERADATA_CONNECTION_MAX_ATTEMPTS),
    )
    retry_delay = max(0.1, app_config.TERADATA_CONNECTION_RETRY_DELAY_SECONDS)
    deadline = None if max_wait <= 0 else time.monotonic() + max_wait
    attempt = 0
    target = _connection_target(connection_config)

    while True:
        attempt += 1
        attempt_started = time.monotonic()
        try:
            logger.info(
                "Teradata connection opening service=%s attempt=%s %s "
                "connect_timeout_ms=%s logon_timeout_seconds=%s",
                service,
                attempt,
                target,
                connection_config.get("connect_timeout", "<unset>"),
                connection_config.get("logon_timeout", "<unset>"),
            )
            connection = teradatasql.connect(**connection_config)
            logger.info(
                "Teradata connection established service=%s attempt=%s "
                "elapsed_ms=%s %s",
                service,
                attempt,
                int((time.monotonic() - attempt_started) * 1000),
                target,
            )
            return connection
        except Exception as error:
            retryable = (
                isinstance(error, teradatasql.Error)
                and _is_retryable_connection_error(error)
            )
            elapsed_ms = int((time.monotonic() - attempt_started) * 1000)
            if not retryable:
                logger.exception(
                    "Teradata connection failed service=%s attempt=%s "
                    "retryable=false elapsed_ms=%s error_type=%s error=%s %s",
                    service,
                    attempt,
                    elapsed_ms,
                    error.__class__.__name__,
                    _error_text(error),
                    target,
                )
                raise

            remaining = None if deadline is None else deadline - time.monotonic()
            if attempt >= max_attempts:
                logger.error(
                    "Teradata connection failed service=%s attempts=%s "
                    "reason=max_attempts elapsed_ms=%s error_type=%s error=%s %s",
                    service,
                    attempt,
                    elapsed_ms,
                    error.__class__.__name__,
                    _error_text(error),
                    target,
                )
                raise
            if remaining is not None and remaining <= 0:
                logger.error(
                    "Teradata connection failed service=%s attempts=%s "
                    "reason=max_wait elapsed_ms=%s error_type=%s error=%s %s",
                    service,
                    attempt,
                    elapsed_ms,
                    error.__class__.__name__,
                    _error_text(error),
                    target,
                )
                raise

            delay = retry_delay if remaining is None else min(retry_delay, remaining)
            logger.warning(
                "Teradata connection attempt failed service=%s attempt=%s "
                "retryable=true retry_in_seconds=%.1f elapsed_ms=%s "
                "error_type=%s error=%s %s",
                service,
                attempt,
                delay,
                elapsed_ms,
                error.__class__.__name__,
                _error_text(error),
                target,
            )
            time.sleep(delay)
