import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  flushClientErrors,
  installGlobalTelemetry,
  markFlyMateReady,
  reportClientError,
  resetTelemetryForTests,
} from "./telemetry";


describe("client telemetry", () => {
  beforeEach(() => {
    window.Telegram = {
      WebApp: {
        initData: "signed-init-data",
        colorScheme: "dark",
        platform: "android",
        version: "11.0",
        ready: vi.fn(),
        expand: vi.fn(),
        close: vi.fn(),
        BackButton: {
          show: vi.fn(),
          hide: vi.fn(),
          onClick: vi.fn(),
          offClick: vi.fn(),
        },
      },
    };
    localStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    markFlyMateReady();
    resetTelemetryForTests();
    vi.unstubAllGlobals();
  });

  it("sends a bounded report with Telegram auth outside the body", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 202 })));

    await reportClientError({
      kind: "api_network_error",
      message: "failed https://x.test/?token=private",
      path: "/api/v1/subscriptions?hash=signed",
      status: 0,
    });

    const [, options] = vi.mocked(fetch).mock.calls[0];
    const headers = new Headers(options?.headers);
    const body = String(options?.body);
    expect(headers.get("Authorization")).toBe("tma signed-init-data");
    expect(body).not.toContain("private");
    expect(body).not.toContain("signed-init-data");
    expect(body).toContain('"telegram_platform":"android"');
  });

  it("keeps a failed report and flushes it after connectivity recovers", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn()
        .mockRejectedValueOnce(new TypeError("offline"))
        .mockResolvedValueOnce(new Response(null, { status: 202 })),
    );

    await reportClientError({ kind: "resource_error", message: "asset failed" });
    expect(localStorage.getItem("flymate:pending-client-errors")).toContain("asset failed");

    await flushClientErrors();

    expect(fetch).toHaveBeenCalledTimes(2);
    expect(localStorage.getItem("flymate:pending-client-errors")).toBe("[]");
  });

  it("reports when the app never reaches its ready state", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 202 })));

    installGlobalTelemetry(50);
    await vi.advanceTimersByTimeAsync(50);

    expect(fetch).toHaveBeenCalledOnce();
    expect(String(vi.mocked(fetch).mock.calls[0][1]?.body)).toContain("bootstrap_timeout");
  });
});
