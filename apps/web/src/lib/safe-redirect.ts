/**
 * Validates a post-auth redirect target from an untrusted `next` query param.
 *
 * Only accepts same-origin, absolute paths ("/jobs") — rejects protocol-relative
 * ("//evil.com") and any external URL, so a crafted sign-in link can't redirect
 * a freshly authenticated user off-site.
 */
export function safeRedirectPath(
  next: string | null,
  fallback = "/jobs",
): string {
  if (!next || !next.startsWith("/") || next.startsWith("//")) {
    return fallback;
  }
  return next;
}
