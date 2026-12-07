import type { AuthResponse, ProblemDetail } from "./types";

export const DEFAULT_API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function getWebSocketUrl(path: string, token: string): string {
  const configuredWs = process.env.NEXT_PUBLIC_WS_URL;
  const httpBase = DEFAULT_API_BASE_URL.replace(/\/$/, "");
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

export interface ApiClientConfig {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  onUnauthorized?: () => void;
}

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 11)}`;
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

  let accessToken: string | null = null;
  let refreshPromise: Promise<string | null> | null = null;
  let onUnauthorizedCallback = config.onUnauthorized ?? null;

  function setAccessToken(token: string | null): void {
    accessToken = token;
  }

  function getAccessToken(): string | null {
    return accessToken;
  }

  function setOnUnauthorized(handler: (() => void) | null): void {
    onUnauthorizedCallback = handler;
  }

  async function refreshAccessToken(): Promise<string | null> {
    if (refreshPromise) {
      return refreshPromise;
    }

    refreshPromise = (async () => {
      try {
        const res = await fetchImpl(`${baseUrl}/auth/refresh`, {
          method: "POST",
          credentials: "include",
        });
        if (!res.ok) {
          accessToken = null;
          onUnauthorizedCallback?.();
          return null;
        }
        const data = (await res.json()) as AuthResponse;
        accessToken = data.access_token;
        return accessToken;
      } catch {
        accessToken = null;
        onUnauthorizedCallback?.();
        return null;
      } finally {
        refreshPromise = null;
      }
    })();

    return refreshPromise;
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
      const newToken = await refreshAccessToken();
      if (newToken) {
        response = await executeFetch(newToken);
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
    refreshAccessToken,
    request,
  };
}

export const apiClient = createApiClient();
