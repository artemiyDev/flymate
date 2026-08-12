import type {
  Location,
  PriceSnapshot,
  Subscription,
  SubscriptionPayload,
  User,
} from "./types";
import { reportClientError } from "./telemetry";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
  }
}

export class ApiClient {
  constructor(
    private readonly initData: string,
    private readonly debugUserId?: number,
  ) {}

  private async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const headers = new Headers(options.headers);
    headers.set("Content-Type", "application/json");
    if (this.initData) {
      headers.set("Authorization", `tma ${this.initData}`);
    } else if (this.debugUserId) {
      headers.set("X-Debug-Telegram-User", String(this.debugUserId));
    }

    let response: Response;
    try {
      response = await fetch(`/api/v1${path}`, { ...options, headers });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Network request failed";
      void reportClientError({
        kind: "api_network_error",
        message,
        path: `/api/v1${path}`,
        status: 0,
        stack: reason instanceof Error ? reason.stack : undefined,
      });
      throw new ApiError(message, 0);
    }
    if (!response.ok) {
      let message = `Request failed (${response.status})`;
      try {
        const payload = (await response.json()) as { detail?: string | unknown[] };
        if (typeof payload.detail === "string") message = payload.detail;
      } catch {
        // Keep the status-based fallback for non-JSON proxy errors.
      }
      if (response.status === 401 || response.status >= 500) {
        void reportClientError({
          kind: "api_response_error",
          message,
          path: `/api/v1${path}`,
          status: response.status,
        });
      }
      throw new ApiError(message, response.status);
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  authenticate(): Promise<User> {
    return this.request<User>("/auth/telegram", { method: "POST" });
  }

  me(): Promise<User> {
    return this.request<User>("/me");
  }

  updateSettings(values: Partial<Pick<User, "language" | "notifications_enabled">>): Promise<User> {
    return this.request<User>("/me/settings", {
      method: "PATCH",
      body: JSON.stringify(values),
    });
  }

  subscriptions(): Promise<Subscription[]> {
    return this.request<Subscription[]>("/subscriptions");
  }

  createSubscription(values: SubscriptionPayload): Promise<Subscription> {
    return this.request<Subscription>("/subscriptions", {
      method: "POST",
      body: JSON.stringify(values),
    });
  }

  updateSubscription(id: number, values: Partial<SubscriptionPayload>): Promise<Subscription> {
    return this.request<Subscription>(`/subscriptions/${id}`, {
      method: "PATCH",
      body: JSON.stringify(values),
    });
  }

  refreshSubscription(id: number): Promise<Subscription> {
    return this.request<Subscription>(`/subscriptions/${id}/refresh`, { method: "POST" });
  }

  priceHistory(id: number): Promise<PriceSnapshot[]> {
    return this.request<PriceSnapshot[]>(`/subscriptions/${id}/history`);
  }

  deleteSubscription(id: number): Promise<void> {
    return this.request<void>(`/subscriptions/${id}`, { method: "DELETE" });
  }

  searchLocations(query: string): Promise<Location[]> {
    return this.request<Location[]>(`/locations/search?q=${encodeURIComponent(query)}`);
  }
}
