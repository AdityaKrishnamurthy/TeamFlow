import { describe, expect, it, vi } from "vitest";

import { ApiError, createApiClient } from "@/lib/api/client";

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

  it("clears token and fires onUnauthorized when refresh fails", async () => {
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
});
