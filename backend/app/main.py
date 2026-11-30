from pathlib import Path
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.staticfiles import StaticFiles
from uuid import uuid4

from app.core import config
from app.core.terminal_logging import (
    bind_request_state,
    begin_request_context,
    component_for_path,
    configure_terminal_logging,
    finish_request_context,
    normalize_request_id,
    reset_request_context,
    safe_log_text,
)
from app.db import close_db_pool
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.routes import auth_router, rcoa_router
from app.services.auth import close_auth_executor
from app.services.rcoa.errors import install_rcoa_error_handling

configure_terminal_logging()
logger = logging.getLogger(__name__)

app = FastAPI(
    title="RCOA",
    docs_url=None,
)

install_rcoa_error_handling(app)


@app.middleware("http")
async def request_logging_context(request: Request, call_next):
    request_id = normalize_request_id(request.headers.get("X-Request-ID") or str(uuid4()))
    request.state.request_id = request_id
    context_token = begin_request_context(
        request_id=request_id,
        endpoint=f"{request.method} {request.url.path}",
        component=component_for_path(request.url.path),
    )
    bind_request_state(request.state)
    try:
        response = await call_next(request)
        # Streaming endpoints finish their request only after the iterator has
        # completed; logging here would record success before generation ends.
        if not getattr(request.state, "defer_request_logging", False):
            outcome = "failed" if response.status_code >= 400 else "completed"
            finish_request_context(
                outcome,
                response.status_code,
                context=getattr(request.state, "_regalytics_log_context", None),
            )
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception as exc:
        logger.exception(
            "Unhandled %s request failure request_id=%s path=%s",
            component_for_path(request.url.path),
            request_id,
            request.url.path,
        )
        finish_request_context(
            "failed",
            reason=f"{exc.__class__.__name__}: {safe_log_text(exc)}",
            context=getattr(request.state, "_regalytics_log_context", None),
        )
        raise
    finally:
        reset_request_context(context_token)

@app.on_event("shutdown")
def shutdown_database_pool():
    close_auth_executor()
    close_db_pool()

# Security response headers (CSP, X-Frame-Options, Referrer-Policy, etc.).
app.add_middleware(SecurityHeadersMiddleware)

# CORS: explicit allow-list instead of "*". A wildcard origin combined with
# allow_credentials is both insecure and rejected by browsers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Portable static path (was a Windows-only "app\\static" literal).
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui_html():
    return get_swagger_ui_html(
        openapi_url=app.openapi_url.lstrip("/"),
        title="Docs",
        swagger_js_url="static/swagger/swagger-ui-bundle.js",
        swagger_css_url="static/swagger/swagger-ui.css",
        swagger_favicon_url="static/swagger/favicon-32x32.png",
        oauth2_redirect_url="static/swagger/oauth2-redirect.html",
    )


@app.get("/")
def home():
    return {"message": "RCOA API"}


app.include_router(auth_router)
app.include_router(rcoa_router)
