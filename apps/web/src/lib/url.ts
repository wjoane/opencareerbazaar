/**
 * Returns true only for absolute http(s) URLs. Job posting URLs come from
 * external portals (untrusted), so they must be allowlisted before being used
 * as an anchor href to avoid `javascript:`/`data:` and other script sinks.
 */
export function isSafeHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}
