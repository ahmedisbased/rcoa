import asyncio
import logging

import teradatasql
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import QueuePool

from app.core import config as app_config
from app.core.teradata import connect_with_retry


logger = logging.getLogger(__name__)

# RCOA uses the configured Teradata credential set.
HOST = app_config.TERADATA_HOST
USER = app_config.TERADATA_USER
PASSWORD = app_config.TERADATA_PASSWORD
DATABASE = app_config.TERADATA_DATABASE
LOG_MECH = app_config.TERADATA_LOGMECH

config = {
        "host": HOST,
        "user": USER,
        "password": PASSWORD,
        "logmech": LOG_MECH,
        "database": DATABASE,   # optional
        "connect_timeout": app_config.TERADATA_CONNECT_TIMEOUT_MS,
        "logon_timeout": app_config.TERADATA_LOGON_TIMEOUT_SECONDS,
    }


def _connect():
    return connect_with_retry(config, service="RCOA")


# Keep a pool of authenticated sessions so each RCOA request can reuse
# an existing Teradata connection instead of reconnecting from scratch.
engine = create_engine(
    "teradatasql://",
    creator=_connect,
    poolclass=QueuePool,
    pool_size=app_config.TD_POOL_SIZE,
    max_overflow=app_config.TD_POOL_MAX_OVERFLOW,
    pool_timeout=app_config.TD_POOL_TIMEOUT_SECONDS,
    pool_recycle=app_config.TD_POOL_RECYCLE_SECONDS,
    pool_pre_ping=app_config.TD_POOL_PRE_PING,
    pool_reset_on_return="rollback",
    echo_pool=True
)


def _pool_status() -> str:
    try:
        return engine.pool.status()
    except Exception as error:
        return f"unavailable error_type={error.__class__.__name__}"


# QueuePool uses a synchronous condition internally. Acquire the same fixed
# capacity cooperatively before submitting checkout work to a worker thread.
_DB_POOL_CAPACITY = max(
    1,
    app_config.TD_POOL_SIZE + max(0, app_config.TD_POOL_MAX_OVERFLOW),
)
_DB_POOL_SLOTS = asyncio.Semaphore(_DB_POOL_CAPACITY)



async def get_db():
    conn = None
    slot_acquired = False
    connection_failed = False
    connection_invalidated = False
    try:
        try:
            await asyncio.wait_for(
                _DB_POOL_SLOTS.acquire(),
                timeout=app_config.TERADATA_POOL_TIMEOUT_SECONDS,
            )
            slot_acquired = True
        except asyncio.TimeoutError as exc:
            logger.warning(
                "RCOA pool checkout timed out timeout_seconds=%s status=%s",
                app_config.TERADATA_POOL_TIMEOUT_SECONDS,
                _pool_status(),
            )
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "Database busy",
                    "message": "No Teradata connection is available right now. Try again shortly.",
                },
            ) from exc

        logger.info(
            "RCOA pool checkout requested pool_size=%s max_overflow=%s "
            "timeout_seconds=%s recycle_seconds=%s pre_ping=%s status=%s",
            app_config.TD_POOL_SIZE,
            app_config.TD_POOL_MAX_OVERFLOW,
            app_config.TD_POOL_TIMEOUT_SECONDS,
            app_config.TD_POOL_RECYCLE_SECONDS,
            app_config.TD_POOL_PRE_PING,
            _pool_status(),
        )
        # QueuePool checkout can wait. Keep that wait off the event loop.
        conn = await asyncio.to_thread(engine.raw_connection)
        logger.info(
            "RCOA connection checked out from pool pre_ping_passed=%s status=%s",
            app_config.TD_POOL_PRE_PING,
            _pool_status(),
        )
        logger.info(
            "RCOA Teradata connection established for request pool_status=%s",
            _pool_status(),
        )
        yield conn
    except teradatasql.Error as exc:
        connection_failed = True
        invalidate = getattr(conn, "invalidate", None)
        if callable(invalidate):
            try:
                await asyncio.to_thread(invalidate)
                connection_invalidated = True
                logger.warning(
                    "RCOA connection invalidated after Teradata failure status=%s",
                    _pool_status(),
                )
            except Exception:
                logger.warning("Could not invalidate the failed Teradata connection")
        logger.exception(
            "RCOA Teradata connection failed error_type=%s error=%s status=%s",
            exc.__class__.__name__,
            exc,
            _pool_status(),
        )
        raise HTTPException(
            status_code=503,
            detail={
                "error": "Database unavailable",
                "message": "Could not connect to Teradata. Check the network or VPN connection.",
            },
        ) from exc
    except SQLAlchemyError as exc:
        connection_failed = True
        logger.exception(
            "RCOA pool operation failed error_type=%s error=%s status=%s",
            exc.__class__.__name__,
            exc,
            _pool_status(),
        )
        raise HTTPException(
            status_code=503,
            detail={
                "error": str(exc),
                "message": "No Teradata connection is available right now. Try again shortly.",
            },
        ) from exc
    finally:
        if conn is not None:
            try:
                # Returning a raw connection to QueuePool may also perform a
                # rollback, so this must not run on the event loop either.
                await asyncio.to_thread(conn.close)
                logger.info(
                    "RCOA connection %s pool cleanup completed status=%s",
                    (
                        "released after invalidation"
                        if connection_invalidated
                        else "closed after failure"
                        if connection_failed
                        else "returned to pool"
                    ),
                    _pool_status(),
                )
            except Exception:
                logger.exception(
                    "RCOA connection could not be returned to the pool status=%s",
                    _pool_status(),
                )
                invalidate = getattr(conn, "invalidate", None)
                if callable(invalidate):
                    try:
                        await asyncio.to_thread(invalidate)
                    except Exception:
                        logger.warning("Could not invalidate the unreleased Teradata connection")
        if slot_acquired:
            _DB_POOL_SLOTS.release()


def close_db_pool():
    engine.dispose()
    logger.info("RCOA connection pool disposed")
