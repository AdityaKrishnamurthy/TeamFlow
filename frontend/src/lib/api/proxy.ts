/**
 * Helpers for the same-origin `/api/*` proxy route handler.
 *
 * Keeping the auth refresh cookie first-party (same origin as the Next.js app)
 * avoids third-party cookie blocking in Safari ITP, Firefox ETP, Brave, and
 * Chrome Incognito while preserving HttpOnly, Secure, and SameSite=Lax.
 */

export function rewriteSetCookieForProxy(
  rawHeader: string,
  options: { isHttps: boolean } = { isHttps: true },
): string {
  const parts = rawHeader.split(";").map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) return rawHeader;

  const [cookiePair, ...attributes] = parts;
  const rewritten: string[] = [cookiePair];
  let hasPath = false;
  let hasSameSite = false;

  for (const attr of attributes) {
    const lower = attr.toLowerCase();
    // Strip upstream Domain so the browser binds the cookie to the frontend host.
    if (lower.startsWith("domain=")) {
      continue;
    }
    if (lower.startsWith("path=")) {
      hasPath = true;
      const rawPath = attr.slice(5).trim();
      if (rawPath === "/auth" || rawPath.startsWith("/auth/")) {
        rewritten.push(`Path=/api${rawPath}`);
      } else {
        rewritten.push(attr);
      }
      continue;
    }
    if (lower.startsWith("samesite=")) {
      hasSameSite = true;
      const val = attr.slice(9).trim().toLowerCase();
      // Downgrade SameSite=None to Lax for same-origin first-party security.
      rewritten.push(val === "none" ? "SameSite=Lax" : attr);
      continue;
    }
    if (lower === "secure") {
      // Preserve Secure on HTTPS; omit only for plain-HTTP localhost development.
      if (options.isHttps) {
        rewritten.push("Secure");
      }
      continue;
    }
    rewritten.push(attr);
  }

  if (!hasPath) {
    rewritten.push("Path=/api/auth");
  }
  if (!hasSameSite) {
    rewritten.push("SameSite=Lax");
  }

  return rewritten.join("; ");
}

export function isAllowedProxyOrigin(
  originHeader: string | null,
  requestHost: string | null,
): boolean {
  if (!originHeader) {
    return true;
  }
  if (!requestHost) {
    return false;
  }
  try {
    const parsed = new URL(originHeader);
    return parsed.host.toLowerCase() === requestHost.toLowerCase();
  } catch {
    return false;
  }
}
