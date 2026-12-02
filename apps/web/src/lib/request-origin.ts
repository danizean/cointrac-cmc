/**
 * Same-origin check for state-changing auth routes.
 * Browsers attach Origin on POST. A missing or foreign Origin is rejected.
 */
export function isSameOriginWrite(request: Request): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site === "cross-site") return false;

  const origin = request.headers.get("origin");
  // Embedded browsers send the literal Origin "null" on a same-origin form POST.
  // Sec-Fetch-Site is set by the browser and is not a header a page can forge.
  if (!origin || origin === "null") return site === "same-origin";

  try {
    return new URL(origin).origin === new URL(request.url).origin;
  } catch {
    return false;
  }
}

export function clientAddressKey(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ?? "";
  if (/^[0-9a-fA-F:.]+$/.test(forwarded) && forwarded.length <= 64) return forwarded;
  const realIp = request.headers.get("x-real-ip")?.trim() ?? "";
  if (/^[0-9a-fA-F:.]+$/.test(realIp) && realIp.length <= 64) return realIp;
  return "unknown";
}
