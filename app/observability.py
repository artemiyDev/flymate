from __future__ import annotations

import json
import logging
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.incidents import anonymize_remote, incident_reporter, sanitize_text, stable_fingerprint
from bot.db.redis_client import get_redis_client


logger = logging.getLogger("flymate.http")


def _request_context(request: Request, request_id: str, duration_ms: int) -> dict[str, object]:
    remote = request.headers.get("x-real-ip")
    if not remote and request.client:
        remote = request.client.host
    return {
        "event": "http_error_response",
        "request_id": request_id,
        "method": request.method,
        "path": request.url.path,
        "status": None,
        "duration_ms": duration_ms,
        "telegram_user_id": getattr(request.state, "telegram_user_id", None),
        "remote_id": anonymize_remote(remote),
        "user_agent": sanitize_text(request.headers.get("user-agent", ""), limit=240),
    }


def register_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def observe_user_requests(request: Request, call_next):
        request_id = sanitize_text(
            request.headers.get("x-request-id") or uuid4().hex[:16], limit=64
        )
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000)
            context = _request_context(request, request_id, duration_ms)
            context["status"] = 500
            context["exception_type"] = type(exc).__name__
            logger.exception(
                "HTTP_UNHANDLED_EXCEPTION %s",
                json.dumps(context, ensure_ascii=False, sort_keys=True),
            )
            try:
                redis = get_redis_client()
            except Exception:
                redis = None
            await incident_reporter.report(
                kind="backend_unhandled_exception",
                title="API завершил запрос с ошибкой",
                message=f"{request.method} {request.url.path} returned 500",
                details=context,
                severity="critical",
                fingerprint=stable_fingerprint(
                    "backend_unhandled_exception", request.method, request.url.path, type(exc).__name__
                ),
                redis=redis,
            )
            return JSONResponse(
                status_code=500,
                content={
                    "detail": "FlyMate could not complete the request.",
                    "request_id": request_id,
                },
                headers={"X-Request-ID": request_id},
            )

        duration_ms = round((time.perf_counter() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        if response.status_code >= 400:
            context = _request_context(request, request_id, duration_ms)
            context["status"] = response.status_code
            log_method = logger.error if response.status_code >= 500 else logger.warning
            log_method(
                "HTTP_USER_ERROR %s",
                json.dumps(context, ensure_ascii=False, sort_keys=True),
            )
            auth_failed = (
                response.status_code == 401
                and request.url.path == "/api/v1/auth/telegram"
            )
            should_alert = (
                response.status_code >= 500 and request.url.path != "/api/healthz"
            ) or auth_failed
            if should_alert:
                try:
                    redis = get_redis_client()
                except Exception:
                    redis = None
                kind = "telegram_auth_failed" if auth_failed else "http_5xx_response"
                title = (
                    "Mini App не смог подтвердить пользователя"
                    if auth_failed
                    else "Пользователь получил ошибку FlyMate"
                )
                await incident_reporter.report(
                    kind=kind,
                    title=title,
                    message=(
                        f"{request.method} {request.url.path} returned "
                        f"{response.status_code}"
                    ),
                    details=context,
                    severity="warning" if auth_failed else "error",
                    fingerprint=stable_fingerprint(
                        kind,
                        request.method,
                        request.url.path,
                        response.status_code,
                    ),
                    redis=redis,
                )
        return response
