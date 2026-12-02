import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.quant.metrics import (
    evaluate_momentum_with_coverage,
    geometric_relative_strength,
    relative_strength,
    volume_to_mcap,
)

# Authoritative CoinMarketCap canonical tags for pegged stablecoins.
# Explicitly excludes protocol/governance tags like "stablecoin-protocol".
VERIFIED_STABLECOIN_TAGS: frozenset[str] = frozenset(
    {
        "stablecoin",
        "fiat-stablecoin",
        "usd-stablecoin",
        "eur-stablecoin",
        "asset-backed-stablecoin",
        "algorithmic-stablecoin",
    }
)
StablecoinClass = Literal["verified_stablecoin", "non_stablecoin", "unknown"]
AssetUniverseClass = Literal[
    "verified_stablecoin",
    "wrapped_asset",
    "leveraged_token",
    "tokenized_equity_rwa",
    "exchange_token",
    "native_crypto",
    "unknown",
]
UNIVERSE_POLICY_VERSION = "universe_policy_v2"
MOMENTUM_METHODOLOGY_VERSION = "momentum_score_v1"

WRAPPED_TAGS: frozenset[str] = frozenset(
    {"wrapped-tokens", "wrapped-assets", "liquid-staking-tokens"}
)
LEVERAGED_TAGS: frozenset[str] = frozenset({"leveraged-tokens", "3x-long", "3x-short"})
_LEVERAGED_NAME_PHRASES: tuple[str, ...] = (
    "3x long",
    "3x short",
    "3x bull",
    "3x bear",
    "5x long",
    "5x short",
    "leveraged token",
)
TOKENIZED_EQUITY_RWA_TAGS: frozenset[str] = frozenset(
    {
        "tokenized-stock",
        "tokenized-stocks",
        "tokenized-equities",
        "tokenized-etf",
        "tokenized-etfs",
        "rwa-stocks",
        "real-world-assets-stocks",
        "stocks",
        "equities",
    }
)
RWA_CONTEXT_TAGS: frozenset[str] = frozenset(
    {"rwa", "real-world-assets", "real-world-assets-protocols", "ondo-global-markets"}
)
EXCHANGE_TOKEN_TAGS: frozenset[str] = frozenset({"centralized-exchange", "exchange-tokens"})
_EQUITY_NAME_PHRASES: tuple[str, ...] = (
    "tokenized stock",
    "tokenized share",
    "tokenized equity",
    "tokenized equities",
    "tokenized etf",
    "xstock",
    "bstock",
    "ondo tokenized",
    "backed ",
)
_EQUITY_HINT_WORDS: frozenset[str] = frozenset(
    {"stock", "stocks", "equity", "equities", "etf", "etfs", "shares", "tokenized"}
)
DEFAULT_EXCLUDED_MOVER_CLASSES: frozenset[AssetUniverseClass] = frozenset(
    {"verified_stablecoin", "tokenized_equity_rwa", "leveraged_token"}
)

# Multi-horizon crypto volatility-grounded thresholds (percentage points).
# Derived relative to the 10pp sigmoid momentum scale:
#   >= +50% in 7d (5x scale) or >= +100% in 30d (2x price) marks an extended rally;
#   <= -10% in 24h after an extended rally marks a sharp retracement;
#   deceleration of 7d below half of an extended 30d gain with <= 0% 24h marks potential exhaustion.
EXTENDED_7D_PCT = 50.0
EXTENDED_30D_PCT = 100.0
SHARP_RETRACEMENT_24H_PCT = -10.0
EXHAUSTION_7D_RATIO = 0.5
DEFAULT_MIN_TRUSTED_VOLUME_24H_USD = 100_000.0
DEFAULT_MIN_TRUSTED_VOL_TO_MCAP = 0.001
CHASE_HORIZON_RISKS: frozenset[str] = frozenset(
    {"EXTENDED_RALLY", "SHARP_RETRACEMENT", "POTENTIAL_EXHAUSTION"}
)
MultiHorizonRisk = Literal[
    "RECENT_MOMENTUM",
    "EXTENDED_RALLY",
    "SHARP_RETRACEMENT",
    "POTENTIAL_EXHAUSTION",
    "NEUTRAL",
    "INSUFFICIENT_HISTORY",
]


def classify_stablecoin(tags: Sequence[str] | None) -> StablecoinClass:
    """Classify an asset strictly via canonical CMC tags (never ticker substring)."""
    if not isinstance(tags, (list, tuple, set, frozenset)) or len(tags) == 0:
        return "unknown"
    normalized = {str(tag).strip().lower() for tag in tags if str(tag).strip()}
    if not normalized:
        return "unknown"
    if normalized & VERIFIED_STABLECOIN_TAGS:
        return "verified_stablecoin"
    return "non_stablecoin"


def _name_words(name_lower: str) -> set[str]:
    word: list[str] = []
    words: set[str] = set()
    for ch in name_lower:
        if ch.isalnum():
            word.append(ch)
        elif word:
            words.add("".join(word))
            word.clear()
    if word:
        words.add("".join(word))
    return words


def classify_asset_universe(
    tags: Sequence[str] | None,
    *,
    symbol: str | None = None,
    name: str | None = None,
) -> AssetUniverseClass:
    """Classify asset into explicit universe bucket using canonical CMC tags and safe hints.

    Never classifies solely on a ticker ending in 'B' or 'X', avoiding false positives on
    native assets like BNB, OKB, GMX, or AVAX.
    """
    norm_tags = (
        {str(tag).strip().lower() for tag in tags if str(tag).strip()}
        if isinstance(tags, (list, tuple, set, frozenset))
        else set()
    )
    if norm_tags & VERIFIED_STABLECOIN_TAGS:
        return "verified_stablecoin"
    if norm_tags & LEVERAGED_TAGS:
        return "leveraged_token"
    if norm_tags & TOKENIZED_EQUITY_RWA_TAGS:
        return "tokenized_equity_rwa"

    sym_upper = (symbol or "").strip().upper()
    name_lower = (name or "").strip().lower()
    if any(phrase in name_lower for phrase in _LEVERAGED_NAME_PHRASES):
        return "leveraged_token"
    words = _name_words(name_lower)
    has_equity_phrase = any(phrase in name_lower for phrase in _EQUITY_NAME_PHRASES)
    has_equity_word = bool(words & _EQUITY_HINT_WORDS)
    has_rwa_tag = bool(norm_tags & RWA_CONTEXT_TAGS)

    if has_equity_phrase or (has_rwa_tag and has_equity_word):
        return "tokenized_equity_rwa"
    if sym_upper.endswith(("X", "B")) and has_equity_word and (
        "tokenized" in words or "xstock" in words or "bstock" in words or "etf" in words
        or "stock" in words or "equity" in words or "equities" in words or "shares" in words
    ):
        return "tokenized_equity_rwa"
    if norm_tags & WRAPPED_TAGS:
        return "wrapped_asset"
    if norm_tags & EXCHANGE_TOKEN_TAGS:
        return "exchange_token"
    if not norm_tags:
        return "unknown"
    return "native_crypto"


def assess_multi_horizon_risk(
    *,
    change_24h: float | None,
    change_7d: float | None,
    change_30d: float | None,
) -> MultiHorizonRisk:
    """Assess descriptive multi-horizon chase/retracement risk without claiming reversal."""
    if (
        change_7d is None
        or change_30d is None
        or not math.isfinite(change_7d)
        or not math.isfinite(change_30d)
    ):
        return "INSUFFICIENT_HISTORY"
    extended = change_7d >= EXTENDED_7D_PCT or change_30d >= EXTENDED_30D_PCT
    has_24h = change_24h is not None and math.isfinite(change_24h)
    if extended:
        if has_24h and change_24h is not None:
            if change_24h <= SHARP_RETRACEMENT_24H_PCT:
                return "SHARP_RETRACEMENT"
            if (
                change_30d >= EXTENDED_30D_PCT
                and change_7d < change_30d * EXHAUSTION_7D_RATIO
                and change_24h <= 0.0
            ):
                return "POTENTIAL_EXHAUSTION"
        return "EXTENDED_RALLY"
    if has_24h and change_24h is not None and change_24h > 0.0 and change_7d >= 0.0:
        return "RECENT_MOMENTUM"
    return "NEUTRAL"


@dataclass(frozen=True)
class UniverseAsset:
    symbol: str
    cmc_id: int | None = None
    name: str | None = None
    market_cap: float | None = None
    volume_24h: float | None = None
    percent_change_24h: float | None = None
    percent_change_7d: float | None = None
    percent_change_30d: float | None = None
    percent_change_60d: float | None = None


@dataclass(frozen=True)
class ScreenedAsset:
    symbol: str
    cmc_id: int | None
    name: str | None
    market_cap: float | None
    volume_24h: float | None
    volume_to_mcap: float | None
    percent_change_24h: float | None
    percent_change_7d: float | None
    percent_change_30d: float | None
    percent_change_60d: float | None
    rs_vs_btc_7d: float | None
    composite_momentum_score: float | None
    timeframes_available: int
    multi_horizon_risk: MultiHorizonRisk = "INSUFFICIENT_HISTORY"
    rs_vs_btc_7d_arithmetic_pp: float | None = None
    rs_vs_btc_7d_geometric_pct: float | None = None
    low_liquidity_flagged: bool = False
    liquidity_warning: str | None = None
    momentum_weight_coverage: float | None = None
    momentum_missing_timeframes: tuple[str, ...] = ()
    momentum_effective_weights: dict[str, float] = field(default_factory=dict)


def screen_movers(
    assets: list[UniverseAsset],
    *,
    btc_percent_change_7d: float | None,
    min_market_cap_usd: float | None = None,
    min_volume_24h_usd: float | None = None,
    min_vol_to_mcap: float | None = None,
    min_rs_vs_btc_7d: float | None = None,
    max_24h_gain_pct: float | None = None,
    max_7d_gain_pct: float | None = None,
    rank_by: str = "composite_momentum_score",
    limit: int = 20,
    min_trusted_volume_24h_usd: float = DEFAULT_MIN_TRUSTED_VOLUME_24H_USD,
    min_trusted_vol_to_mcap: float = DEFAULT_MIN_TRUSTED_VOL_TO_MCAP,
    exclude_low_liquidity: bool = False,
    exclude_chase_profiles: bool = False,
    dropped_chase: list[str] | None = None,
) -> list[ScreenedAsset]:
    ranked: list[ScreenedAsset] = []
    for asset in assets:
        mom = evaluate_momentum_with_coverage(
            {
                "24h": asset.percent_change_24h,
                "7d": asset.percent_change_7d,
                "30d": asset.percent_change_30d,
                "60d": asset.percent_change_60d,
            }
        )
        score = mom.score
        timeframes = mom.timeframes_available
        ratio = volume_to_mcap(asset.volume_24h, asset.market_cap)
        strength = relative_strength(asset.percent_change_7d, btc_percent_change_7d)
        strength_geom = geometric_relative_strength(
            asset.percent_change_7d,
            btc_percent_change_7d,
        )
        low_liq_reasons: list[str] = []
        if asset.volume_24h is None or asset.volume_24h < min_trusted_volume_24h_usd:
            low_liq_reasons.append(f"vol_24h < ${min_trusted_volume_24h_usd:,.0f}")
        if ratio is not None and ratio < min_trusted_vol_to_mcap:
            low_liq_reasons.append(f"vol/mcap < {min_trusted_vol_to_mcap:.4f}")
        low_liq = bool(low_liq_reasons)
        if exclude_low_liquidity and low_liq:
            continue
        if not _passes(
            asset,
            ratio,
            strength,
            min_market_cap_usd=min_market_cap_usd,
            min_volume_24h_usd=min_volume_24h_usd,
            min_vol_to_mcap=min_vol_to_mcap,
            min_rs_vs_btc_7d=min_rs_vs_btc_7d,
            max_24h_gain_pct=max_24h_gain_pct,
            max_7d_gain_pct=max_7d_gain_pct,
        ):
            continue
        risk = assess_multi_horizon_risk(
            change_24h=asset.percent_change_24h,
            change_7d=asset.percent_change_7d,
            change_30d=asset.percent_change_30d,
        )
        if exclude_chase_profiles and risk in CHASE_HORIZON_RISKS:
            if dropped_chase is not None:
                dropped_chase.append(asset.symbol)
            continue
        ranked.append(
            ScreenedAsset(
                symbol=asset.symbol,
                cmc_id=asset.cmc_id,
                name=asset.name,
                market_cap=asset.market_cap,
                volume_24h=asset.volume_24h,
                volume_to_mcap=ratio,
                percent_change_24h=asset.percent_change_24h,
                percent_change_7d=asset.percent_change_7d,
                percent_change_30d=asset.percent_change_30d,
                percent_change_60d=asset.percent_change_60d,
                rs_vs_btc_7d=strength,
                composite_momentum_score=score,
                timeframes_available=timeframes,
                momentum_weight_coverage=mom.weight_coverage,
                momentum_missing_timeframes=mom.missing_timeframes,
                momentum_effective_weights=mom.effective_weights,
                multi_horizon_risk=risk,
                rs_vs_btc_7d_arithmetic_pp=strength,
                rs_vs_btc_7d_geometric_pct=strength_geom,
                low_liquidity_flagged=low_liq,
                liquidity_warning=(
                    f"Low liquidity ({'; '.join(low_liq_reasons)})" if low_liq_reasons else None
                ),
            )
        )
    ranked.sort(key=lambda row: _sort_key(row, rank_by))
    return ranked[:limit]


def _passes(
    asset: UniverseAsset,
    ratio: float | None,
    strength: float | None,
    *,
    min_market_cap_usd: float | None,
    min_volume_24h_usd: float | None,
    min_vol_to_mcap: float | None,
    min_rs_vs_btc_7d: float | None,
    max_24h_gain_pct: float | None,
    max_7d_gain_pct: float | None = None,
) -> bool:
    if min_market_cap_usd is not None and (
        asset.market_cap is None or asset.market_cap < min_market_cap_usd
    ):
        return False
    if min_volume_24h_usd is not None and (
        asset.volume_24h is None or asset.volume_24h < min_volume_24h_usd
    ):
        return False
    if min_vol_to_mcap is not None and (ratio is None or ratio < min_vol_to_mcap):
        return False
    if min_rs_vs_btc_7d is not None and (strength is None or strength < min_rs_vs_btc_7d):
        return False
    if max_24h_gain_pct is not None and (
        asset.percent_change_24h is None or asset.percent_change_24h > max_24h_gain_pct
    ):
        return False
    if max_7d_gain_pct is not None and (
        asset.percent_change_7d is None or asset.percent_change_7d > max_7d_gain_pct
    ):
        return False
    return True


def _sort_key(row: ScreenedAsset, rank_by: str) -> tuple[bool, float, str]:
    value = getattr(row, rank_by)
    if value is None:
        return (True, 0.0, row.symbol)
    return (False, -float(value), row.symbol)
