from __future__ import annotations

import argparse
import asyncio
import json
import logging
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
from redis.asyncio import Redis

from app.incidents import IncidentReporter, stable_fingerprint
from bot.settings import Settings


logger = logging.getLogger("flymate.edge-monitor")
HEARTBEAT_FILE = Path("/tmp/flymate-edge-monitor-heartbeat")


@dataclass(slots=True)
class EdgeCheckResult:
    ok: bool
    failures: list[str] = field(default_factory=list)
    details: dict[str, object] = field(default_factory=dict)


async def check_tls(
    host: str,
    port: int,
    version: ssl.TLSVersion,
    *,
    timeout_seconds: float = 8,
) -> dict[str, object]:
    context = ssl.create_default_context()
    context.minimum_version = version
    context.maximum_version = version
    _, writer = await asyncio.wait_for(
        asyncio.open_connection(
            host,
            port,
            ssl=context,
            server_hostname=host,
        ),
        timeout=timeout_seconds,
    )
    try:
        ssl_object = writer.get_extra_info("ssl_object")
        if ssl_object is None:
            raise RuntimeError("TLS connection did not expose an SSL object")
        certificate = ssl_object.getpeercert()
        expires_at = datetime.fromtimestamp(
            ssl.cert_time_to_seconds(certificate["notAfter"]),
            tz=timezone.utc,
        )
        return {
            "protocol": ssl_object.version(),
            "cipher": ssl_object.cipher()[0],
            "certificate_expires_at": expires_at.isoformat(),
            "certificate_days_left": round(
                (expires_at - datetime.now(timezone.utc)).total_seconds() / 86_400,
                1,
            ),
        }
    finally:
        writer.close()
        await writer.wait_closed()


async def check_http(url: str, *, timeout_seconds: float = 10) -> dict[str, object]:
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{url}/api/healthz") as health_response:
            health_status = health_response.status
            try:
                health_payload = await health_response.json()
            except Exception:
                health_payload = {}
        async with session.get(url) as page_response:
            page_status = page_response.status
            page_text = await page_response.text()
    return {
        "health_status": health_status,
        "health_payload": health_payload,
        "page_status": page_status,
        "page_has_flymate_title": "<title>FlyMate</title>" in page_text,
    }


async def _probe_tls_versions(
    config: Settings, host: str, port: int
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    details: dict[str, object] = {}
    for label, version in (
        ("tls12", ssl.TLSVersion.TLSv1_2),
        ("tls13", ssl.TLSVersion.TLSv1_3),
    ):
        try:
            tls_result = await check_tls(host, port, version)
            details[label] = tls_result
            days_left = float(tls_result["certificate_days_left"])
            if days_left < config.EDGE_MONITOR_CERTIFICATE_WARNING_DAYS:
                failures.append(f"{label}_certificate_expires_soon")
        except Exception as exc:
            failures.append(f"{label}_failed:{type(exc).__name__}")
    return failures, details


async def _probe_http(config: Settings) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    details: dict[str, object] = {}
    try:
        http_result = await check_http(config.EDGE_MONITOR_URL.rstrip("/"))
        details["http"] = http_result
        if http_result["health_status"] != 200:
            failures.append(f"health_status_{http_result['health_status']}")
        if http_result["page_status"] != 200:
            failures.append(f"page_status_{http_result['page_status']}")
        if not http_result["page_has_flymate_title"]:
            failures.append("frontend_marker_missing")
    except Exception as exc:
        failures.append(f"http_failed:{type(exc).__name__}")
    return failures, details


async def probe_edge(config: Settings) -> EdgeCheckResult:
    parsed = urlparse(config.EDGE_MONITOR_URL.rstrip("/"))
    host = parsed.hostname
    if parsed.scheme != "https" or not host:
        return EdgeCheckResult(ok=False, failures=["monitor_url_must_be_https"])
    port = parsed.port or 443
    failures, details = await _probe_tls_versions(config, host, port)
    http_failures, http_details = await _probe_http(config)
    failures.extend(http_failures)
    details.update(http_details)
    return EdgeCheckResult(ok=not failures, failures=failures, details=details)


class EdgeMonitor:
    def __init__(self, config: Settings, redis: Redis, reporter: IncidentReporter) -> None:
        self.config = config
        self.redis = redis
        self.reporter = reporter
        self._fallback_failures = 0
        self._fallback_status = "unknown"
        self._fallback_first_failure_at: datetime | None = None

    async def process(self, result: EdgeCheckResult) -> None:
        now = datetime.now(timezone.utc).isoformat()
        try:
            previous_status = await self.redis.get("flymate:edge-monitor:status") or "unknown"
            if result.ok:
                await self.redis.set("flymate:edge-monitor:consecutive-failures", "0")
                await self.redis.set("flymate:edge-monitor:status", "ok")
                await self.redis.set("flymate:edge-monitor:last_success_at", now)
                await self.redis.delete("flymate:edge-monitor:first_failure_at")
                consecutive = 0
                failure_age = 0.0
            else:
                consecutive = await self.redis.incr(
                    "flymate:edge-monitor:consecutive-failures"
                )
                await self.redis.set("flymate:edge-monitor:last_failure_at", now)
                await self.redis.set(
                    "flymate:edge-monitor:first_failure_at",
                    now,
                    ex=max(
                        self.config.EDGE_MONITOR_ALERT_AFTER_SECONDS * 4,
                        self.config.EDGE_MONITOR_INTERVAL_SECONDS * 10,
                    ),
                    nx=True,
                )
                first_failure = await self.redis.get(
                    "flymate:edge-monitor:first_failure_at"
                )
                failure_age = (
                    datetime.now(timezone.utc) - datetime.fromisoformat(first_failure)
                ).total_seconds()
                if (
                    consecutive >= self.config.EDGE_MONITOR_FAILURE_THRESHOLD
                    and failure_age >= self.config.EDGE_MONITOR_ALERT_AFTER_SECONDS
                ):
                    await self.redis.set("flymate:edge-monitor:status", "failed")
        except Exception:
            logger.warning("edge_monitor_state_redis_unavailable")
            previous_status = self._fallback_status
            if result.ok:
                self._fallback_failures = 0
                self._fallback_status = "ok"
                self._fallback_first_failure_at = None
                failure_age = 0.0
            else:
                self._fallback_failures += 1
                current_time = datetime.now(timezone.utc)
                if self._fallback_first_failure_at is None:
                    self._fallback_first_failure_at = current_time
                failure_age = (
                    current_time - self._fallback_first_failure_at
                ).total_seconds()
                if (
                    self._fallback_failures >= self.config.EDGE_MONITOR_FAILURE_THRESHOLD
                    and failure_age >= self.config.EDGE_MONITOR_ALERT_AFTER_SECONDS
                ):
                    self._fallback_status = "failed"
            consecutive = self._fallback_failures

        if result.ok:
            logger.info(
                "FLYMATE_EDGE_OK %s",
                json.dumps({"event": "flymate_edge_ok", "checked_at": now}),
            )
            if previous_status == "failed":
                await self.reporter.report(
                    kind="edge_recovered",
                    title="FlyMate снова доступен",
                    message="TLS, frontend and API health checks recovered",
                    details={"url": self.config.EDGE_MONITOR_URL},
                    severity="warning",
                    fingerprint=stable_fingerprint("edge_recovered", now[:13]),
                    redis=self.redis,
                )
            return

        failure_text = ", ".join(result.failures)
        sustained_failure = (
            consecutive >= self.config.EDGE_MONITOR_FAILURE_THRESHOLD
            and failure_age >= self.config.EDGE_MONITOR_ALERT_AFTER_SECONDS
        )
        await self.reporter.report(
            kind="edge_check_failed",
            title="Пограничная проверка FlyMate не прошла",
            message=failure_text,
            details={
                "url": self.config.EDGE_MONITOR_URL,
                "consecutive_failures": consecutive,
                "threshold": self.config.EDGE_MONITOR_FAILURE_THRESHOLD,
                "failure_age_seconds": round(failure_age, 1),
                "alert_after_seconds": self.config.EDGE_MONITOR_ALERT_AFTER_SECONDS,
                "probe": json.dumps(result.details, ensure_ascii=False, sort_keys=True),
            },
            severity="critical" if sustained_failure else "warning",
            fingerprint=stable_fingerprint("edge_check_failed", *result.failures),
            redis=self.redis,
            notify=sustained_failure and previous_status != "failed",
        )


async def run(*, once: bool = False) -> int:
    config = Settings()
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    redis = Redis(
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        password=config.REDIS_PASSWORD or None,
        decode_responses=True,
    )
    monitor = EdgeMonitor(config, redis, IncidentReporter(config))
    exit_code = 0
    try:
        while True:
            started = time.monotonic()
            try:
                await redis.set(
                    "flymate:edge-monitor:heartbeat",
                    datetime.now(timezone.utc).isoformat(),
                    ex=config.EDGE_MONITOR_INTERVAL_SECONDS * 4 + 60,
                )
            except Exception:
                logger.warning("edge_monitor_heartbeat_redis_unavailable")
            result = await probe_edge(config)
            await monitor.process(result)
            HEARTBEAT_FILE.touch()
            exit_code = 0 if result.ok else 1
            if once:
                return exit_code
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(1, config.EDGE_MONITOR_INTERVAL_SECONDS - elapsed))
    finally:
        await redis.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="FlyMate public TLS/HTTP edge monitor")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(once=args.once)))


if __name__ == "__main__":
    main()
