"use client";

import { BarChart3, GitCompareArrows, Play, Plus, TrendingUp, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { CoinLogo } from "@/components/coin-logo";
import { Button, PageHeader } from "@/components/ui/primitives";
import { runIntelligenceTool } from "@/lib/api";
import { readDeskCache, useDeskCache, writeDeskCache } from "@/lib/desk-cache";
import { symbolList, validateToolInput } from "@/lib/tool-input";
import type { EvidenceEnvelope, ToolName } from "@/lib/types";
import { NAV_LABELS, workspaceCopy } from "@/lib/workspace-copy";
import { CoinCombobox, CURATED_COIN_OPTIONS } from "./coin-combobox";
import { DeskHeaderActions, DeskResultArea, type DeskError } from "./desk-chrome";

const QUICK_ASSETS = ["BTC", "ETH", "SOL", "AVAX", "LINK", "ONDO", "NEAR", "UNI"] as const;
const QUICK_PEERS = ["ETH", "SOL", "AVAX", "LINK", "SUI", "NEAR", "BNB", "UNI"] as const;

const CMC_ID_BY_SYMBOL = new Map<string, number | null>(
  CURATED_COIN_OPTIONS.map((item) => [item.symbol, item.cmcId]),
);

type AssetMode = Extract<ToolName, "analyze_asset" | "compare_assets" | "analyze_momentum">;

interface AssetCachedPayload {
  tool: AssetMode;
  symbol: string;
  peers: string;
  quote: string;
  envelopes: EvidenceEnvelope[];
}

const INPUT =
  "mt-1.5 min-h-11 sm:min-h-10 w-full min-w-0 rounded-[10px] border border-border-strong/75 bg-input-bg px-3 py-2 font-mono text-base sm:text-xs text-foreground placeholder:text-subtle-foreground focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20";

const MODE_TABS: {
  id: AssetMode;
  labelEn: string;
  labelId: string;
  icon: typeof BarChart3;
}[] = [
  { id: "analyze_asset", labelEn: "Analyze Coin", labelId: "Analisis Koin", icon: BarChart3 },
  { id: "compare_assets", labelEn: "Compare Peers", labelId: "Bandingkan Koin", icon: GitCompareArrows },
  { id: "analyze_momentum", labelEn: "Momentum", labelId: "Cek Momentum", icon: TrendingUp },
];

function cacheKeyForAsset(
  tool: AssetMode,
  symbol: string,
  peers: string,
  quote: string,
): string {
  const sym = symbol.trim().toUpperCase() || "BTC";
  const q = quote.trim().toUpperCase() || "USD";
  if (tool === "analyze_asset") {
    return `assets:${tool}:${sym}:${q}`;
  }
  const normalizedPeers = symbolList(peers).join(",");
  return `assets:${tool}:${sym}:${normalizedPeers}:${q}`;
}

export function AssetDesk() {
  const { locale } = useAppPreferences();
  const isId = locale === "id";
  const searchParams = useSearchParams();
  const querySymbol = searchParams.get("symbol")?.trim().toUpperCase() ?? "";
  const copy = workspaceCopy(locale);
  const primaryLabelId = useId();
  const peersInputId = useId();

  const cached = useDeskCache<AssetCachedPayload>("assets:last");

  const [symbolOverride, setSymbolOverride] = useState<string | null>(querySymbol || null);
  const [peersOverride, setPeersOverride] = useState<string | null>(null);
  const [quoteOverride, setQuoteOverride] = useState<string | null>(null);
  const [modeOverride, setModeOverride] = useState<AssetMode | null>(querySymbol ? "analyze_asset" : null);

  const [running, setRunning] = useState(false);
  const [error, setError] = useState<DeskError | null>(null);
  const [validation, setValidation] = useState<string | null>(null);
  const [liveEnvelopes, setLiveEnvelopes] = useState<EvidenceEnvelope[] | null>(null);
  const [liveCachedAt, setLiveCachedAt] = useState<number | null>(null);
  const initialized = useRef(false);
  const mountedRef = useRef(true);
  const requestSeqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const mode = modeOverride ?? cached?.value.tool ?? "analyze_asset";
  const symbol = symbolOverride ?? cached?.value.symbol ?? "BTC";
  const peers = peersOverride ?? cached?.value.peers ?? "ETH, SOL";
  const quote = quoteOverride ?? cached?.value.quote ?? "USD";
  const envelopes = liveEnvelopes ?? cached?.value.envelopes ?? [];
  const cachedAt = liveCachedAt ?? cached?.cachedAt ?? null;

  const run = useCallback(
    async (overrides?: { tool?: AssetMode; symbol?: string; peers?: string; quote?: string }) => {
      const tool = overrides?.tool ?? mode;
      const activeSym = (overrides?.symbol ?? symbol).trim().toUpperCase();
      const activePeers = overrides?.peers ?? peers;
      const quoteCurrency = (overrides?.quote ?? quote).trim().toUpperCase() || "USD";
      const params =
        tool === "analyze_asset"
          ? { quote_currency: quoteCurrency, symbol: activeSym }
          : {
              quote_currency: quoteCurrency,
              symbols: symbolList(
                tool === "analyze_momentum" && !activePeers.trim()
                  ? activeSym
                  : `${activeSym}, ${activePeers}`,
              ),
            };
      const invalid = validateToolInput(tool, params);
      if (invalid) {
        setValidation(invalid);
        return;
      }

      const reqSeq = ++requestSeqRef.current;
      setValidation(null);
      setRunning(true);
      setError(null);
      const result = await runIntelligenceTool(tool, params);
      if (!mountedRef.current || requestSeqRef.current !== reqSeq) return;
      setRunning(false);
      if (!result.ok) {
        setError({
          status: result.status,
          message: result.message,
          retryAfterSeconds: result.retryAfterSeconds,
        });
        return;
      }

      const next = [result.data];
      setLiveEnvelopes(next);
      const payload: AssetCachedPayload = {
        tool,
        symbol: activeSym,
        peers: activePeers,
        quote: quoteCurrency,
        envelopes: next,
      };
      const ts = writeDeskCache(cacheKeyForAsset(tool, activeSym, activePeers, quoteCurrency), payload);
      writeDeskCache("assets:last", payload);
      setLiveCachedAt(ts);
    },
    [mode, peers, quote, symbol],
  );

  useEffect(() => {
    if (initialized.current || !querySymbol) return;
    initialized.current = true;
    const prev = readDeskCache<AssetCachedPayload>("assets:last");
    if (
      prev &&
      prev.value.tool === "analyze_asset" &&
      prev.value.symbol === querySymbol &&
      prev.value.envelopes.length > 0
    ) {
      return;
    }
    void Promise.resolve().then(() => void run({ tool: "analyze_asset", symbol: querySymbol }));
  }, [querySymbol, run]);

  function activateCachedOrRun(
    nextMode: AssetMode,
    nextSymbol: string,
    nextPeers: string,
    nextQuote: string,
  ) {
    const key = cacheKeyForAsset(nextMode, nextSymbol, nextPeers, nextQuote);
    const hit = readDeskCache<AssetCachedPayload>(key);
    if (hit && hit.value.envelopes.length > 0) {
      requestSeqRef.current += 1;
      setRunning(false);
      setValidation(null);
      setError(null);
      setLiveEnvelopes(hit.value.envelopes);
      setLiveCachedAt(hit.cachedAt);
      writeDeskCache("assets:last", hit.value);
      return;
    }
    if (!running) {
      void run({ tool: nextMode, symbol: nextSymbol, peers: nextPeers, quote: nextQuote });
    }
  }

  function togglePeerTicker(ticker: string) {
    const current = symbolList(peers);
    const nextList = current.includes(ticker)
      ? current.filter((item) => item !== ticker)
      : [...current, ticker].slice(0, 7);
    setPeersOverride(nextList.join(", "));
  }

  const showPeersInput = mode === "compare_assets" || mode === "analyze_momentum";
  const normalizedSymbol = symbol.trim().toUpperCase() || "BTC";
  const activePeerList = symbolList(peers);

  return (
    <div className="space-y-5 sm:space-y-6">
      <PageHeader
        title={NAV_LABELS[locale].assets}
        description={copy.assetsBody}
        actions={
          <DeskHeaderActions
            quote={quote}
            running={running}
            onSelectQuote={(nextQuote) => {
              setQuoteOverride(nextQuote);
              activateCachedOrRun(mode, symbol, peers, nextQuote);
            }}
            onRefresh={() => void run()}
          />
        }
      />

      <div className="ct-surface-featured space-y-4 rounded-[16px] p-3.5 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div
            role="group"
            aria-label={isId ? "Mode analisis koin" : "Asset analysis mode"}
            className="flex flex-wrap items-center gap-1.5"
          >
            {MODE_TABS.map((tab) => {
              const Icon = tab.icon;
              const active = mode === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  aria-pressed={active}
                  disabled={running}
                  onClick={() => {
                    setModeOverride(tab.id);
                    activateCachedOrRun(tab.id, symbol, peers, quote);
                  }}
                  className={`inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-full border px-3.5 font-mono text-[11px] font-semibold transition-colors disabled:opacity-50 sm:min-h-8 ${
                    active
                      ? "border-primary/50 bg-primary/14 text-link"
                      : "border-border bg-background text-muted-foreground hover:border-border-strong hover:text-foreground"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{isId ? tab.labelId : tab.labelEn}</span>
                </button>
              );
            })}
          </div>

          <div
            role="group"
            aria-label={isId ? "Pilihan koin cepat" : "Quick coin presets"}
            className="flex flex-wrap items-center gap-1.5"
          >
            {QUICK_ASSETS.map((ticker) => {
              const active = normalizedSymbol === ticker;
              return (
                <button
                  key={ticker}
                  type="button"
                  aria-pressed={active}
                  disabled={running}
                  onClick={() => {
                    setSymbolOverride(ticker);
                    activateCachedOrRun(mode, ticker, peers, quote);
                  }}
                  className={`inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-full border px-2.5 font-mono text-[11px] font-semibold transition-colors disabled:opacity-50 sm:min-h-8 ${
                    active
                      ? "border-primary/50 bg-primary/14 text-link"
                      : "border-border bg-background text-muted-foreground hover:border-border-strong hover:text-foreground"
                  }`}
                >
                  <CoinLogo
                    cmcId={CMC_ID_BY_SYMBOL.get(ticker) ?? null}
                    symbol={ticker}
                    size="sm"
                  />
                  <span>{ticker}</span>
                </button>
              );
            })}
          </div>
        </div>

        <form
          className={`grid gap-3.5 ${showPeersInput ? "sm:grid-cols-[minmax(220px,1fr)_1.2fr_auto]" : "sm:grid-cols-[minmax(240px,1fr)_auto]"}`}
          onSubmit={(event) => {
            event.preventDefault();
            if (!running) void run();
          }}
        >
          <div className="min-w-0">
            <span id={primaryLabelId} className="block text-xs font-medium text-muted-foreground">
              {isId ? "Koin Utama" : "Primary Coin"}
            </span>
            <CoinCombobox
              value={symbol}
              disabled={running}
              locale={locale}
              labelId={primaryLabelId}
              onSelect={(nextSym) => {
                setSymbolOverride(nextSym);
                activateCachedOrRun(mode, nextSym, peers, quote);
              }}
            />
          </div>

          {showPeersInput ? (
            <div className="min-w-0">
              <label htmlFor={peersInputId} className="block text-xs font-medium text-muted-foreground">
                {isId ? "Bandingkan dengan (pisahkan koma)" : "Compare With (comma-separated)"}
              </label>
              <input
                id={peersInputId}
                className={INPUT}
                value={peers}
                placeholder="ETH, SOL"
                onChange={(event) => setPeersOverride(event.target.value)}
              />
            </div>
          ) : null}

          <div className="flex items-end">
            <Button
              type="submit"
              variant="primary"
              size="lg"
              loading={running}
              className="ct-btn-glow w-full sm:w-auto"
            >
              {!running ? <Play className="h-3.5 w-3.5" aria-hidden="true" /> : null}
              <span>
                {mode === "compare_assets"
                  ? isId
                    ? "Bandingkan"
                    : "Compare"
                  : mode === "analyze_momentum"
                    ? isId
                      ? "Cek Momentum"
                      : "Check Momentum"
                    : isId
                      ? "Analisis"
                      : "Analyze"}
              </span>
            </Button>
          </div>
        </form>

        {showPeersInput ? (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-3">
            <span className="mr-1 font-mono text-[10.5px] uppercase tracking-wider text-subtle-foreground">
              {isId ? "Tambah cepat:" : "Quick peers:"}
            </span>
            {QUICK_PEERS.filter((ticker) => ticker !== normalizedSymbol).map((ticker) => {
              const included = activePeerList.includes(ticker);
              return (
                <button
                  key={ticker}
                  type="button"
                  aria-pressed={included}
                  disabled={running}
                  onClick={() => togglePeerTicker(ticker)}
                  className={`inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-full border px-2.5 font-mono text-[11px] font-semibold transition-colors disabled:opacity-50 sm:min-h-7 ${
                    included
                      ? "border-primary/45 bg-primary/12 text-link"
                      : "border-border bg-background text-muted-foreground hover:border-border-strong hover:text-foreground"
                  }`}
                >
                  {included ? (
                    <X className="h-3 w-3" aria-hidden="true" />
                  ) : (
                    <Plus className="h-3 w-3 opacity-70" aria-hidden="true" />
                  )}
                  <span>{ticker}</span>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      <DeskResultArea
        running={running}
        error={error}
        validation={validation}
        envelopes={envelopes}
        cachedAt={cachedAt}
        onRetry={() => void run()}
        emptyIcon={<BarChart3 className="h-5 w-5 text-link" aria-hidden="true" />}
        emptyTitle={isId ? "Pilih koin di atas" : "Pick a coin above"}
        emptyDescription={
          isId
            ? "Cari koin dari dropdown Koin Utama atau tekan Analisis untuk melihat harga, likuiditas, dan perbandingan."
            : "Search any coin in Primary Coin or press Analyze to inspect price, liquidity, and peer comparisons."
        }
        emptyAction={
          <Button variant="primary" size="md" onClick={() => void run()} className="ct-btn-glow">
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {isId
                ? `Analisis ${normalizedSymbol}`
                : `Analyze ${normalizedSymbol}`}
            </span>
          </Button>
        }
      />
    </div>
  );
}
