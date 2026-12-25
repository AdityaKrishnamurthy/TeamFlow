import { describe, expect, it, vi } from "vitest";

import { ApiError, createApiClient } from "@/lib/api/client";
import { isAllowedProxyOrigin, rewriteSetCookieForProxy } from "@/lib/api/proxy";

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": status >= 400 ? "application/problem+json" : "application/json",
      ...headers,
    },
  });
}

describe("createApiClient", () => {
  it("deduplicates concurrent 401 refresh calls to a single /auth/refresh request", async () => {
    let refreshCount = 0;
    const seenAuthHeaders: string[] = [];

    const mockFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const auth =
        init?.headers && !(init.headers instanceof Headers)
          ? (init.headers as Record<string, string>).Authorization
          : undefined;

      if (url.endsWith("/auth/refresh")) {
        refreshCount += 1;
        await new Promise((resolve) => setTimeout(resolve, 20));
        return jsonResponse({
          access_token: "fresh-token-2",
          token_type: "bearer",
          expires_in: 900,
          user: { id: "u1", email: "a@b.com", name: "A", created_at: "2026-01-01T00:00:00Z" },
        });
      }

      seenAuthHeaders.push(auth ?? "");
      if (auth === "Bearer stale-token-1") {
        return jsonResponse({ detail: "Token expired", title: "Token expired" }, 401);
      }
      return jsonResponse({ ok: true, path: url });
    });

    const client = createApiClient({
      baseUrl: "http://api.test",
      fetchFn: mockFetch,
    });
    client.setAccessToken("stale-token-1");

    const results = await Promise.all([
      client.request<{ ok: boolean }>("/projects"),
      client.request<{ ok: boolean }>("/projects/1"),
      client.request<{ ok: boolean }>("/users/me"),
      client.request<{ ok: boolean }>("/projects/1/members"),
      client.request<{ ok: boolean }>("/projects/1/tasks"),
    ]);

    expect(refreshCount).toBe(1);
    expect(results.every((r) => r.data.ok)).toBe(true);
    expect(client.getAccessToken()).toBe("fresh-token-2");
    expect(seenAuthHeaders.filter((h) => h === "Bearer fresh-token-2")).toHaveLength(5);
  });

  it("preserves the same Idempotency-Key across a 401 refresh retry", async () => {
    const idempotencyKeys: string[] = [];

    const mockFetch: typeof fetch = vi.fn(async (input, init) => {
      const url = String(input);
      const headers = (init?.headers ?? {}) as Record<string, string>;

      if (url.endsWith("/auth/refresh")) {
        return jsonResponse({
          access_token: "renewed-token",
          token_type: "bearer",
          expires_in: 900,
          user: { id: "u1", email: "a@b.com", name: "A", created_at: "2026-01-01T00:00:00Z" },
        });
      }

      idempotencyKeys.push(headers["Idempotency-Key"]);
      if (headers.Authorization === "Bearer expired") {
        return jsonResponse({ detail: "Expired" }, 401);
      }
      return jsonResponse({ id: "proj-1" }, 201);
    });

    const client = createApiClient({ baseUrl: "http://api.test", fetchFn: mockFetch });
    client.setAccessToken("expired");

    const res = await client.request<{ id: string }>("/projects", {
      method: "POST",
      body: { name: "Test" },
      idempotent: true,
    });

    expect(res.status).toBe(201);
    expect(idempotencyKeys).toHaveLength(2);
    expect(idempotencyKeys[0]).toBeTruthy();
    expect(idempotencyKeys[0]).toBe(idempotencyKeys[1]);
  });

  it("clears token and fires onUnauthorized when refresh returns 401", async () => {
    const onUnauthorized = vi.fn();
    const mockFetch: typeof fetch = vi.fn(async () =>
      jsonResponse({ detail: "Refresh revoked", title: "Invalid refresh" }, 401),
    );

    const client = createApiClient({
      baseUrl: "http://api.test",
      fetchFn: mockFetch,
      onUnauthorized,
    });
    client.setAccessToken("expired");

    await expect(client.request("/projects")).rejects.toBeInstanceOf(ApiError);
    expect(client.getAccessToken()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("does not clear session or call onUnauthorized on transient 503 or network error", async () => {
    const onUnauthorized = vi.fn();
    const mockFetch: typeof fetch = vi.fn(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return jsonResponse({ detail: "Backend waking up", title: "Service Unavailable" }, 503);
      }
      return jsonResponse({ detail: "Expired" }, 401);
    });

    const client = createApiClient({
      baseUrl: "http://api.test",
      fetchFn: mockFetch,
      onUnauthorized,
      transientRetryDelaysMs: [0],
    });
    client.setAccessToken("existing-token");

    const refreshResult = await client.refreshSession({ retryTransient: false });
    expect(refreshResult.status).toBe("transient_error");
    expect(client.getAccessToken()).toBe("existing-token");
    expect(onUnauthorized).not.toHaveBeenCalled();

    // Network failure during refresh also must not log the user out
    const networkClient = createApiClient({
      baseUrl: "http://api.test",
      fetchFn: vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
      onUnauthorized,
      transientRetryDelaysMs: [0],
    });
    networkClient.setAccessToken("existing-token");

    const netResult = await networkClient.refreshSession({ retryTransient: false });
    expect(netResult.status).toBe("transient_error");
    expect(networkClient.getAccessToken()).toBe("existing-token");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("retries transient cold-start failures during startup session restore and recovers", async () => {
    let attempts = 0;
    const onUnauthorized = vi.fn();
    const mockFetch: typeof fetch = vi.fn(async () => {
      attempts += 1;
      if (attempts === 1) {
        throw new TypeError("Failed to fetch");
      }
      if (attempts === 2) {
        return jsonResponse({ detail: "Waking up" }, 503);
      }
      return jsonResponse({
        access_token: "recovered-token",
        token_type: "bearer",
        expires_in: 900,
        user: { id: "u1", email: "a@b.com", name: "Recovered", created_at: "2026-01-01T00:00:00Z" },
      });
    });

    const client = createApiClient({
      baseUrl: "http://api.test",
      fetchFn: mockFetch,
      onUnauthorized,
      transientRetryDelaysMs: [0, 0],
    });

    const result = await client.refreshSession({ retryTransient: true });
    expect(attempts).toBe(3);
    expect(result.status).toBe("ok");
    if (result.status === "ok") {
      expect(result.accessToken).toBe("recovered-token");
      expect(result.user.name).toBe("Recovered");
    }
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});

describe("same-origin proxy helpers", () => {
  it("rewrites Set-Cookie Path=/auth to /api/auth, strips Domain, and enforces SameSite=Lax", () => {
    const raw =
      "refresh_token=abc123; Domain=teamflow-api-6mwl.onrender.com; HttpOnly; Max-Age=604800; Path=/auth; SameSite=None; Secure";

    const rewrittenHttps = rewriteSetCookieForProxy(raw, { isHttps: true });
    expect(rewrittenHttps).toContain("refresh_token=abc123");
    expect(rewrittenHttps).toContain("Path=/api/auth");
    expect(rewrittenHttps).toContain("SameSite=Lax");
    expect(rewrittenHttps).toContain("HttpOnly");
    expect(rewrittenHttps).toContain("Secure");
    expect(rewrittenHttps).toContain("Max-Age=604800");
    expect(rewrittenHttps).not.toContain("Domain=");

    const rewrittenHttp = rewriteSetCookieForProxy(raw, { isHttps: false });
    expect(rewrittenHttp).toContain("Path=/api/auth");
    expect(rewrittenHttp).not.toContain("Secure");
  });

  it("allows same-origin or missing Origin headers and blocks cross-origin mutations", () => {
    expect(isAllowedProxyOrigin(null, "teamflow-ecru-phi.vercel.app")).toBe(true);
    expect(
      isAllowedProxyOrigin(
        "https://teamflow-ecru-phi.vercel.app",
        "teamflow-ecru-phi.vercel.app",
      ),
    ).toBe(true);
    expect(
      isAllowedProxyOrigin("https://evil.example.com", "teamflow-ecru-phi.vercel.app"),
    ).toBe(false);
    expect(isAllowedProxyOrigin("not-a-valid-url", "teamflow-ecru-phi.vercel.app")).toBe(false);
  });
});
