"use client";

import { Info, LineChart, Play } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { CoinLogo } from "@/components/coin-logo";
import { Button, PageHeader } from "@/components/ui/primitives";
import { runIntelligenceTool } from "@/lib/api";
import { readDeskCache, useDeskCache, writeDeskCache } from "@/lib/desk-cache";
import { validateToolInput } from "@/lib/tool-input";
import type { EvidenceEnvelope } from "@/lib/types";
import { NAV_LABELS, workspaceCopy } from "@/lib/workspace-copy";
import { CoinCombobox } from "./coin-combobox";
import { DeskHeaderActions, DeskResultArea, type DeskError } from "./desk-chrome";

const QUICK_COINS: ReadonlyArray<{ symbol: string; cmcId: number }> = [
  { symbol: "SOL", cmcId: 5426 },
  { symbol: "BTC", cmcId: 1 },
  { symbol: "ETH", cmcId: 1027 },
  { symbol: "AVAX", cmcId: 5805 },
  { symbol: "LINK", cmcId: 1975 },
  { symbol: "ONDO", cmcId: 21159 },
  { symbol: "NEAR", cmcId: 6535 },
  { symbol: "UNI", cmcId: 7083 },
];
const QUICK_DAYS = [7, 30, 60, 90] as const;

interface HistoricalCachedPayload {
  symbol: string;
  quote: string;
  days: number;
  envelopes: EvidenceEnvelope[];
}

function cacheKeyForHistorical(symbol: string, quote: string, days: number): string {
  return `historical:${quote.trim().toUpperCase() || "USD"}:${symbol.trim().toUpperCase() || "SOL"}:${days}`;
}

export function HistoricalDesk() {
  const { locale } = useAppPreferences();
  const searchParams = useSearchParams();
  const querySymbol = searchParams.get("symbol")?.trim().toUpperCase() ?? "";
  const copy = workspaceCopy(locale);
  const symbolLabelId = useId();

  const cached = useDeskCache<HistoricalCachedPayload>("historical:last");

  const [symbolOverride, setSymbolOverride] = useState<string | null>(querySymbol || null);
  const [quoteOverride, setQuoteOverride] = useState<string | null>(null);
  const [daysOverride, setDaysOverride] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [validation, setValidation] = useState<string | null>(null);
  const [error, setError] = useState<DeskError | null>(null);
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

  const symbol = symbolOverride ?? cached?.value.symbol ?? "SOL";
  const quote = quoteOverride ?? cached?.value.quote ?? "USD";
  const rawDays = daysOverride ?? cached?.value.days ?? 30;
  const days = Number.isInteger(rawDays) && rawDays >= 5 && rawDays <= 90 ? rawDays : 30;
  const envelopes = liveEnvelopes ?? cached?.value.envelopes ?? [];
  const cachedAt = liveCachedAt ?? cached?.cachedAt ?? null;

  const run = useCallback(
    async (override?: { symbol?: string; quote?: string; days?: number }) => {
      const activeSym = (override?.symbol ?? symbol).trim().toUpperCase();
      const quoteCurrency = (override?.quote ?? quote).trim().toUpperCase() || "USD";
      const count = override?.days ?? days;
      const params = {
        quote_currency: quoteCurrency,
        symbol: activeSym,
        count,
      };

      const invalid = validateToolInput("get_historical_performance", params);
      if (invalid) {
        setValidation(locale === "id" ? "Masukkan simbol koin yang valid (mis. SOL)." : invalid);
        return;
      }

      const reqSeq = ++requestSeqRef.current;
      setValidation(null);
      setRunning(true);
      setError(null);

      const result = await runIntelligenceTool("get_historical_performance", params);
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
      const payload: HistoricalCachedPayload = {
        symbol: activeSym,
        quote: quoteCurrency,
        days: count,
        envelopes: next,
      };
      setLiveEnvelopes(next);
      const ts = writeDeskCache(cacheKeyForHistorical(activeSym, quoteCurrency, count), payload);
      writeDeskCache("historical:last", payload);
      setLiveCachedAt(ts);
    },
    [days, locale, quote, symbol],
  );

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    const prev = readDeskCache<HistoricalCachedPayload>("historical:last");
    if (querySymbol) {
      if (prev && prev.value.symbol === querySymbol && prev.value.envelopes.length > 0) {
        return;
      }
      void Promise.resolve().then(() => void run({ symbol: querySymbol }));
      return;
    }
    if (prev && prev.value.envelopes.length > 0) {
      return;
    }
    void Promise.resolve().then(() => void run());
  }, [querySymbol, run]);

  function activateCachedOrRun(override?: { symbol?: string; quote?: string; days?: number }) {
    const resolvedSymbol = (override?.symbol ?? symbol).trim().toUpperCase();
    const resolvedQuote = (override?.quote ?? quote).trim().toUpperCase() || "USD";
    const resolvedDays = override?.days ?? days;
    const hit = readDeskCache<HistoricalCachedPayload>(
      cacheKeyForHistorical(resolvedSymbol, resolvedQuote, resolvedDays),
    );
    if (hit && hit.value.envelopes.length > 0) {
      requestSeqRef.current += 1;
      setRunning(false);
      setValidation(null);
      setError(null);
      setLiveEnvelopes(hit.value.envelopes);
      setLiveCachedAt(hit.cachedAt);
      writeDeskCache("historical:last", hit.value);
      return;
    }
    if (!running) void run(override);
  }

  return (
    <div className="space-y-5 sm:space-y-6">
      <PageHeader
        title={NAV_LABELS[locale].historical}
        description={copy.historicalBody}
        actions={
          <DeskHeaderActions
            quote={quote}
            running={running}
            onSelectQuote={(nextQuote) => {
              setQuoteOverride(nextQuote);
              activateCachedOrRun({ quote: nextQuote });
            }}
            onRefresh={() => void run()}
          />
        }
      />

      <div className="ct-surface-featured space-y-3.5 rounded-[16px] p-3.5 sm:space-y-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-subtle-foreground">
            {locale === "id" ? "Pilih Koin" : "Select Coin"}
          </span>
          <div className="flex max-w-full items-center gap-1.5 overflow-x-auto pb-1 sm:flex-wrap sm:pb-0">
            {QUICK_COINS.map((coin) => {
              const active = symbol.trim().toUpperCase() === coin.symbol;
              return (
                <button
                  key={coin.symbol}
                  type="button"
                  aria-pressed={active}
                  disabled={running}
                  onClick={() => {
                    setSymbolOverride(coin.symbol);
                    activateCachedOrRun({ symbol: coin.symbol });
                  }}
                  className={`inline-flex min-h-9 shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 font-mono text-[11px] font-semibold transition-colors disabled:opacity-50 sm:min-h-8 ${
                    active
                      ? "border-primary/50 bg-primary/14 text-link"
                      : "border-border bg-background text-muted-foreground hover:border-border-strong hover:text-foreground"
                  }`}
                >
                  <CoinLogo cmcId={coin.cmcId} symbol={coin.symbol} size="sm" />
                  <span>{coin.symbol}</span>
                </button>
              );
            })}
          </div>
        </div>

        <form
          className="grid gap-3 sm:grid-cols-[1fr_auto_auto] sm:items-end"
          onSubmit={(event) => {
            event.preventDefault();
            activateCachedOrRun();
          }}
        >
          <div className="space-y-1.5 text-xs font-medium text-muted-foreground">
            <label id={symbolLabelId} className="block">
              {locale === "id" ? "Aset Historis" : "Historical Asset"}
            </label>
            <CoinCombobox
              value={symbol}
              locale={locale}
              labelId={symbolLabelId}
              disabled={running}
              onSelect={(selected) => {
                setSymbolOverride(selected);
                activateCachedOrRun({ symbol: selected });
              }}
            />
          </div>

          <div className="space-y-1.5 text-xs font-medium text-muted-foreground">
            <span className="block">{locale === "id" ? "Rentang Waktu" : "Timeframe"}</span>
            <div className="grid grid-cols-4 gap-1.5 sm:flex">
              {QUICK_DAYS.map((d) => {
                const active = days === d;
                return (
                  <button
                    key={d}
                    type="button"
                    aria-pressed={active}
                    disabled={running}
                    onClick={() => {
                      setDaysOverride(d);
                      activateCachedOrRun({ days: d });
                    }}
                    className={`min-h-11 sm:min-h-10 min-w-12 cursor-pointer rounded-[10px] border px-3 font-mono text-xs font-semibold transition-colors disabled:opacity-50 ${
                      active
                        ? "border-primary/55 bg-primary/14 text-link"
                        : "border-border bg-input-bg text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {d}d
                  </button>
                );
              })}
            </div>
          </div>

          <Button type="submit" variant="primary" size="lg" loading={running} className="w-full sm:w-auto">
            {!running ? <Play className="h-3.5 w-3.5" aria-hidden="true" /> : null}
            <span>{locale === "id" ? "Lihat Performa" : "Analyze History"}</span>
          </Button>
        </form>

        <div className="flex items-start gap-2 rounded-xl border border-warning/30 bg-warning-soft/25 px-3 py-2 text-[11.5px] leading-relaxed text-muted-foreground">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" aria-hidden="true" />
          <span>
            {locale === "id"
              ? "Catatan tier OHLCV: riwayat harian penuh memerlukan akses OHLCV historis (mis. BYOK di API Keys) atau snapshot lokal terverifikasi. Tanpa akses tersebut, status kembali TIER_RESTRICTED dan metrik tetap kosong."
              : "OHLCV tier note: full daily history requires a CoinMarketCap key with historical OHLCV access (e.g. BYOK in API Keys) or a verified local snapshot. Otherwise status returns TIER_RESTRICTED with Unavailable metrics."}
          </span>
        </div>
      </div>

      <DeskResultArea
        running={running}
        error={error}
        validation={validation}
        envelopes={envelopes}
        cachedAt={cachedAt}
        onRetry={() => void run()}
        emptyIcon={<LineChart className="h-5 w-5 text-link" aria-hidden="true" />}
        emptyTitle={locale === "id" ? "Siap melihat performa historis" : "Ready to inspect historical returns"}
        emptyDescription={
          locale === "id"
            ? "Pilih koin dan rentang waktu di atas untuk melihat volatilitas, beta, dan drawdown."
            : "Pick a coin and timeframe above to inspect volatility, beta, and max drawdown."
        }
        emptyAction={
          <Button variant="primary" size="md" onClick={() => void run()} className="ct-btn-glow">
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{copy.run}</span>
          </Button>
        }
      />
    </div>
  );
}
