/**
 * Pure helpers for the Super Admin performance board.
 * Quota pressure compares today's AI use with the effective daily cap.
 * Latency percentiles use the same nearest-rank rule as the intelligence API.
 */

export const QUOTA_WATCH_THRESHOLD = 0.8;
export const SLOW_LATENCY_MS = 2000;

export interface QuotaUsage {
  used_today_requests: number;
  effective_daily_requests_limit: number;
  used_today_tokens: number;
  effective_daily_tokens_limit: number;
}

export interface QuotaPressure {
  requests: number;
  tokens: number;
  peak: number;
}

export function quotaPressure(user: QuotaUsage): QuotaPressure {
  const requests =
    user.effective_daily_requests_limit > 0
      ? user.used_today_requests / user.effective_daily_requests_limit
      : 0;
  const tokens =
    user.effective_daily_tokens_limit > 0
      ? user.used_today_tokens / user.effective_daily_tokens_limit
      : 0;
  return { requests, tokens, peak: Math.max(requests, tokens) };
}

export function isNearQuota(user: QuotaUsage, threshold = QUOTA_WATCH_THRESHOLD): boolean {
  return quotaPressure(user).peak >= threshold;
}

export function nearestRankPercentile(samples: readonly number[], percentile: number): number | null {
  const ordered = samples.filter((value) => Number.isFinite(value) && value > 0).sort((a, b) => a - b);
  if (ordered.length === 0) return null;
  const rank = Math.max(1, Math.ceil((percentile / 100) * ordered.length));
  return ordered[Math.min(ordered.length, rank) - 1] ?? null;
}

export function sharePct(part: number, whole: number): number | null {
  if (whole <= 0) return null;
  return Math.round((10000 * part) / whole) / 100;
}

export function formatAgeSeconds(updatedAtMs: number, nowMs: number): number {
  return Math.max(0, Math.floor((nowMs - updatedAtMs) / 1000));
}
