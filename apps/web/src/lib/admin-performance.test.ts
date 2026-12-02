import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatAgeSeconds,
  isNearQuota,
  nearestRankPercentile,
  quotaPressure,
  sharePct,
} from "./admin-performance.ts";

describe("admin performance helpers", () => {
  it("measures the higher of request and token pressure", () => {
    const pressure = quotaPressure({
      used_today_requests: 8,
      effective_daily_requests_limit: 10,
      used_today_tokens: 1000,
      effective_daily_tokens_limit: 10000,
    });
    assert.equal(pressure.requests, 0.8);
    assert.equal(pressure.tokens, 0.1);
    assert.equal(pressure.peak, 0.8);
    assert.equal(
      isNearQuota({
        used_today_requests: 8,
        effective_daily_requests_limit: 10,
        used_today_tokens: 1000,
        effective_daily_tokens_limit: 10000,
      }),
      true,
    );
  });

  it("ignores a zero cap and stays under the watch threshold", () => {
    const user = {
      used_today_requests: 0,
      effective_daily_requests_limit: 0,
      used_today_tokens: 10,
      effective_daily_tokens_limit: 100,
    };
    assert.equal(quotaPressure(user).peak, 0.1);
    assert.equal(isNearQuota(user), false);
  });

  it("uses nearest-rank percentile, matching two-sample p95", () => {
    assert.equal(nearestRankPercentile([420, 180], 95), 420);
    assert.equal(nearestRankPercentile([], 95), null);
    assert.equal(nearestRankPercentile([0, -1], 95), null);
  });

  it("returns null shares for an empty denominator", () => {
    assert.equal(sharePct(2, 8), 25);
    assert.equal(sharePct(1, 0), null);
    assert.equal(formatAgeSeconds(1_000, 6_400), 5);
  });
});