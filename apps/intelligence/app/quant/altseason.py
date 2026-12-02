import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

ALTSEASON_METHODOLOGY_VERSION = "altseason_v1"
TARGET_ALT_SAMPLE = 50
MIN_ALT_SAMPLE = 30
ALTCOIN_SEASON_MIN_INDEX = 75.0
BITCOIN_SEASON_MAX_INDEX = 25.0
LEADER_LIMIT = 5

# Same exclusions Blockchain Center applies before counting the top alts:
# stablecoins and asset-backed wrappers. Tokenized equities and leveraged
# tokens are not independent crypto alts either.
EXCLUDED_UNIVERSE_CLASSES = frozenset(
    {
        "verified_stablecoin",
        "wrapped_asset",
        "tokenized_equity_rwa",
        "leveraged_token",
    }
)

AltSeasonLabel = Literal["ALTCOIN_SEASON", "BITCOIN_SEASON", "NEUTRAL"]
HorizonName = Literal["7d", "30d", "90d"]


@dataclass(frozen=True)
class AltcoinQuote:
    cmc_id: int | None
    symbol: str
    name: str
    market_cap: float | None
    return_7d: float | None
    return_30d: float | None
    return_90d: float | None


@dataclass(frozen=True)
class AltSeasonCoin:
    cmc_id: int | None
    symbol: str
    name: str
    market_cap: float | None
    return_90d_pct: float
    excess_vs_btc_90d_pct: float


@dataclass(frozen=True)
class AltSeasonHorizon:
    horizon: HorizonName
    sample_size: int
    outperforming_count: int
    index: float | None
    benchmark_return_pct: float | None


@dataclass(frozen=True)
class AltSeasonComputation:
    index: float | None
    season: AltSeasonLabel | None
    sample_size: int
    target_sample_size: int
    outperforming_count: int
    btc_return_90d_pct: float | None
    median_alt_return_90d_pct: float | None
    horizons: tuple[AltSeasonHorizon, ...]
    leaders: tuple[AltSeasonCoin, ...]
    laggards: tuple[AltSeasonCoin, ...]
    missing_90d_skipped: int
    sample_sufficient: bool


def altcoin_season_label(index: float | None, *, sample_sufficient: bool) -> AltSeasonLabel | None:
    if index is None or not sample_sufficient:
        return None
    if index >= ALTCOIN_SEASON_MIN_INDEX:
        return "ALTCOIN_SEASON"
    if index <= BITCOIN_SEASON_MAX_INDEX:
        return "BITCOIN_SEASON"
    return "NEUTRAL"


def select_alt_cohort(
    quotes: Sequence[AltcoinQuote],
    *,
    target: int = TARGET_ALT_SAMPLE,
) -> tuple[list[AltcoinQuote], int]:
    """Largest alts by market cap that have a finite 90-day simple return."""
    ranked = sorted(
        (
            quote
            for quote in quotes
            if _finite(quote.market_cap) and quote.market_cap is not None and quote.market_cap > 0.0
        ),
        key=lambda quote: quote.market_cap or 0.0,
        reverse=True,
    )
    cohort: list[AltcoinQuote] = []
    missing_90d = 0
    for quote in ranked:
        if not _finite(quote.return_90d):
            missing_90d += 1
            continue
        cohort.append(quote)
        if len(cohort) >= target:
            break
    return cohort, missing_90d


def compute_altcoin_season(
    quotes: Sequence[AltcoinQuote],
    *,
    btc_return_7d: float | None,
    btc_return_30d: float | None,
    btc_return_90d: float | None,
    target: int = TARGET_ALT_SAMPLE,
    minimum: int = MIN_ALT_SAMPLE,
) -> AltSeasonComputation:
    """Share of the top alts whose 90-day simple return beat Bitcoin.

    CMC ``percent_change_*`` values are already in percent. A tie does not count
    as outperformance. The season label needs at least ``minimum`` alts; below
    that the index can still be present so the sample is visible.
    """
    cohort, missing_90d = select_alt_cohort(quotes, target=target)
    sample_ok = len(cohort) >= minimum and _finite(btc_return_90d)
    outperform_90d = _outperform_count(cohort, "return_90d", btc_return_90d)
    index = _index(outperform_90d, len(cohort)) if _finite(btc_return_90d) and cohort else None
    season = altcoin_season_label(index, sample_sufficient=sample_ok)
    horizons = (
        _horizon("7d", cohort, "return_7d", btc_return_7d),
        _horizon("30d", cohort, "return_30d", btc_return_30d),
        _horizon("90d", cohort, "return_90d", btc_return_90d),
    )
    leaders, laggards = _leaders_and_laggards(cohort, btc_return_90d)
    returns_90d = [quote.return_90d for quote in cohort if _finite(quote.return_90d)]
    return AltSeasonComputation(
        index=index,
        season=season,
        sample_size=len(cohort),
        target_sample_size=target,
        outperforming_count=outperform_90d,
        btc_return_90d_pct=btc_return_90d if _finite(btc_return_90d) else None,
        median_alt_return_90d_pct=_median([float(value) for value in returns_90d if value is not None]),
        horizons=horizons,
        leaders=tuple(leaders),
        laggards=tuple(laggards),
        missing_90d_skipped=missing_90d,
        sample_sufficient=sample_ok,
    )


def _horizon(
    horizon: HorizonName,
    cohort: Sequence[AltcoinQuote],
    field: str,
    benchmark: float | None,
) -> AltSeasonHorizon:
    if not _finite(benchmark):
        return AltSeasonHorizon(horizon, 0, 0, None, None)
    count = _outperform_count(cohort, field, benchmark)
    sample = sum(1 for quote in cohort if _finite(getattr(quote, field)))
    return AltSeasonHorizon(
        horizon=horizon,
        sample_size=sample,
        outperforming_count=count,
        index=_index(count, sample),
        benchmark_return_pct=benchmark,
    )


def _outperform_count(cohort: Sequence[AltcoinQuote], field: str, benchmark: float | None) -> int:
    if not _finite(benchmark):
        return 0
    count = 0
    for quote in cohort:
        value = getattr(quote, field)
        if _finite(value) and value is not None and benchmark is not None and value > benchmark:
            count += 1
    return count


def _leaders_and_laggards(
    cohort: Sequence[AltcoinQuote],
    btc_return_90d: float | None,
) -> tuple[list[AltSeasonCoin], list[AltSeasonCoin]]:
    if not _finite(btc_return_90d) or btc_return_90d is None:
        return [], []
    ranked = sorted(
        cohort,
        key=lambda quote: (quote.return_90d or 0.0) - btc_return_90d,
        reverse=True,
    )
    if len(ranked) <= 1:
        return ([_coin(ranked[0], btc_return_90d)] if ranked else []), []
    take = min(LEADER_LIMIT, len(ranked) // 2)
    if take <= 0:
        return [], []
    leaders = [_coin(quote, btc_return_90d) for quote in ranked[:take]]
    laggards = [_coin(quote, btc_return_90d) for quote in reversed(ranked[-take:])]
    return leaders, laggards


def _coin(quote: AltcoinQuote, btc_return_90d: float) -> AltSeasonCoin:
    alt_return = float(quote.return_90d or 0.0)
    return AltSeasonCoin(
        cmc_id=quote.cmc_id,
        symbol=quote.symbol,
        name=quote.name,
        market_cap=quote.market_cap,
        return_90d_pct=alt_return,
        excess_vs_btc_90d_pct=alt_return - btc_return_90d,
    )


def _index(count: int, sample: int) -> float | None:
    if sample <= 0:
        return None
    return round(100.0 * count / sample, 1)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _finite(value: float | None) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)
