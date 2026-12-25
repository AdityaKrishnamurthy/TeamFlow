import type { AuthResponse, ProblemDetail, User } from "./types";

const CONFIGURED_API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const DEFAULT_API_BASE_URL =
  typeof window !== "undefined" &&
  process.env.NEXT_PUBLIC_API_PROXY_DISABLED !== "true"
    ? "/api"
    : CONFIGURED_API_URL;

export function getWebSocketUrl(path: string, token: string): string {
  const configuredWs = process.env.NEXT_PUBLIC_WS_URL;
  const httpBase = CONFIGURED_API_URL.replace(/\/$/, "");
  const wsBase = configuredWs
    ? configuredWs.replace(/\/$/, "")
    : httpBase.replace(/^http:\/\//i, "ws://").replace(/^https:\/\//i, "wss://");
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${wsBase}${normalizedPath}?token=${encodeURIComponent(token)}`;
}

export class ApiError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail: string;
  readonly type: string;
  readonly requestId?: string;
  readonly current?: unknown;
  readonly errors?: ProblemDetail["errors"];
  readonly retryAfter?: number;

  constructor(status: number, problem: ProblemDetail, retryAfter?: number) {
    const detail = problem.detail ?? problem.title ?? `Request failed with status ${status}`;
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.title = problem.title ?? "Error";
    this.detail = detail;
    this.type = problem.type ?? "about:blank";
    this.requestId = problem.request_id;
    this.current = problem.current;
    this.errors = problem.errors;
    this.retryAfter = retryAfter;
  }
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  idempotent?: boolean;
  skipAuth?: boolean;
  skipAuthRetry?: boolean;
  signal?: AbortSignal;
}

export interface ApiResponse<T> {
  data: T;
  status: number;
  headers: Headers;
}

export type RefreshSessionResult =
  | { status: "ok"; accessToken: string; user: User }
  | { status: "unauthenticated" }
  | { status: "transient_error"; message: string; statusCode?: number };

export type AuthSyncEvent =
  | { type: "auth:refreshed"; accessToken: string; user: User; timestamp: number }
  | { type: "auth:logout"; timestamp: number };

export interface ApiClientConfig {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  onUnauthorized?: () => void;
  /** Delays (ms) between retries when /auth/refresh hits a transient/cold-start error. */
  transientRetryDelaysMs?: number[];
  /** Disable BroadcastChannel/Web Locks cross-tab sync (useful in isolated unit tests). */
  enableCrossTabSync?: boolean;
}

const AUTH_CHANNEL_NAME = "teamflow-auth-sync";
const AUTH_REFRESH_LOCK_NAME = "teamflow-auth-refresh";
const CROSS_TAB_FRESH_WINDOW_MS = 4000;
const DEFAULT_TRANSIENT_RETRY_DELAYS_MS = [1500, 3500];

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 11)}`;
}

function sleep(ms: number): Promise<void> {
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isConfirmedAuthFailure(status: number): boolean {
  return status === 401 || status === 403;
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const retryHeader = response.headers.get("retry-after");
  const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : undefined;
  const retryAfter = Number.isFinite(parsedRetry) ? parsedRetry : undefined;

  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("json")) {
    try {
      const payload = (await response.json()) as ProblemDetail;
      return new ApiError(response.status, payload, retryAfter);
    } catch {
      // Fall back to plain status error
    }
  }
  return new ApiError(
    response.status,
    {
      title: response.statusText || "Request failed",
      detail: response.statusText || `HTTP ${response.status}`,
      status: response.status,
    },
    retryAfter,
  );
}

export function createApiClient(config: ApiClientConfig = {}) {
  const baseUrl = (config.baseUrl ?? DEFAULT_API_BASE_URL).replace(/\/$/, "");
  const fetchImpl =
    config.fetchFn ??
    ((input: RequestInfo | URL, init?: RequestInit) => globalThis.fetch(input, init));
  const transientRetryDelaysMs =
    config.transientRetryDelaysMs ?? DEFAULT_TRANSIENT_RETRY_DELAYS_MS;
  const crossTabEnabled =
    config.enableCrossTabSync ?? (typeof window !== "undefined" && !config.fetchFn);

  let accessToken: string | null = null;
  let lastRefreshedUser: User | null = null;
  let lastRefreshedAt = 0;
  let refreshPromise: Promise<RefreshSessionResult> | null = null;
  let onUnauthorizedCallback = config.onUnauthorized ?? null;
  const authListeners = new Set<(event: AuthSyncEvent) => void>();

  let broadcastChannel: BroadcastChannel | null = null;
  if (crossTabEnabled && typeof BroadcastChannel !== "undefined") {
    try {
      broadcastChannel = new BroadcastChannel(AUTH_CHANNEL_NAME);
      broadcastChannel.onmessage = (msg: MessageEvent<AuthSyncEvent>) => {
        const event = msg.data;
        if (!event || typeof event !== "object") return;
        if (event.type === "auth:refreshed") {
          accessToken = event.accessToken;
          lastRefreshedUser = event.user;
          lastRefreshedAt = event.timestamp;
        } else if (event.type === "auth:logout") {
          accessToken = null;
          lastRefreshedUser = null;
          lastRefreshedAt = 0;
        }
        for (const listener of authListeners) {
          listener(event);
        }
      };
    } catch {
      broadcastChannel = null;
    }
  }

  function postAuthEvent(event: AuthSyncEvent): void {
    try {
      broadcastChannel?.postMessage(event);
    } catch {
      // Ignore closed or unavailable channel
    }
  }

  function setAccessToken(token: string | null): void {
    accessToken = token;
    if (!token) {
      lastRefreshedUser = null;
      lastRefreshedAt = 0;
    }
  }

  function getAccessToken(): string | null {
    return accessToken;
  }

  function setOnUnauthorized(handler: (() => void) | null): void {
    onUnauthorizedCallback = handler;
  }

  function subscribeAuthEvents(listener: (event: AuthSyncEvent) => void): () => void {
    authListeners.add(listener);
    return () => {
      authListeners.delete(listener);
    };
  }

  function notifyLogout(): void {
    accessToken = null;
    lastRefreshedUser = null;
    lastRefreshedAt = 0;
    postAuthEvent({ type: "auth:logout", timestamp: Date.now() });
  }

  async function executeSingleRefreshAttempt(): Promise<RefreshSessionResult> {
    try {
      const res = await fetchImpl(`${baseUrl}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });

      if (isConfirmedAuthFailure(res.status)) {
        accessToken = null;
        lastRefreshedUser = null;
        lastRefreshedAt = 0;
        onUnauthorizedCallback?.();
        return { status: "unauthenticated" };
      }

      if (!res.ok) {
        return {
          status: "transient_error",
          statusCode: res.status,
          message:
            res.status >= 500
              ? "The TeamFlow server is waking up or temporarily unavailable. Your session is still intact."
              : `Temporary error (${res.status}) while verifying your session.`,
        };
      }

      const data = (await res.json()) as AuthResponse;
      accessToken = data.access_token;
      lastRefreshedUser = data.user;
      lastRefreshedAt = Date.now();
      postAuthEvent({
        type: "auth:refreshed",
        accessToken: data.access_token,
        user: data.user,
        timestamp: lastRefreshedAt,
      });
      return {
        status: "ok",
        accessToken: data.access_token,
        user: data.user,
      };
    } catch {
      return {
        status: "transient_error",
        message:
          "Could not reach the TeamFlow server to verify your session. It may still be waking up.",
      };
    }
  }

  async function runRefreshWithRetries(retryTransient: boolean): Promise<RefreshSessionResult> {
    const delays = retryTransient ? transientRetryDelaysMs : [];
    let result = await executeSingleRefreshAttempt();

    for (const delayMs of delays) {
      if (result.status !== "transient_error") {
        break;
      }
      await sleep(delayMs);
      result = await executeSingleRefreshAttempt();
    }

    return result;
  }

  async function refreshSession(
    options: { retryTransient?: boolean } = {},
  ): Promise<RefreshSessionResult> {
    if (refreshPromise) {
      return refreshPromise;
    }

    const retryTransient = options.retryTransient ?? false;
    const startedAt = Date.now();

    const performLockedRefresh = async (): Promise<RefreshSessionResult> => {
      // If another tab just refreshed while we waited for the lock, adopt its token
      // instead of replaying the already-rotated cookie.
      if (
        accessToken &&
        lastRefreshedUser &&
        lastRefreshedAt >= startedAt - CROSS_TAB_FRESH_WINDOW_MS
      ) {
        return {
          status: "ok",
          accessToken,
          user: lastRefreshedUser,
        };
      }
      return runRefreshWithRetries(retryTransient);
    };

    refreshPromise = (async () => {
      try {
        if (
          crossTabEnabled &&
          typeof navigator !== "undefined" &&
          navigator.locks &&
          typeof navigator.locks.request === "function"
        ) {
          return await navigator.locks.request(AUTH_REFRESH_LOCK_NAME, performLockedRefresh);
        }
        return await performLockedRefresh();
      } finally {
        refreshPromise = null;
      }
    })();

    return refreshPromise;
  }

  async function refreshAccessToken(): Promise<string | null> {
    const result = await refreshSession({ retryTransient: false });
    return result.status === "ok" ? result.accessToken : null;
  }

  async function request<T>(
    path: string,
    options: ApiRequestOptions = {},
  ): Promise<ApiResponse<T>> {
    const method = options.method ?? "GET";
    const normalizedPath = path.startsWith("/") ? path : `/${path}`;
    const url = `${baseUrl}${normalizedPath}`;

    const baseHeaders: Record<string, string> = {
      Accept: "application/json",
      ...options.headers,
    };

    const hasBody = options.body !== undefined;
    if (hasBody && !baseHeaders["Content-Type"]) {
      baseHeaders["Content-Type"] = "application/json";
    }
    if (options.idempotent && !baseHeaders["Idempotency-Key"]) {
      baseHeaders["Idempotency-Key"] = generateIdempotencyKey();
    }

    const executeFetch = async (tokenOverride?: string | null): Promise<Response> => {
      const headers: Record<string, string> = { ...baseHeaders };
      const activeToken = tokenOverride === undefined ? accessToken : tokenOverride;
      if (!options.skipAuth && activeToken && !headers.Authorization) {
        headers.Authorization = `Bearer ${activeToken}`;
      }
      return fetchImpl(url, {
        method,
        headers,
        body: hasBody ? JSON.stringify(options.body) : undefined,
        credentials: "include",
        signal: options.signal,
      });
    };

    let response = await executeFetch();

    const shouldAttemptRefresh =
      response.status === 401 &&
      !options.skipAuth &&
      !options.skipAuthRetry &&
      !normalizedPath.startsWith("/auth/");

    if (shouldAttemptRefresh) {
      const refreshResult = await refreshSession({ retryTransient: false });
      if (refreshResult.status === "ok") {
        response = await executeFetch(refreshResult.accessToken);
      } else if (refreshResult.status === "transient_error") {
        throw new ApiError(refreshResult.statusCode ?? 503, {
          title: "Session verification unavailable",
          detail: refreshResult.message,
          status: refreshResult.statusCode ?? 503,
        });
      }
    }

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    if (response.status === 204) {
      return {
        data: undefined as T,
        status: response.status,
        headers: response.headers,
      };
    }

    const data = (await response.json()) as T;
    return {
      data,
      status: response.status,
      headers: response.headers,
    };
  }

  return {
    setAccessToken,
    getAccessToken,
    setOnUnauthorized,
    subscribeAuthEvents,
    notifyLogout,
    refreshSession,
    refreshAccessToken,
    request,
  };
}

export const apiClient = createApiClient();
