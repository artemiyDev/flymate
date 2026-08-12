from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import aiohttp
from redis.asyncio import Redis

from bot.settings import Settings, settings


logger = logging.getLogger("flymate.incidents")

_SENSITIVE_QUERY = re.compile(
    r"(?i)([?&](?:hash|token|access_token|init_data|initData|authorization)=)[^&\s]+"
)
_TMA_AUTH = re.compile(r"(?i)(\btma\s+)[^\s]+")


def sanitize_text(value: object, *, limit: int = 500) -> str:
    """Return bounded diagnostic text without Telegram auth data or tokens."""

    text = str(value).replace("\x00", "").replace("\r", " ").replace("\n", " ")
    text = _SENSITIVE_QUERY.sub(r"\1[redacted]", text)
    text = _TMA_AUTH.sub(r"\1[redacted]", text)
    return text[:limit]


def stable_fingerprint(kind: str, *parts: object) -> str:
    material = "|".join([kind, *(sanitize_text(part, limit=300) for part in parts)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]


def anonymize_remote(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


class IncidentReporter:
    """Write one structured incident log and optionally notify Telegram."""

    def __init__(self, config: Settings) -> None:
        self.config = config
        self._local_dedupe: dict[str, float] = {}

    async def report(
        self,
        *,
        kind: str,
        title: str,
        message: str,
        details: dict[str, Any] | None = None,
        severity: str = "error",
        fingerprint: str | None = None,
        redis: Redis | None = None,
        notify: bool = True,
    ) -> bool:
        safe_details = {
            sanitize_text(key, limit=80): sanitize_text(value, limit=500)
            for key, value in (details or {}).items()
            if value is not None
        }
        safe_kind = sanitize_text(kind, limit=80)
        safe_title = sanitize_text(title, limit=160)
        safe_message = sanitize_text(message, limit=800)
        incident_id = uuid4().hex[:12]
        dedupe_id = fingerprint or stable_fingerprint(
            safe_kind, safe_message, *safe_details.values()
        )
        payload = {
            "event": "flymate_incident",
            "incident_id": incident_id,
            "fingerprint": dedupe_id,
            "severity": severity,
            "kind": safe_kind,
            "title": safe_title,
            "message": safe_message,
            "details": safe_details,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
        }
        log_method = logger.error if severity in {"error", "critical"} else logger.warning
        log_method("FLYMATE_INCIDENT %s", json.dumps(payload, ensure_ascii=False, sort_keys=True))

        if not notify or not self.config.INCIDENT_ALERT_CHAT_ID:
            return False
        if not await self._claim_alert(dedupe_id, redis):
            return False
        return await self._send_telegram(payload)

    async def _claim_alert(self, fingerprint: str, redis: Redis | None) -> bool:
        cooldown = self.config.INCIDENT_ALERT_COOLDOWN_SECONDS
        if redis is not None:
            try:
                claimed = await redis.set(
                    f"flymate:incident:alert:{fingerprint}",
                    "1",
                    ex=cooldown,
                    nx=True,
                )
                return bool(claimed)
            except Exception:
                logger.warning("incident_dedupe_redis_unavailable")

        now = time.monotonic()
        expired = [key for key, until in self._local_dedupe.items() if until <= now]
        for key in expired:
            self._local_dedupe.pop(key, None)
        if self._local_dedupe.get(fingerprint, 0) > now:
            return False
        self._local_dedupe[fingerprint] = now + cooldown
        return True

    async def _send_telegram(self, payload: dict[str, Any]) -> bool:
        token = self.config.INCIDENT_ALERT_BOT_TOKEN or self.config.TG_TOKEN
        if not token:
            logger.warning("incident_telegram_token_missing")
            return False
        detail_lines = [
            f"{key}: {value}" for key, value in payload["details"].items()
        ]
        text = "\n".join(
            [
                f"🚨 FlyMate · {payload['title']}",
                f"Тип: {payload['kind']}",
                f"Важность: {payload['severity']}",
                f"Событие: {payload['incident_id']}",
                f"Что произошло: {payload['message']}",
                *detail_lines,
                f"UTC: {payload['occurred_at']}",
            ]
        )[:3900]
        body: dict[str, Any] = {
            "chat_id": self.config.INCIDENT_ALERT_CHAT_ID,
            "text": text,
            "disable_web_page_preview": True,
        }
        if self.config.INCIDENT_ALERT_THREAD_ID is not None:
            body["message_thread_id"] = self.config.INCIDENT_ALERT_THREAD_ID
        timeout = aiohttp.ClientTimeout(total=5)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                response = await session.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json=body,
                )
                if response.status != 200:
                    logger.error("incident_telegram_delivery_failed status=%s", response.status)
                    return False
        except Exception as exc:
            logger.error(
                "incident_telegram_delivery_failed exception_type=%s",
                type(exc).__name__,
            )
            return False
        logger.info("incident_telegram_delivered incident_id=%s", payload["incident_id"])
        return True


incident_reporter = IncidentReporter(settings)
