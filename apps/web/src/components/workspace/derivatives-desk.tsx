"use client";

import { Activity, Play } from "lucide-react";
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
  { symbol: "BTC", cmcId: 1 },
  { symbol: "ETH", cmcId: 1027 },
  { symbol: "SOL", cmcId: 5426 },
  { symbol: "BNB", cmcId: 1839 },
  { symbol: "XRP", cmcId: 52 },
  { symbol: "DOGE", cmcId: 74 },
  { symbol: "AVAX", cmcId: 5805 },
  { symbol: "LINK", cmcId: 1975 },
];

interface DerivativesCachedPayload {
  symbol: string;
  quote: string;
  envelopes: EvidenceEnvelope[];
}

function cacheKeyForDerivatives(symbol: string, quote: string): string {
  return `derivatives:${quote.trim().toUpperCase() || "USD"}:${symbol.trim().toUpperCase() || "BTC"}`;
}

export function DerivativesDesk() {
  const { locale } = useAppPreferences();
  const searchParams = useSearchParams();
  const querySymbol = searchParams.get("symbol")?.trim().toUpperCase() ?? "";
  const copy = workspaceCopy(locale);
  const symbolLabelId = useId();

  const cached = useDeskCache<DerivativesCachedPayload>("derivatives:last");

  const [symbolOverride, setSymbolOverride] = useState<string | null>(querySymbol || null);
  const [quoteOverride, setQuoteOverride] = useState<string | null>(null);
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

  const symbol = symbolOverride ?? cached?.value.symbol ?? "BTC";
  const quote = quoteOverride ?? cached?.value.quote ?? "USD";
  const envelopes = liveEnvelopes ?? cached?.value.envelopes ?? [];
  const cachedAt = liveCachedAt ?? cached?.cachedAt ?? null;

  const run = useCallback(
    async (overrideSymbol?: string, overrideQuote?: string) => {
      const activeSym = (overrideSymbol ?? symbol).trim().toUpperCase();
      const quoteCurrency = (overrideQuote ?? quote).trim().toUpperCase() || "USD";
      const params = { quote_currency: quoteCurrency, symbol: activeSym };

      const invalid = validateToolInput("analyze_derivatives", params);
      if (invalid) {
        setValidation(locale === "id" ? "Masukkan simbol koin yang valid (mis. BTC)." : invalid);
        return;
      }

      const reqSeq = ++requestSeqRef.current;
      setValidation(null);
      setRunning(true);
      setError(null);

      const result = await runIntelligenceTool("analyze_derivatives", params);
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
      const payload: DerivativesCachedPayload = {
        symbol: activeSym,
        quote: quoteCurrency,
        envelopes: next,
      };
      setLiveEnvelopes(next);
      const ts = writeDeskCache(cacheKeyForDerivatives(activeSym, quoteCurrency), payload);
      writeDeskCache("derivatives:last", payload);
      setLiveCachedAt(ts);
    },
    [locale, quote, symbol],
  );

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    const prev = readDeskCache<DerivativesCachedPayload>("derivatives:last");
    if (querySymbol) {
      if (prev && prev.value.symbol === querySymbol && prev.value.envelopes.length > 0) {
        return;
      }
      void Promise.resolve().then(() => void run(querySymbol));
      return;
    }
    if (prev && prev.value.envelopes.length > 0) {
      return;
    }
    void Promise.resolve().then(() => void run());
  }, [querySymbol, run]);

  function activateCachedOrRun(nextSymbol?: string, nextQuote?: string) {
    const resolvedSymbol = (nextSymbol ?? symbol).trim().toUpperCase();
    const resolvedQuote = (nextQuote ?? quote).trim().toUpperCase() || "USD";
    const hit = readDeskCache<DerivativesCachedPayload>(
      cacheKeyForDerivatives(resolvedSymbol, resolvedQuote),
    );
    if (hit && hit.value.envelopes.length > 0) {
      requestSeqRef.current += 1;
      setRunning(false);
      setValidation(null);
      setError(null);
      setLiveEnvelopes(hit.value.envelopes);
      setLiveCachedAt(hit.cachedAt);
      writeDeskCache("derivatives:last", hit.value);
      return;
    }
    if (!running) void run(nextSymbol, nextQuote);
  }

  return (
    <div className="space-y-5 sm:space-y-6">
      <PageHeader
        title={NAV_LABELS[locale].derivatives}
        description={copy.derivativesBody}
        actions={
          <DeskHeaderActions
            quote={quote}
            running={running}
            onSelectQuote={(nextQuote) => {
              setQuoteOverride(nextQuote);
              activateCachedOrRun(undefined, nextQuote);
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
                    activateCachedOrRun(coin.symbol);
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
          className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end"
          onSubmit={(event) => {
            event.preventDefault();
            activateCachedOrRun();
          }}
        >
          <div className="space-y-1.5 text-xs font-medium text-muted-foreground">
            <label id={symbolLabelId} className="block">
              {locale === "id" ? "Koin Derivatif" : "Derivatives Asset"}
            </label>
            <CoinCombobox
              value={symbol}
              locale={locale}
              labelId={symbolLabelId}
              disabled={running}
              onSelect={(selected) => {
                setSymbolOverride(selected);
                activateCachedOrRun(selected);
              }}
            />
          </div>

          <Button type="submit" variant="primary" size="lg" loading={running} className="w-full sm:w-auto">
            {!running ? <Play className="h-3.5 w-3.5" aria-hidden="true" /> : null}
            <span>{locale === "id" ? "Cek Derivatif" : "Check Derivatives"}</span>
          </Button>
        </form>
      </div>

      <DeskResultArea
        running={running}
        error={error}
        validation={validation}
        envelopes={envelopes}
        cachedAt={cachedAt}
        onRetry={() => void run()}
        emptyIcon={<Activity className="h-5 w-5 text-link" aria-hidden="true" />}
        emptyTitle={locale === "id" ? "Siap memeriksa data derivatif" : "Ready to inspect derivatives"}
        emptyDescription={
          locale === "id"
            ? "Pilih koin di atas untuk melihat open interest, funding rate, dan sinyal tekanan pasar."
            : "Pick a coin above to inspect open interest, funding rates, and market stress."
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
