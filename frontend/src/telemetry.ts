export type ClientErrorKind =
  | "api_network_error"
  | "api_response_error"
  | "bootstrap_timeout"
  | "javascript_error"
  | "resource_error"
  | "unhandled_rejection";

export interface ClientErrorReport {
  kind: ClientErrorKind;
  message: string;
  path?: string;
  status?: number;
  stack?: string;
}

interface StoredClientError extends ClientErrorReport {
  path: string;
  session_id: string;
  telegram_platform?: string;
  telegram_version?: string;
  online: boolean;
}

const STORAGE_KEY = "flymate:pending-client-errors";
const MAX_QUEUE_SIZE = 20;
const sessionId = globalThis.crypto?.randomUUID?.() ?? Math.random().toString(36).slice(2);
let installed = false;
let ready = false;
let bootstrapTimer: number | undefined;
let flushing = false;

function sanitize(value: unknown, limit: number): string {
  const text = value instanceof Error ? value.message : String(value ?? "Unknown error");
  return text
    .replace(/([?&](?:hash|token|access_token|init_data|initData|authorization)=)[^&\s]+/gi, "$1[redacted]")
    .replace(/(\btma\s+)[^\s]+/gi, "$1[redacted]")
    .replace(/[\r\n]+/g, " ")
    .slice(0, limit);
}

function safePath(value?: string): string {
  try {
    return new URL(value ?? window.location.href, window.location.origin).pathname.slice(0, 300) || "/";
  } catch {
    return "/";
  }
}

function buildReport(report: ClientErrorReport): StoredClientError {
  const telegram = window.Telegram?.WebApp;
  return {
    kind: report.kind,
    message: sanitize(report.message, 800),
    path: safePath(report.path),
    status: report.status,
    stack: report.stack ? sanitize(report.stack, 2500) : undefined,
    session_id: sessionId,
    telegram_platform: telegram?.platform,
    telegram_version: telegram?.version,
    online: navigator.onLine,
  };
}

function readQueue(): StoredClientError[] {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    return Array.isArray(value) ? value.slice(-MAX_QUEUE_SIZE) : [];
  } catch {
    return [];
  }
}

function writeQueue(queue: StoredClientError[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(queue.slice(-MAX_QUEUE_SIZE)));
  } catch {
    // Telemetry must never break the Mini App when storage is unavailable.
  }
}

async function deliver(report: StoredClientError): Promise<void> {
  const headers = new Headers({ "Content-Type": "application/json" });
  const initData = window.Telegram?.WebApp?.initData;
  if (initData) headers.set("Authorization", `tma ${initData}`);
  const response = await fetch("/api/v1/client-errors", {
    method: "POST",
    headers,
    body: JSON.stringify(report),
    keepalive: true,
    credentials: "omit",
  });
  if (!response.ok) throw new Error(`Telemetry rejected (${response.status})`);
}

export async function reportClientError(report: ClientErrorReport): Promise<void> {
  const prepared = buildReport(report);
  try {
    await deliver(prepared);
  } catch {
    writeQueue([...readQueue(), prepared]);
  }
}

export async function flushClientErrors(): Promise<void> {
  if (flushing) return;
  flushing = true;
  try {
    const pending = readQueue();
    const remaining: StoredClientError[] = [];
    for (const report of pending) {
      try {
        await deliver(report);
      } catch {
        remaining.push(report);
      }
    }
    writeQueue(remaining);
  } finally {
    flushing = false;
  }
}

function resourcePath(target: EventTarget | null): string | undefined {
  if (target instanceof HTMLScriptElement) return safePath(target.src);
  if (target instanceof HTMLLinkElement) return safePath(target.href);
  if (target instanceof HTMLImageElement) return safePath(target.src);
  return undefined;
}

export function installGlobalTelemetry(bootstrapTimeoutMs = 12_000): void {
  if (installed) return;
  installed = true;
  window.addEventListener(
    "error",
    (event) => {
      const assetPath = resourcePath(event.target);
      if (assetPath) {
        void reportClientError({
          kind: "resource_error",
          message: `Failed to load resource: ${assetPath}`,
          path: assetPath,
        });
        return;
      }
      if (event instanceof ErrorEvent) {
        void reportClientError({
          kind: "javascript_error",
          message: event.message || "JavaScript error",
          path: event.filename,
          stack: event.error instanceof Error ? event.error.stack : undefined,
        });
      }
    },
    true,
  );
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    void reportClientError({
      kind: "unhandled_rejection",
      message: sanitize(reason, 800),
      stack: reason instanceof Error ? reason.stack : undefined,
    });
  });
  window.addEventListener("online", () => void flushClientErrors());
  void flushClientErrors();
  bootstrapTimer = window.setTimeout(() => {
    if (!ready) {
      void reportClientError({
        kind: "bootstrap_timeout",
        message: "FlyMate did not render before the bootstrap timeout",
      });
    }
  }, bootstrapTimeoutMs);
}

export function markFlyMateReady(): void {
  ready = true;
  if (bootstrapTimer !== undefined) window.clearTimeout(bootstrapTimer);
}

export function resetTelemetryForTests(): void {
  installed = false;
  ready = false;
  flushing = false;
  if (bootstrapTimer !== undefined) window.clearTimeout(bootstrapTimer);
  bootstrapTimer = undefined;
  localStorage.removeItem(STORAGE_KEY);
}
