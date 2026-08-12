import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClient, ApiError } from "./api";
import { reportClientError } from "./telemetry";


vi.mock("./telemetry", () => ({ reportClientError: vi.fn() }));


describe("ApiClient", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
    vi.mocked(reportClientError).mockReset();
  });

  it("sends Telegram initData in the authorization header", async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify({ user_id: 1 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const client = new ApiClient("signed-init-data");
    await client.me();

    const [, options] = vi.mocked(fetch).mock.calls[0];
    const headers = new Headers(options?.headers);
    expect(headers.get("Authorization")).toBe("tma signed-init-data");
  });

  it("surfaces backend detail messages", async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify({ detail: "Unknown origin" }), {
        status: 422,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const client = new ApiClient("signed-init-data");
    await expect(client.subscriptions()).rejects.toEqual(
      new ApiError("Unknown origin", 422),
    );
  });

  it("exposes refresh and persisted price history endpoints", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: 7 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }))
      .mockResolvedValueOnce(new Response("[]", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }));
    const client = new ApiClient("signed-init-data");
    await client.refreshSubscription(7);
    await client.priceHistory(7);
    expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain("/subscriptions/7/refresh");
    expect(String(vi.mocked(fetch).mock.calls[1][0])).toContain("/subscriptions/7/history");
  });

  it("reports user-visible network and server failures", async () => {
    vi.mocked(fetch)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Unavailable" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }));
    const client = new ApiClient("signed-init-data");

    await expect(client.me()).rejects.toEqual(new ApiError("Failed to fetch", 0));
    await expect(client.me()).rejects.toEqual(new ApiError("Unavailable", 503));

    expect(reportClientError).toHaveBeenCalledTimes(2);
    expect(vi.mocked(reportClientError).mock.calls[0][0].kind).toBe("api_network_error");
    expect(vi.mocked(reportClientError).mock.calls[1][0].status).toBe(503);
  });
});
