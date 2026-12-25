import { NextRequest, NextResponse } from "next/server";

import { isAllowedProxyOrigin, rewriteSetCookieForProxy } from "@/lib/api/proxy";

const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "authorization",
  "content-type",
  "cookie",
  "idempotency-key",
  "if-match",
  "x-request-id",
] as const;

const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "etag",
  "x-request-id",
  "ratelimit-limit",
  "ratelimit-remaining",
  "ratelimit-reset",
  "retry-after",
  "idempotency-replayed",
  "cache-control",
] as const;

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function getUpstreamBaseUrl(): string {
  const configured =
    process.env.API_UPSTREAM_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000";
  return configured.replace(/\/$/, "");
}

async function handleProxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  const { path } = await context.params;

  if (MUTATING_METHODS.has(request.method.toUpperCase())) {
    const origin = request.headers.get("origin");
    const host =
      request.headers.get("x-forwarded-host") ??
      request.headers.get("host") ??
      request.nextUrl.host;
    if (!isAllowedProxyOrigin(origin, host)) {
      return NextResponse.json(
        {
          type: "https://teamflow.dev/problems/origin-not-allowed",
          title: "Origin not allowed",
          status: 403,
          detail: "Cross-origin state-changing request rejected.",
        },
        {
          status: 403,
          headers: { "Content-Type": "application/problem+json" },
        },
      );
    }
  }

  const upstreamBase = getUpstreamBaseUrl();
  const joinedPath = path.map((segment) => encodeURIComponent(segment)).join("/");
  const upstreamUrl = `${upstreamBase}/${joinedPath}${request.nextUrl.search}`;

  const upstreamHeaders = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) {
      upstreamHeaders.set(name, value);
    }
  }

  const forwardedFor = request.headers.get("x-forwarded-for");
  if (forwardedFor) {
    upstreamHeaders.set("x-forwarded-for", forwardedFor);
  }

  const hasBody = !["GET", "HEAD"].includes(request.method.toUpperCase());
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(upstreamUrl, {
      method: request.method,
      headers: upstreamHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      {
        type: "https://teamflow.dev/problems/upstream-unavailable",
        title: "API unavailable",
        status: 503,
        detail: "The TeamFlow API is currently unreachable or waking up. Please retry shortly.",
      },
      {
        status: 503,
        headers: { "Content-Type": "application/problem+json" },
      },
    );
  }

  const responseHeaders = new Headers();
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    const value = upstreamResponse.headers.get(name);
    if (value) {
      responseHeaders.set(name, value);
    }
  }

  const proto =
    request.headers.get("x-forwarded-proto") ??
    request.nextUrl.protocol.replace(":", "");
  const isHttps = proto === "https";

  const setCookies =
    typeof upstreamResponse.headers.getSetCookie === "function"
      ? upstreamResponse.headers.getSetCookie()
      : [];

  for (const cookieHeader of setCookies) {
    responseHeaders.append(
      "set-cookie",
      rewriteSetCookieForProxy(cookieHeader, { isHttps }),
    );
  }

  if (upstreamResponse.status === 204 || upstreamResponse.status === 304) {
    return new NextResponse(null, {
      status: upstreamResponse.status,
      headers: responseHeaders,
    });
  }

  const responseBody = await upstreamResponse.arrayBuffer();
  return new NextResponse(responseBody, {
    status: upstreamResponse.status,
    headers: responseHeaders,
  });
}

export const GET = handleProxy;
export const POST = handleProxy;
export const PUT = handleProxy;
export const PATCH = handleProxy;
export const DELETE = handleProxy;
export const OPTIONS = handleProxy;
