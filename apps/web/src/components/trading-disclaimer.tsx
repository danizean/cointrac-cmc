"use client";

import { ChevronDown, Info, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import {
  ALL_DISCLAIMER_CONTEXTS,
  COMPACT_DISCLAIMER,
  DISCLAIMER_UI_LABELS,
  MODULE_DISCLOSURES,
  PRIMARY_DISCLAIMER,
  type DisclaimerContext,
  type DisclaimerVariant,
} from "@/lib/disclaimers";

export interface TradingDisclaimerProps {
  variant?: DisclaimerVariant;
  context?: DisclaimerContext;
  expandable?: boolean;
  defaultExpanded?: boolean;
  showTermsLink?: boolean;
  simple?: boolean;
  id?: string;
  className?: string;
}

export function TradingDisclaimer({
  variant = "contextual",
  context,
  expandable = true,
  defaultExpanded = false,
  showTermsLink = true,
  simple = false,
  id,
  className = "",
}: TradingDisclaimerProps) {
  const { locale } = useAppPreferences();
  const [expanded, setExpanded] = useState(defaultExpanded);
  const detailsId = useId();
  const labels = DISCLAIMER_UI_LABELS[locale];
  const primary = PRIMARY_DISCLAIMER[locale];
  const compact = COMPACT_DISCLAIMER[locale];
  const contextual = context ? MODULE_DISCLOSURES[context][locale] : null;

  if (variant === "compact") {
    const hasDetails = Boolean(contextual && contextual.points.length > 0 && expandable);
    return (
      <aside
        id={id}
        aria-label={contextual?.title ?? labels.globalHeading}
        className={`rounded-[12px] border border-border bg-card/55 px-3.5 py-2.5 text-xs text-muted-foreground ${className}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-start gap-2">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" aria-hidden="true" />
            <p className="leading-relaxed">
              <span className="font-medium text-foreground">{compact}</span>
              {contextual ? (
                <span className="text-muted-foreground"> {contextual.summary}</span>
              ) : null}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-3 font-mono text-[11px]">
            {hasDetails ? (
              <button
                type="button"
                aria-expanded={expanded}
                aria-controls={detailsId}
                onClick={() => setExpanded((prev) => !prev)}
                className="inline-flex cursor-pointer items-center gap-1 text-link hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              >
                <span>{expanded ? labels.collapseLabel : labels.expandLabel}</span>
                <ChevronDown
                  className={`h-3 w-3 transition-transform ${expanded ? "rotate-180" : ""}`}
                  aria-hidden="true"
                />
              </button>
            ) : null}
            {showTermsLink ? (
              <Link
                href="/terms#risk-disclosure"
                className="text-subtle-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              >
                {labels.termsLinkLabel}
              </Link>
            ) : null}
          </div>
        </div>
        {hasDetails && expanded && contextual ? (
          <div id={detailsId} className="mt-2.5 border-t border-border/75 pt-2.5">
            <ul className="list-inside list-disc space-y-1 text-[11.5px] leading-relaxed text-muted-foreground">
              {contextual.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </aside>
    );
  }

  if (variant === "global") {
    return (
      <aside
        id={id}
        aria-label={labels.globalHeading}
        className={`rounded-[12px] border border-border bg-card/50 px-4 py-3 text-xs text-muted-foreground ${className}`}
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            <div className="space-y-1">
              <p className="font-mono text-[10.5px] font-semibold uppercase tracking-wider text-foreground">
                {labels.globalHeading}
              </p>
              <p className="leading-relaxed text-muted-foreground">{primary}</p>
            </div>
          </div>
          {showTermsLink ? (
            <Link
              href="/terms#risk-disclosure"
              className="shrink-0 font-mono text-[11px] font-medium text-link hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              {labels.termsLinkLabel} →
            </Link>
          ) : null}
        </div>
      </aside>
    );
  }

  if (variant === "detailed") {
    return (
      <section
        id={id}
        aria-label={labels.detailedHeading}
        className={`space-y-4 rounded-[16px] border border-border bg-card/65 p-5 sm:p-6 ${className}`}
      >
        <div className="flex items-start gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-warning/35 bg-warning-soft text-warning">
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
          </span>
          <div className="space-y-1.5">
            <h2 className="text-base font-semibold tracking-tight text-foreground">
              {labels.detailedHeading}
            </h2>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {labels.detailedSubheading}
            </p>
            <p className="rounded-[10px] border border-border/80 bg-background/60 px-3.5 py-2.5 text-sm leading-relaxed text-foreground">
              {primary}
            </p>
          </div>
        </div>

        <div className="space-y-2.5">
          <p className="font-mono text-[11px] font-semibold uppercase tracking-wider text-subtle-foreground">
            {labels.moduleChecklistHeading}
          </p>
          <div className="grid gap-3 md:grid-cols-2">
            {ALL_DISCLAIMER_CONTEXTS.map((ctx) => {
              const block = MODULE_DISCLOSURES[ctx][locale];
              return (
                <div
                  key={ctx}
                  className="space-y-1.5 rounded-[12px] border border-border/85 bg-background/50 p-3.5"
                >
                  <p className="text-xs font-semibold text-foreground">{block.title}</p>
                  <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                    {block.summary}
                  </p>
                  <ul className="list-inside list-disc space-y-1 pt-1 text-[11.5px] leading-relaxed text-muted-foreground">
                    {block.points.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      </section>
    );
  }

  // Default: "contextual"
  const activeContextual = contextual ?? MODULE_DISCLOSURES.market_scanner[locale];
  if (simple) {
    return (
      <aside
        id={id}
        aria-label={activeContextual.title}
        className={`rounded-[12px] border border-border/80 bg-card/45 px-3.5 py-2.5 text-xs text-muted-foreground ${className}`}
      >
        <div className="flex items-start gap-2.5">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" aria-hidden="true" />
          <div className="min-w-0 space-y-0.5">
            <p className="text-xs font-medium text-foreground">{activeContextual.title}</p>
            <p className="text-[11.5px] leading-relaxed text-muted-foreground">
              {activeContextual.summary} {compact}
            </p>
          </div>
        </div>
      </aside>
    );
  }
  return (
    <aside
      id={id}
      aria-label={activeContextual.title}
      className={`rounded-[12px] border border-border bg-card/60 px-4 py-3 text-xs text-muted-foreground ${className}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
          <div className="min-w-0 space-y-1">
            <p className="font-semibold text-foreground">{activeContextual.title}</p>
            <p className="leading-relaxed">
              {activeContextual.summary} <span className="text-subtle-foreground">{compact}</span>
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-3 font-mono text-[11px]">
          {expandable ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls={detailsId}
              onClick={() => setExpanded((prev) => !prev)}
              className="inline-flex cursor-pointer items-center gap-1 text-link hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              <span>{expanded ? labels.collapseLabel : labels.expandLabel}</span>
              <ChevronDown
                className={`h-3 w-3 transition-transform ${expanded ? "rotate-180" : ""}`}
                aria-hidden="true"
              />
            </button>
          ) : null}
          {showTermsLink ? (
            <Link
              href="/terms#risk-disclosure"
              className="text-subtle-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              {labels.termsLinkLabel}
            </Link>
          ) : null}
        </div>
      </div>

      {(!expandable || expanded) ? (
        <ul
          id={detailsId}
          className="mt-2.5 list-inside list-disc space-y-1 border-t border-border/75 pt-2.5 text-[11.5px] leading-relaxed text-muted-foreground"
        >
          {activeContextual.points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      ) : null}
    </aside>
  );
}
