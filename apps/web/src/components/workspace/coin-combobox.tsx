"use client";

import { Check, ChevronDown, Plus, Search, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { CoinLogo } from "@/components/coin-logo";
import { readDeskCache } from "@/lib/desk-cache";
import type { MarketOverviewData, ScanMoversData } from "@/lib/types";

export interface CoinOption {
  symbol: string;
  name: string | null;
  cmcId: number | null;
}

const CUSTOM_SYMBOL_PATTERN = /^[A-Z0-9]{1,20}$/;

// Verified canonical CoinMarketCap IDs resolved directly from `market_assets`.
export const CURATED_COIN_OPTIONS: readonly CoinOption[] = [
  { symbol: "BTC", name: "Bitcoin", cmcId: 1 },
  { symbol: "ETH", name: "Ethereum", cmcId: 1027 },
  { symbol: "SOL", name: "Solana", cmcId: 5426 },
  { symbol: "BNB", name: "BNB", cmcId: 1839 },
  { symbol: "XRP", name: "XRP", cmcId: 52 },
  { symbol: "ADA", name: "Cardano", cmcId: 2010 },
  { symbol: "DOGE", name: "Dogecoin", cmcId: 74 },
  { symbol: "AVAX", name: "Avalanche", cmcId: 5805 },
  { symbol: "LINK", name: "Chainlink", cmcId: 1975 },
  { symbol: "TON", name: "Toncoin", cmcId: 11419 },
  { symbol: "SUI", name: "Sui", cmcId: 20947 },
  { symbol: "NEAR", name: "NEAR Protocol", cmcId: 6535 },
  { symbol: "ONDO", name: "Ondo", cmcId: 21159 },
  { symbol: "UNI", name: "Uniswap", cmcId: 7083 },
  { symbol: "AAVE", name: "Aave", cmcId: 7278 },
  { symbol: "HYPE", name: "Hyperliquid", cmcId: 32196 },
  { symbol: "TRX", name: "TRON", cmcId: 1958 },
  { symbol: "APT", name: "Aptos", cmcId: 21794 },
  { symbol: "TAO", name: "Bittensor", cmcId: 22974 },
  { symbol: "ATOM", name: "Cosmos", cmcId: 3794 },
  { symbol: "ARB", name: "Arbitrum", cmcId: 11841 },
  { symbol: "OP", name: "Optimism", cmcId: 11840 },
  { symbol: "DOT", name: "Polkadot", cmcId: 6636 },
  { symbol: "INJ", name: "Injective", cmcId: 7226 },
  { symbol: "RENDER", name: "Render", cmcId: 5690 },
  { symbol: "SEI", name: "Sei", cmcId: 23149 },
  { symbol: "TIA", name: "Celestia", cmcId: 22861 },
  { symbol: "PENDLE", name: "Pendle", cmcId: 9481 },
  { symbol: "ENA", name: "Ethena", cmcId: 30171 },
  { symbol: "JUP", name: "Jupiter", cmcId: 29210 },
  { symbol: "KAS", name: "Kaspa", cmcId: 20396 },
  { symbol: "WIF", name: "dogwifhat", cmcId: 28752 },
  { symbol: "PEPE", name: "Pepe", cmcId: 24478 },
  { symbol: "SHIB", name: "Shiba Inu", cmcId: 5994 },
  { symbol: "BCH", name: "Bitcoin Cash", cmcId: 1831 },
  { symbol: "LTC", name: "Litecoin", cmcId: 2 },
  { symbol: "XLM", name: "Stellar", cmcId: 512 },
  { symbol: "FIL", name: "Filecoin", cmcId: 2280 },
];

const INITIAL_DROPDOWN_LIMIT = 12;

function collectSessionCoinOptions(): CoinOption[] {
  const bySymbol = new Map<string, CoinOption>();
  for (const item of CURATED_COIN_OPTIONS) {
    bySymbol.set(item.symbol, { ...item });
  }

  const merge = (sym: string | null | undefined, name: string | null | undefined, cmcId: number | null | undefined) => {
    const clean = (sym ?? "").trim().toUpperCase();
    if (!clean) return;
    const prev = bySymbol.get(clean);
    bySymbol.set(clean, {
      symbol: clean,
      name: name?.trim() || prev?.name || null,
      cmcId: typeof cmcId === "number" && cmcId > 0 ? cmcId : (prev?.cmcId ?? null),
    });
  };

  const marketCached = readDeskCache<{ envelopes?: Array<{ tool: string; data: unknown }> }>("market:last");
  for (const env of marketCached?.value?.envelopes ?? []) {
    if (env.tool === "get_market_overview" && env.data && typeof env.data === "object") {
      const ov = env.data as Partial<MarketOverviewData>;
      for (const coin of [ov.btc, ov.eth, ov.sol]) {
        if (coin) merge(coin.symbol, coin.name, coin.cmc_id);
      }
      for (const coin of ov.top_gainers ?? []) merge(coin.symbol, coin.name, coin.cmc_id);
      for (const coin of ov.top_losers ?? []) merge(coin.symbol, coin.name, coin.cmc_id);
    }
  }

  const moversCached = readDeskCache<{ envelopes?: Array<{ tool: string; data: unknown }> }>("movers:last");
  for (const env of moversCached?.value?.envelopes ?? []) {
    if (env.tool === "scan_market_movers" && env.data && typeof env.data === "object") {
      const mv = env.data as Partial<ScanMoversData>;
      for (const coin of mv.movers ?? []) merge(coin.symbol, coin.name, coin.cmc_id);
    }
  }

  return Array.from(bySymbol.values());
}

export function CoinCombobox({
  value,
  disabled = false,
  locale = "en",
  labelId,
  onSelect,
}: {
  value: string;
  disabled?: boolean;
  locale?: "en" | "id";
  labelId?: string;
  onSelect: (symbol: string) => void;
}) {
  const isId = locale === "id";
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [options, setOptions] = useState<readonly CoinOption[]>(CURATED_COIN_OPTIONS);

  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const listboxId = useId();

  const normalizedValue = value.trim().toUpperCase() || "BTC";

  const selectedOption = useMemo(
    () =>
      options.find((item) => item.symbol === normalizedValue) ?? {
        symbol: normalizedValue,
        name: null,
        cmcId: null,
      },
    [normalizedValue, options],
  );

  const filtered = useMemo(() => {
    const clean = query.trim().toLowerCase();
    if (!clean) return options.slice(0, INITIAL_DROPDOWN_LIMIT);
    return options.filter(
      (item) =>
        item.symbol.toLowerCase().includes(clean) ||
        (item.name ? item.name.toLowerCase().includes(clean) : false),
    );
  }, [options, query]);

  const customTicker = query.trim().toUpperCase();
  const showCustomOption =
    customTicker.length > 0 &&
    CUSTOM_SYMBOL_PATTERN.test(customTicker) &&
    !options.some((item) => item.symbol === customTicker);

  const totalSelectable = filtered.length + (showCustomOption ? 1 : 0);

  function openDropdown() {
    if (disabled) return;
    setOptions(collectSessionCoinOptions());
    setQuery("");
    setActiveIndex(0);
    setOpen(true);
    window.requestAnimationFrame(() => searchInputRef.current?.focus());
  }

  function closeDropdown(restoreFocus = false) {
    setOpen(false);
    if (restoreFocus) {
      window.requestAnimationFrame(() => triggerRef.current?.focus());
    }
  }

  function commitSelection(nextSymbol: string) {
    const clean = nextSymbol.trim().toUpperCase();
    if (!clean) return;
    setOpen(false);
    setQuery("");
    onSelect(clean);
  }

  useEffect(() => {
    if (!open) return;
    const onOutside = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeDropdown(true);
      }
    };
    window.addEventListener("mousedown", onOutside);
    window.addEventListener("keydown", onEscape);
    return () => {
      window.removeEventListener("mousedown", onOutside);
      window.removeEventListener("keydown", onEscape);
    };
  }, [open]);

  function handleSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (totalSelectable > 0) {
        setActiveIndex((prev) => (prev + 1) % totalSelectable);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (totalSelectable > 0) {
        setActiveIndex((prev) => (prev - 1 + totalSelectable) % totalSelectable);
      }
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (filtered[activeIndex]) {
        commitSelection(filtered[activeIndex].symbol);
      } else if (showCustomOption) {
        commitSelection(customTicker);
      }
    }
  }

  return (
    <div ref={rootRef} className="relative mt-1.5 w-full">
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-labelledby={labelId}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        onClick={() => (open ? closeDropdown(false) : openDropdown())}
        className="flex min-h-11 w-full cursor-pointer items-center justify-between gap-2.5 rounded-[10px] border border-border-strong/75 bg-input-bg px-3 py-2 text-left transition-colors hover:border-border-strong focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20 disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-10"
      >
        <span className="flex min-w-0 items-center gap-2.5">
          <CoinLogo
            cmcId={selectedOption.cmcId}
            symbol={selectedOption.symbol}
            name={selectedOption.name}
            size="sm"
          />
          <span className="truncate font-mono text-xs font-bold text-foreground">
            {selectedOption.symbol}
          </span>
          {selectedOption.name ? (
            <span className="truncate text-xs text-muted-foreground">
              {selectedOption.name}
            </span>
          ) : null}
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-subtle-foreground transition-transform ${
            open ? "rotate-180" : ""
          }`}
          aria-hidden="true"
        />
      </button>

      {open ? (
        <div className="ct-surface-featured absolute top-full left-0 z-30 mt-1.5 w-full min-w-[240px] max-w-[calc(100vw-2rem)] overflow-hidden rounded-[14px]">
          <div className="flex items-center gap-2 border-b border-border/80 px-3 py-2">
            <Search className="h-3.5 w-3.5 shrink-0 text-subtle-foreground" aria-hidden="true" />
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              autoCapitalize="characters"
              spellCheck={false}
              onChange={(e) => {
                setQuery(e.target.value);
                setActiveIndex(0);
              }}
              onKeyDown={handleSearchKeyDown}
              placeholder={
                isId
                  ? "Cari ticker atau nama koin (BTC, Solana)..."
                  : "Search ticker or coin (BTC, Solana)..."
              }
              aria-label={isId ? "Cari koin utama" : "Search primary coin"}
              className="w-full min-w-0 bg-transparent text-base text-foreground placeholder:text-subtle-foreground focus:outline-none sm:text-xs"
            />
            {query ? (
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setActiveIndex(0);
                  searchInputRef.current?.focus();
                }}
                aria-label={isId ? "Hapus pencarian" : "Clear search"}
                className="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-[6px] text-subtle-foreground hover:bg-muted hover:text-foreground"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <ul
            id={listboxId}
            role="listbox"
            aria-label={isId ? "Daftar koin" : "Coin directory"}
            className="max-h-64 overflow-y-auto overscroll-contain p-1.5"
          >
            {filtered.map((item, idx) => {
              const selected = item.symbol === normalizedValue;
              const highlighted = idx === activeIndex;
              return (
                <li key={item.symbol} role="option" aria-selected={selected}>
                  <button
                    type="button"
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => commitSelection(item.symbol)}
                    className={`flex min-h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-[9px] px-2.5 py-1.5 text-left transition-colors sm:min-h-9 ${
                      highlighted
                        ? "bg-muted/80 text-foreground"
                        : selected
                          ? "bg-primary/10 text-link"
                          : "text-foreground hover:bg-muted/60"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <CoinLogo
                        cmcId={item.cmcId}
                        symbol={item.symbol}
                        name={item.name}
                        size="sm"
                      />
                      <span className="font-mono text-xs font-bold">{item.symbol}</span>
                      {item.name ? (
                        <span className="truncate text-xs text-muted-foreground">{item.name}</span>
                      ) : null}
                    </span>
                    {selected ? (
                      <Check className="h-3.5 w-3.5 shrink-0 text-link" aria-hidden="true" />
                    ) : null}
                  </button>
                </li>
              );
            })}

            {showCustomOption ? (
              <li role="option" aria-selected={false}>
                <button
                  type="button"
                  onMouseEnter={() => setActiveIndex(filtered.length)}
                  onClick={() => commitSelection(customTicker)}
                  className={`flex min-h-10 w-full cursor-pointer items-center gap-2 rounded-[9px] px-2.5 py-1.5 text-left text-xs transition-colors sm:min-h-9 ${
                    activeIndex === filtered.length
                      ? "bg-primary/14 font-semibold text-link"
                      : "text-foreground hover:bg-muted/60"
                  }`}
                >
                  <Plus className="h-3.5 w-3.5 shrink-0 text-link" aria-hidden="true" />
                  <span>
                    {isId ? "Gunakan ticker " : "Use custom ticker "}
                    <strong className="font-mono">{customTicker}</strong>
                  </span>
                </button>
              </li>
            ) : null}

            {filtered.length === 0 && !showCustomOption ? (
              <li className="px-3 py-4 text-center text-xs text-muted-foreground">
                {isId
                  ? "Koin tidak ditemukan. Ketik 1–20 huruf/angka untuk ticker kustom."
                  : "No matching coin. Type 1–20 letters/digits for a custom ticker."}
              </li>
            ) : null}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
