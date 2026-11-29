"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowRight, Menu, Moon, Search, Sun, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { probeAccountSession, type AccountSessionStatus } from "@/lib/session-probe";
import { useAppPreferences } from "./app-preferences";

const NAV = [
  { href: "/product", key: "capabilities" },
  { href: "/integrations", key: "integrations" },
  { href: "/pricing", key: "pricing" },
  { href: "/docs", key: "docs" },
  { href: "/playground", key: "playground" },
] as const;

export function CoinTracMark({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 512 512"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect x="24" y="24" width="464" height="464" rx="104" fill="#1769FF" />
      <path
        d="M 356 151 A 145 145 0 1 0 356 361"
        fill="none"
        stroke="#FFFFFF"
        strokeWidth="48"
        strokeLinecap="butt"
      />
      <path
        d="M 338 256 H 378"
        fill="none"
        stroke="#62E6FF"
        strokeWidth="18"
        strokeLinecap="round"
      />
      <circle cx="390" cy="256" r="17" fill="#62E6FF" />
      <circle cx="390" cy="256" r="6" fill="#1769FF" />
    </svg>
  );
}

const HEADER_AUTH_HINT_KEY = "ct_header_auth_hint_v1";
const SESSION_PROBE_TTL_MS = 30_000;
let sessionProbeCache: { data: AccountSessionStatus; checkedAt: number } | null = null;

export function SiteHeader({ onOpenSearch }: { onOpenSearch?: () => void }) {
  const pathname = usePathname();
  const { locale, t, toggleTheme, setLocale } = useAppPreferences();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [account, setAccount] = useState<AccountSessionStatus | null>(
    () => sessionProbeCache?.data ?? null,
  );
  const [authHint, setAuthHint] = useState<"authenticated" | "anonymous" | null>(null);
  const menuBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    const now = Date.now();
    if (sessionProbeCache && now - sessionProbeCache.checkedAt < SESSION_PROBE_TTL_MS) {
      return;
    }

    queueMicrotask(() => {
      if (cancelled) return;
      try {
        const saved = window.sessionStorage.getItem(HEADER_AUTH_HINT_KEY);
        if (saved === "authenticated" || saved === "anonymous") {
          setAuthHint(saved);
        }
      } catch {
        // Ignore storage errors.
      }
    });

    void probeAccountSession().then((next) => {
      if (cancelled) return;
      sessionProbeCache = { data: next, checkedAt: Date.now() };
      setAccount(next);
      try {
        window.sessionStorage.setItem(
          HEADER_AUTH_HINT_KEY,
          next.status === "authenticated" ? "authenticated" : "anonymous",
        );
      } catch {
        // Ignore storage errors.
      }
    });
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMobileOpen(false);
        menuBtnRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  const isSignedIn =
    account !== null ? account.status === "authenticated" : authHint === "authenticated";

  const labels = {
    capabilities: t.nav.capabilities,
    integrations: t.nav.integrations,
    pricing: t.nav.pricing,
    docs: t.nav.docs,
    playground: t.nav.playground,
  };

  return (
    <header className="tg-glass-header sticky top-0 z-30 border-b border-border/70">
      <a
        href="#content"
        className="absolute left-4 top-3 z-50 -translate-y-24 rounded-[10px] bg-primary px-3 py-2 text-sm font-semibold text-white focus:translate-y-0"
      >
        {t.nav.skipToContent}
      </a>
      <div className="mx-auto flex h-16 max-w-[1240px] items-center justify-between gap-3 px-4 sm:px-6 lg:grid lg:grid-cols-[auto_1fr_auto] lg:gap-6 lg:px-8">
        {/* Left: Brand */}
        <Link
          href="/"
          aria-label="CoinTrac"
          onClick={() => setMobileOpen(false)}
          className="flex min-h-10 shrink-0 items-center gap-2.5 text-foreground transition-opacity hover:opacity-90"
        >
          <CoinTracMark className="h-7 w-7 shrink-0" />
          <span className="text-[16px] font-semibold tracking-[-0.025em] text-foreground">
            CoinTrac
          </span>
        </Link>

        {/* Center: Clean Navigation */}
        <nav
          aria-label="Primary"
          className="hidden items-center justify-center gap-1 lg:flex"
        >
          {NAV.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`relative inline-flex min-h-9 shrink-0 items-center whitespace-nowrap rounded-full px-3.5 text-[13.5px] font-medium transition-colors xl:px-4 ${
                  active
                    ? "bg-muted/70 text-foreground"
                    : "text-muted-foreground hover:bg-muted/40 hover:text-foreground"
                }`}
              >
                {labels[item.key]}
              </Link>
            );
          })}
        </nav>

        {/* Right: Utilities + Sign In */}
        <div className="flex shrink-0 items-center justify-end gap-2 sm:gap-2.5">
          {onOpenSearch ? (
            <button
              type="button"
              onClick={onOpenSearch}
              aria-label={locale === "id" ? "Cari (Ctrl+K)" : "Quick search (Cmd+K)"}
              className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-full border border-border/90 bg-card/60 px-0 text-xs text-muted-foreground transition-colors hover:border-border-strong hover:bg-muted/70 hover:text-foreground xl:w-auto xl:gap-2.5 xl:px-3"
            >
              <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden text-[12px] xl:inline">
                {locale === "id" ? "Cari" : "Search"}
              </span>
              <kbd className="hidden rounded-[5px] border border-border bg-background/80 px-1.5 py-0.5 font-mono text-[10px] text-subtle-foreground xl:inline">
                ⌘K
              </kbd>
            </button>
          ) : null}

          <div
            role="group"
            aria-label={locale === "id" ? "Bahasa" : "Language"}
            className="hidden h-9 items-center rounded-full border border-border/90 bg-card/60 p-0.5 sm:inline-flex"
          >
            {(["en", "id"] as const).map((code) => {
              const active = locale === code;
              return (
                <button
                  key={code}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setLocale(code)}
                  className={`min-h-7 cursor-pointer rounded-full px-2.5 font-mono text-[11px] font-semibold uppercase transition-colors ${
                    active
                      ? "bg-muted text-foreground"
                      : "text-subtle-foreground hover:text-foreground"
                  }`}
                >
                  {code}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={toggleTheme}
            aria-label={t.nav.toggleTheme}
            className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-full border border-border/90 bg-card/60 text-muted-foreground transition-colors hover:border-border-strong hover:bg-muted/70 hover:text-foreground"
          >
            <Sun className="hidden h-4 w-4 dark:block" aria-hidden="true" />
            <Moon className="h-4 w-4 dark:hidden" aria-hidden="true" />
          </button>

          {isSignedIn ? (
            <Link
              href="/app"
              title={account?.email ?? undefined}
              className="hidden h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-full border border-positive/40 bg-positive/10 px-4 text-[13.5px] font-semibold text-foreground shadow-sm transition-colors hover:bg-positive/20 sm:inline-flex"
            >
              <span className="h-2 w-2 rounded-full bg-positive" aria-hidden="true" />
              <span>Dashboard</span>
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
            </Link>
          ) : (
            <Link
              href="/login"
              className="hidden h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-border-strong bg-card px-4 text-[13.5px] font-semibold text-foreground shadow-sm transition-colors hover:bg-muted sm:inline-flex"
            >
              <span>{t.nav.signIn}</span>
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
            </Link>
          )}

          <button
            ref={menuBtnRef}
            type="button"
            onClick={() => setMobileOpen((open) => !open)}
            aria-expanded={mobileOpen}
            aria-controls="site-mobile-menu"
            aria-label={t.nav.toggleMenu}
            className="flex h-10 w-10 cursor-pointer items-center justify-center rounded-full border border-border bg-card text-foreground transition-colors hover:bg-muted lg:hidden"
          >
            {mobileOpen ? (
              <X className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Menu className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {/* Smooth Animated Mobile Menu */}
      <div
        id="site-mobile-menu"
        aria-hidden={!mobileOpen}
        inert={!mobileOpen ? true : undefined}
        className={`grid overflow-hidden motion-safe:transition-[grid-template-rows,opacity] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)] lg:hidden ${
          mobileOpen
            ? "grid-rows-[1fr] border-t border-border bg-card opacity-100"
            : "pointer-events-none grid-rows-[0fr] opacity-0"
        }`}
      >
        <div className="overflow-hidden">
          <nav aria-label="Mobile" className="flex flex-col gap-1 px-4 py-4">
            {NAV.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  onClick={() => setMobileOpen(false)}
                  className={`flex min-h-11 items-center rounded-[10px] px-3 text-sm font-medium transition-colors ${
                    active
                      ? "bg-muted font-semibold text-foreground"
                      : "text-foreground hover:bg-muted/70"
                  }`}
                >
                  {labels[item.key]}
                </Link>
              );
            })}

            <div className="mt-2 flex items-center justify-between border-t border-border pt-3 sm:hidden">
              <span className="text-xs font-medium text-muted-foreground">
                {locale === "id" ? "Bahasa" : "Language"}
              </span>
              <div
                role="group"
                aria-label={locale === "id" ? "Bahasa" : "Language"}
                className="inline-flex h-9 items-center rounded-full border border-border bg-background p-0.5"
              >
                {(["en", "id"] as const).map((code) => {
                  const active = locale === code;
                  return (
                    <button
                      key={code}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setLocale(code)}
                      className={`min-h-7 cursor-pointer rounded-full px-3 font-mono text-[11px] font-semibold uppercase transition-colors ${
                        active
                          ? "bg-muted text-foreground"
                          : "text-subtle-foreground hover:text-foreground"
                      }`}
                    >
                      {code}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="mt-3 border-t border-border pt-3">
              {isSignedIn ? (
                <Link
                  href="/app"
                  onClick={() => setMobileOpen(false)}
                  className="tg-btn tg-btn-primary inline-flex w-full justify-center"
                >
                  Dashboard
                </Link>
              ) : (
                <Link
                  href="/login"
                  onClick={() => setMobileOpen(false)}
                  className="tg-btn tg-btn-secondary inline-flex w-full justify-center"
                >
                  {t.nav.signIn}
                </Link>
              )}
            </div>
          </nav>
        </div>
      </div>
    </header>
  );
}
