import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildContentSecurityPolicy } from "./content-security-policy.ts";
import { allowWindow } from "./demo-rate-limit.ts";
import { isBlockedDemoMutation, isDemoAccount } from "./demo-policy.ts";
import { isSameOriginWrite } from "./request-origin.ts";

describe("demo account policy", () => {
  it("matches the configured demo email only", () => {
    assert.equal(isDemoAccount("Demo@cointrac.xyz", "demo@cointrac.xyz"), true);
    assert.equal(isDemoAccount("user@cointrac.xyz", "demo@cointrac.xyz"), false);
    assert.equal(isDemoAccount("demo@cointrac.xyz", ""), false);
  });

  it("blocks account and admin mutations, and allows market scans", () => {
    assert.equal(isBlockedDemoMutation("POST", ["v1", "keys"]), true);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "keys", "abc", "revoke"]), true);
    assert.equal(isBlockedDemoMutation("PATCH", ["v1", "auth", "profile"]), true);
    assert.equal(isBlockedDemoMutation("GET", ["v1", "admin", "ai", "overview"]), true);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "hidden-gems", "watchlist"]), true);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "hidden-gems", "configs"]), true);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "hidden-gems", "alerts", "test-telegram"]), true);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "hidden-gems", "scans"]), false);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "intelligence", "market-overview"]), false);
    assert.equal(isBlockedDemoMutation("POST", ["v1", "ai", "chat"]), false);
    assert.equal(isBlockedDemoMutation("GET", ["v1", "keys"]), false);
  });
});

describe("same-origin writes", () => {
  it("accepts a matching Origin and rejects cross-site or missing Origin", () => {
    const same = new Request("https://cointrac.xyz/api/auth/demo", {
      method: "POST",
      headers: { origin: "https://cointrac.xyz", "sec-fetch-site": "same-origin" },
    });
    const foreign = new Request("https://cointrac.xyz/api/auth/demo", {
      method: "POST",
      headers: { origin: "https://evil.example", "sec-fetch-site": "cross-site" },
    });
    const bare = new Request("https://cointrac.xyz/api/auth/demo", { method: "POST" });
    const opaqueSameOrigin = new Request("https://cointrac.xyz/auth/signout", {
      method: "POST",
      headers: { origin: "null", "sec-fetch-site": "same-origin" },
    });
    const opaqueCrossSite = new Request("https://cointrac.xyz/auth/signout", {
      method: "POST",
      headers: { origin: "null", "sec-fetch-site": "cross-site" },
    });
    assert.equal(isSameOriginWrite(same), true);
    assert.equal(isSameOriginWrite(foreign), false);
    assert.equal(isSameOriginWrite(bare), false);
    assert.equal(isSameOriginWrite(opaqueSameOrigin), true);
    assert.equal(isSameOriginWrite(opaqueCrossSite), false);
  });
});

describe("demo sign-in window", () => {
  it("allows a burst up to the limit and then blocks", () => {
    const store = new Map<string, number[]>();
    for (let i = 0; i < 3; i += 1) {
      assert.equal(allowWindow(store, "1.1.1.1", 1_000, 3, 60_000), true);
    }
    assert.equal(allowWindow(store, "1.1.1.1", 1_000, 3, 60_000), false);
    assert.equal(allowWindow(store, "1.1.1.1", 61_000, 3, 60_000), true);
  });
});

describe("content security policy", () => {
  it("pins scripts to a nonce and omits eval in production", () => {
    const policy = buildContentSecurityPolicy("abc123", { https: true, allowEval: false });
    assert.match(policy, /script-src 'self' 'nonce-abc123' 'strict-dynamic'/);
    assert.equal(policy.includes("unsafe-eval"), false);
    assert.match(policy, /upgrade-insecure-requests/);
    assert.match(policy, /frame-ancestors 'none'/);
  });
});
