"use client";

import { Activity, Play } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { Button, PageHeader } from "@/components/ui/primitives";
import { runIntelligenceTool } from "@/lib/api";
import { readDeskCache, useDeskCache, writeDeskCache } from "@/lib/desk-cache";
import type { EvidenceEnvelope } from "@/lib/types";
import { NAV_LABELS, workspaceCopy } from "@/lib/workspace-copy";
import { DeskHeaderActions, DeskResultArea, type DeskError } from "./desk-chrome";

interface ScopeOption {
  size: number;
  labelEn: string;
  labelId: string;
  hintEn: string;
  hintId: string;
}

const SCOPE_OPTIONS: ScopeOption[] = [
  {
    size: 50,
    labelEn: "Top 50",
    labelId: "Top 50",
    hintEn: "Core large-cap leaders",
    hintId: "Koin utama paling likuid",
  },
  {
    size: 100,
    labelEn: "Top 100",
    labelId: "Top 100",
    hintEn: "Large & mid-cap leaders",
    hintId: "Koin besar & menengah",
  },
  {
    size: 150,
    labelEn: "Top 150",
    labelId: "Top 150",
    hintEn: "Balanced market coverage",
    hintId: "Cakupan pasar seimbang",
  },
  {
    size: 200,
    labelEn: "Top 200",
    labelId: "Top 200",
    hintEn: "Maximum scanner scope (200)",
    hintId: "Batas maks pemindaian (200)",
  },
];

interface AnomaliesCachedPayload {
  quote: string;
  universe: number;
  envelopes: EvidenceEnvelope[];
}

function cacheKeyForAnomalies(quote: string, universe: number): string {
  return `anomalies:${quote.trim().toUpperCase() || "USD"}:${universe}`;
}

export function AnomaliesDesk() {
  const { locale } = useAppPreferences();
  const copy = workspaceCopy(locale);
  const cached = useDeskCache<AnomaliesCachedPayload>("anomalies:last");

  const [quoteOverride, setQuoteOverride] = useState<string | null>(null);
  const [universeOverride, setUniverseOverride] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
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

  const quote = quoteOverride ?? cached?.value.quote ?? "USD";
  const universe = universeOverride ?? cached?.value.universe ?? 150;
  const envelopes = liveEnvelopes ?? cached?.value.envelopes ?? [];
  const cachedAt = liveCachedAt ?? cached?.cachedAt ?? null;

  const run = useCallback(
    async (overrides?: { quote?: string; universe?: number }) => {
      const nextQuote = (overrides?.quote ?? quote).trim().toUpperCase() || "USD";
      const nextUniverse = overrides?.universe ?? universe;
      const reqSeq = ++requestSeqRef.current;
      setRunning(true);
      setError(null);
      const result = await runIntelligenceTool("detect_market_anomalies", {
        quote_currency: nextQuote,
        universe_size: nextUniverse,
      });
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
      const payload: AnomaliesCachedPayload = {
        quote: nextQuote,
        universe: nextUniverse,
        envelopes: next,
      };
      setLiveEnvelopes(next);
      const ts = writeDeskCache(cacheKeyForAnomalies(nextQuote, nextUniverse), payload);
      writeDeskCache("anomalies:last", payload);
      setLiveCachedAt(ts);
    },
    [quote, universe],
  );

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    if (readDeskCache<AnomaliesCachedPayload>("anomalies:last")?.value.envelopes.length) {
      return;
    }
    void Promise.resolve().then(() => void run());
  }, [run]);

  function activateCachedOrRun(next: { quote?: string; universe?: number }) {
    const resolvedQuote = (next.quote ?? quote).trim().toUpperCase() || "USD";
    const resolvedUniverse = next.universe ?? universe;
    const hit = readDeskCache<AnomaliesCachedPayload>(
      cacheKeyForAnomalies(resolvedQuote, resolvedUniverse),
    );
    if (hit && hit.value.envelopes.length > 0) {
      requestSeqRef.current += 1;
      setRunning(false);
      setError(null);
      setLiveEnvelopes(hit.value.envelopes);
      setLiveCachedAt(hit.cachedAt);
      writeDeskCache("anomalies:last", hit.value);
      return;
    }
    if (!running) void run(next);
  }

  return (
    <div className="space-y-5 sm:space-y-6">
      <PageHeader
        title={NAV_LABELS[locale].anomalies}
        description={copy.anomaliesBody}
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
            {locale === "id" ? "Cakupan Pemindaian" : "Scan Scope"}
          </span>
          <span className="font-mono text-[10.5px] text-subtle-foreground sm:text-[11px]">
            {locale === "id"
              ? "Lonjakan Volume · Outlier Harga · Divergensi BTC"
              : "Volume Spikes · Price Outliers · BTC Divergences"}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:gap-2.5 lg:grid-cols-4">
          {SCOPE_OPTIONS.map((opt) => {
            const active = universe === opt.size;
            return (
              <button
                key={opt.size}
                type="button"
                aria-pressed={active}
                disabled={running}
                onClick={() => {
                  setUniverseOverride(opt.size);
                  activateCachedOrRun({ universe: opt.size });
                }}
                className={`min-h-11 cursor-pointer rounded-[12px] border p-2.5 text-left transition-colors disabled:opacity-60 sm:p-3 ${
                  active
                    ? "border-primary/55 bg-primary/12"
                    : "border-border bg-background/70 hover:border-border-strong hover:bg-card-elevated/60"
                }`}
              >
                <p className={`font-mono text-xs font-semibold ${active ? "text-link" : "text-foreground"}`}>
                  {locale === "id" ? opt.labelId : opt.labelEn}
                </p>
                <p className="mt-1 text-[11px] leading-snug text-muted-foreground sm:text-[11.5px]">
                  {locale === "id" ? opt.hintId : opt.hintEn}
                </p>
              </button>
            );
          })}
        </div>
      </div>

      <DeskResultArea
        running={running}
        error={error}
        envelopes={envelopes}
        cachedAt={cachedAt}
        onRetry={() => void run()}
        emptyIcon={<Activity className="h-5 w-5 text-link" aria-hidden="true" />}
        emptyTitle={locale === "id" ? "Siap mendeteksi anomali pasar" : "Ready to scan market anomalies"}
        emptyDescription={
          locale === "id"
            ? "Pilih cakupan koin di atas untuk mendeteksi lonjakan volume dan pergerakan harga tidak wajar."
            : "Select a scan scope above to spot unusual volume spikes and price moves."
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
