from __future__ import annotations

from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest

from app.incidents import IncidentReporter
from bot.settings import settings
from ops.edge_monitor import EdgeCheckResult, EdgeMonitor, probe_edge


@pytest.mark.asyncio
async def test_probe_checks_both_tls_versions_and_http(monkeypatch):
    check_tls = AsyncMock(
        return_value={
            "protocol": "TLS",
            "cipher": "test",
            "certificate_days_left": 60,
        }
    )
    check_http = AsyncMock(
        return_value={
            "health_status": 200,
            "health_payload": {"status": "ok"},
            "page_status": 200,
            "page_has_flymate_title": True,
        }
    )
    monkeypatch.setattr("ops.edge_monitor.check_tls", check_tls)
    monkeypatch.setattr("ops.edge_monitor.check_http", check_http)

    result = await probe_edge(settings)

    assert result.ok is True
    assert check_tls.await_count == 2
    check_http.assert_awaited_once()


@pytest.mark.asyncio
async def test_edge_alerts_after_threshold_and_reports_recovery():
    config = settings.model_copy(
        update={
            "EDGE_MONITOR_FAILURE_THRESHOLD": 2,
            "EDGE_MONITOR_ALERT_AFTER_SECONDS": 0,
        }
    )
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    reporter = IncidentReporter(config)
    reporter.report = AsyncMock(return_value=True)  # type: ignore[method-assign]
    monitor = EdgeMonitor(config, redis, reporter)
    failure = EdgeCheckResult(ok=False, failures=["tls13_failed:SSLError"])

    await monitor.process(failure)
    await monitor.process(failure)

    assert reporter.report.await_args_list[0].kwargs["notify"] is False
    assert reporter.report.await_args_list[0].kwargs["severity"] == "warning"
    assert reporter.report.await_args_list[1].kwargs["notify"] is True
    assert reporter.report.await_args_list[1].kwargs["severity"] == "critical"
    assert await redis.get("flymate:edge-monitor:status") == "failed"

    await monitor.process(EdgeCheckResult(ok=True))

    assert reporter.report.await_args_list[-1].kwargs["kind"] == "edge_recovered"
    assert await redis.get("flymate:edge-monitor:status") == "ok"
    await redis.aclose()


@pytest.mark.asyncio
async def test_parallel_failures_cannot_skip_minimum_failure_duration():
    config = settings.model_copy(
        update={
            "EDGE_MONITOR_FAILURE_THRESHOLD": 2,
            "EDGE_MONITOR_ALERT_AFTER_SECONDS": 45,
        }
    )
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    reporter = IncidentReporter(config)
    reporter.report = AsyncMock(return_value=True)  # type: ignore[method-assign]
    monitor = EdgeMonitor(config, redis, reporter)
    failure = EdgeCheckResult(ok=False, failures=["page_status_502"])

    await monitor.process(failure)
    await monitor.process(failure)

    assert reporter.report.await_args_list[-1].kwargs["notify"] is False
    assert reporter.report.await_args_list[-1].kwargs["severity"] == "warning"
    assert await redis.get("flymate:edge-monitor:status") != "failed"
    await redis.aclose()
