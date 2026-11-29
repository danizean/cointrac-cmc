import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  ALL_DISCLAIMER_CONTEXTS,
  COMPACT_DISCLAIMER,
  disclaimerContextForTool,
  MODULE_DISCLOSURES,
  PRIMARY_DISCLAIMER,
} from "./disclaimers.ts";

describe("TradingDisclaimer centralized configuration", () => {
  it("preserves the exact verbatim primary and compact disclaimers", () => {
    assert.equal(
      PRIMARY_DISCLAIMER.en,
      "CoinTrac provides experimental cryptocurrency market intelligence based on available market data. Its analysis, rankings, and signals are for informational purposes only and do not constitute financial or investment advice. Always conduct independent research and manage your own risk.",
    );
    assert.equal(
      COMPACT_DISCLAIMER.en,
      "Informational analysis only — not financial advice. Verify independently and manage your own risk.",
    );
    assert.ok(PRIMARY_DISCLAIMER.id.length > 40);
    assert.ok(COMPACT_DISCLAIMER.id.length > 20);
  });

  it("defines bilingual disclosures for all 5 required modules with key risk concepts", () => {
    assert.deepEqual(ALL_DISCLAIMER_CONTEXTS, [
      "hidden_gems",
      "market_scanner",
      "trading_signal",
      "ai_analysis",
      "entry_validation",
    ]);

    for (const ctx of ALL_DISCLAIMER_CONTEXTS) {
      for (const locale of ["en", "id"] as const) {
        const block = MODULE_DISCLOSURES[ctx][locale];
        assert.ok(block.title.length > 5);
        assert.ok(block.summary.length > 15);
        assert.ok(block.points.length >= 3, `${ctx}.${locale} should contain >=3 points`);
      }
    }

    const hg = MODULE_DISCLOSURES.hidden_gems.en.points.join(" ");
    assert.match(hg, /not guaranteed/i);
    assert.match(hg, /slippage/i);
    assert.match(hg, /limited historical data/i);

    const scanner = MODULE_DISCLOSURES.market_scanner.en.points.join(" ");
    assert.match(scanner, /change rapidly/i);
    assert.match(scanner, /trading opportunity/i);

    const sig = MODULE_DISCLOSURES.trading_signal.en.points.join(" ");
    assert.match(sig, /not buy or sell instructions/i);
    assert.match(sig, /independently validate/i);

    const ai = MODULE_DISCLOSURES.ai_analysis.en.points.join(" ");
    assert.match(ai, /incomplete or incorrect/i);
    assert.match(ai, /verified facts/i);

    const entry = MODULE_DISCLOSURES.entry_validation.en.points.join(" ");
    assert.match(entry, /conditional/i);
    assert.match(entry, /WAIT is a valid outcome/);
    assert.match(entry, /guaranteed or risk-free/i);
  });

  it("maps tools deterministically to contextual disclosures", () => {
    assert.equal(disclaimerContextForTool("list_hidden_gem_candidates"), "hidden_gems");
    assert.equal(disclaimerContextForTool("get_hidden_gem_detail"), "hidden_gems");
    assert.equal(disclaimerContextForTool("get_hidden_gem_quality_stats"), "hidden_gems");
    assert.equal(disclaimerContextForTool("analyze_momentum"), "trading_signal");
    assert.equal(disclaimerContextForTool("analyze_market_regime"), "trading_signal");
    assert.equal(disclaimerContextForTool("analyze_derivatives"), "trading_signal");
    assert.equal(disclaimerContextForTool("analyze_asset"), "entry_validation");
    assert.equal(disclaimerContextForTool("get_historical_performance"), "entry_validation");
    assert.equal(disclaimerContextForTool("scan_market_movers"), "market_scanner");
    assert.equal(disclaimerContextForTool("detect_market_anomalies"), "market_scanner");
  });

  it("wires reusable TradingDisclaimer across global and module UI surfaces with accessibility hooks", () => {
    const component = readFileSync(
      new URL("../components/trading-disclaimer.tsx", import.meta.url),
      "utf8",
    );
    assert.equal(component.includes("aria-expanded={expanded}"), true);
    assert.equal(component.includes("aria-controls={detailsId}"), true);
    assert.equal(component.includes('href="/terms#risk-disclosure"'), true);

    const checks: Array<[string, string]> = [
      ["../components/site-footer.tsx", 'variant="global"'],
      ["../components/workspace/workspace-shell.tsx", 'variant="global"'],
      ["../components/marketing/legal-view.tsx", 'variant="detailed" id="risk-disclosure"'],
      ["../components/workspace/hidden-gems-desk.tsx", 'context="hidden_gems"'],
      ["../components/workspace/hidden-gem-detail-modal.tsx", 'context="entry_validation"'],
      ["../components/envelope-report.tsx", "disclaimerContextForTool(envelope.tool)"],
      ["../components/workspace/ai-structured-card.tsx", 'context="ai_analysis"'],
      ["../components/workspace/cointrac-ai-console.tsx", 'context="ai_analysis"'],
    ];

    for (const [relPath, expectedSnippet] of checks) {
      const src = readFileSync(new URL(relPath, import.meta.url), "utf8");
      assert.equal(
        src.includes(expectedSnippet),
        true,
        `${relPath} is missing expected disclaimer integration: ${expectedSnippet}`,
      );
    }
  });
});
