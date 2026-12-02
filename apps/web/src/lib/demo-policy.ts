const WRITE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export function isDemoAccount(
  email: string | null | undefined,
  demoEmail: string | null | undefined,
): boolean {
  const demo = demoEmail?.trim().toLowerCase() ?? "";
  const current = email?.trim().toLowerCase() ?? "";
  return demo.length > 0 && current === demo;
}

/**
 * The shared demo session may run market, scan, and AI reads.
 * It cannot mint or revoke keys, edit the profile, change watchlists
 * or alert configs, or call the admin API.
 */
export function isBlockedDemoMutation(method: string, path: string[]): boolean {
  if (path[0] !== "v1" || path.length < 2) return false;
  const area = path[1];
  if (area === "admin") return true;
  if (!WRITE_METHODS.has(method.toUpperCase())) return false;
  if (area === "keys") return true;
  if (area === "auth" && path[2] === "profile") return true;
  if (area === "hidden-gems") {
    const leaf = path[2] ?? "";
    return leaf === "configs" || leaf === "watchlist" || leaf === "alerts";
  }
  return false;
}
