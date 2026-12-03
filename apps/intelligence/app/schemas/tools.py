import re
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, field_validator

from app.quant.anomalies import AnomalyDirection, BtcDivergenceType
from app.quant.screening import MultiHorizonRisk
from app.schemas.envelope import StrictModel

FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
SectorSlug = Literal["defi", "ai-big-data", "layer-1", "layer-2", "gaming", "rwa", "memes"]
RankBy = Literal["composite_momentum_score", "rs_vs_btc_7d", "volume_to_mcap"]
RegimeLabel = Literal[
    "RISK_ON_ALTSEASON",
    "BTC_LED_EXPANSION",
    "RISK_OFF_STRESS",
    "RANGE_CONSOLIDATION",
]
RotationSignal = Literal[
    "GAINING_MOMENTUM",
    "LEADING",
    "LAGGING",
    "WEAKENING",
    "NEUTRAL",
    "INSUFFICIENT_DATA",
]
RegimeConfidence = Literal["HIGH", "MEDIUM", "LOW"]
TaxonomySource = Literal["cmc_category", "listings_tag_fallback"]
MarketQualityClass = Literal["TRUSTED_LIQUIDITY", "LOW_LIQUIDITY_THIN_BOOK", "UNKNOWN_LIQUIDITY"]
_SYMBOL = re.compile(r"^[A-Z0-9]{1,20}$")
# Letters and digits in any script, without underscore. Matches str.isalnum().
SYMBOL_PATH_PATTERN = r"^[^\W_]{1,20}$"
SUPPORTED_QUOTE_CURRENCIES: frozenset[str] = frozenset(
    {
        "USD",
        "EUR",
        "GBP",
        "JPY",
        "AUD",
        "CAD",
        "CHF",
        "CNY",
        "HKD",
        "IDR",
        "INR",
        "KRW",
        "MYR",
        "NZD",
        "PHP",
        "PLN",
        "RUB",
        "SEK",
        "SGD",
        "THB",
        "TRY",
        "TWD",
        "VND",
        "ZAR",
        "AED",
        "ARS",
        "BRL",
        "CLP",
        "COP",
        "CZK",
        "DKK",
        "HUF",
        "ILS",
        "MXN",
        "NGN",
        "NOK",
        "PKR",
        "SAR",
        "UAH",
        "BTC",
        "ETH",
        "SOL",
        "BNB",
        "XRP",
        "USDT",
        "USDC",
    }
)


def _normalize_symbol(value: str) -> str:
    symbol = value.strip()
    if not 1 <= len(symbol) <= 20 or not all(ch.isalnum() for ch in symbol):
        raise ValueError("symbol must be 1-20 letters or digits")
    if symbol.isascii():
        symbol = symbol.upper()
        if _SYMBOL.fullmatch(symbol) is None:
            raise ValueError("symbol must be 1-20 letters or digits")
    return symbol


def validate_quote_currency(value: str) -> str:
    currency = value.strip().upper()
    if currency not in SUPPORTED_QUOTE_CURRENCIES:
        raise ValueError(
            f"Unsupported quote_currency '{currency}'. "
            "Use a standard CoinMarketCap fiat or crypto quote (e.g. USD, EUR, GBP, JPY, BTC, ETH)."
        )
    return currency


class QuoteBrief(StrictModel):
    cmc_id: int | None = None
    symbol: str
    name: str | None = None
    price: FiniteFloat | None = None
    market_cap: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    percent_change_24h: FiniteFloat | None = None


class MarketOverviewData(StrictModel):
    quote_currency: str
    total_market_cap: FiniteFloat | None = None
    total_volume_24h: FiniteFloat | None = None
    total_market_cap_change_24h_pct: FiniteFloat | None = None
    btc_dominance: FiniteFloat | None = None
    eth_dominance: FiniteFloat | None = None
    btc_dominance_change_24h: FiniteFloat | None = Field(
        default=None,
        description=(
            "Change in BTC dominance in percentage points, not a percent return. "
            "Identical to btc_dominance_change_24h_pp."
        ),
    )
    btc_dominance_change_24h_pp: FiniteFloat | None = Field(
        default=None,
        description="BTC dominance change over 24h in percentage points.",
    )
    fear_greed_value: FiniteFloat | None = None
    fear_greed_classification: str | None = None
    top50_breadth_positive_pct: FiniteFloat | None = None
    total_market_cap_change_7d_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "7d percent change of total market cap from the historical macro series. "
            "Not comparable with live listings returns when historical_context_skew_hours "
            "exceeds the skew SLA."
        ),
    )
    total_market_cap_change_30d_pct: FiniteFloat | None = None
    btc_dominance_change_7d: FiniteFloat | None = Field(
        default=None,
        description=(
            "Change in BTC dominance over 7d in percentage points. Identical to "
            "btc_dominance_change_7d_pp. Not comparable with live listings returns "
            "when the historical series is skewed."
        ),
    )
    btc_dominance_change_7d_pp: FiniteFloat | None = None
    btc_dominance_change_30d: FiniteFloat | None = Field(
        default=None,
        description="Change in BTC dominance over 30d in percentage points.",
    )
    btc_dominance_change_30d_pp: FiniteFloat | None = None
    fear_greed_avg_7d: FiniteFloat | None = None
    fear_greed_avg_30d: FiniteFloat | None = None
    fear_greed_change_7d: FiniteFloat | None = None
    fear_greed_change_30d: FiniteFloat | None = None
    historical_context_skew_hours: FiniteFloat | None = None
    btc: QuoteBrief | None = None
    eth: QuoteBrief | None = None
    sol: QuoteBrief | None = None
    top_gainers: list[QuoteBrief] = Field(default_factory=list)
    top_losers: list[QuoteBrief] = Field(default_factory=list)


class ScanMoversInput(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "quote_currency": "USD",
                    "min_market_cap_usd": 250000000,
                    "min_volume_24h_usd": 15000000,
                    "max_24h_gain_pct": 18,
                    "rank_by": "composite_momentum_score",
                    "limit": 15,
                    "universe_size": 150,
                }
            ]
        },
    )

    quote_currency: str = "USD"
    min_market_cap_usd: FiniteFloat | None = Field(default=None, ge=0.0)
    min_volume_24h_usd: FiniteFloat | None = Field(default=None, ge=0.0)
    min_vol_to_mcap: FiniteFloat | None = Field(default=None, ge=0.0)
    min_rs_vs_btc_7d: FiniteFloat | None = None
    max_24h_gain_pct: FiniteFloat | None = None
    max_7d_gain_pct: FiniteFloat | None = Field(
        default=None,
        ge=-100.0,
        le=10000.0,
        description=(
            "Optional multi-horizon anti-chase ceiling on 7d percent change in percentage "
            "points (-100.0 to 10000.0). Omit or null to disable."
        ),
    )
    rank_by: RankBy = "composite_momentum_score"
    limit: int = Field(default=20, ge=1, le=50, strict=True)
    universe_size: int = Field(default=150, ge=10, le=200, strict=True)
    deep_scan: bool = False
    include_tokenized_equities: bool = False
    include_leveraged_tokens: bool = False
    min_trusted_volume_24h_usd: FiniteFloat | None = Field(default=None, ge=0.0)
    exclude_low_liquidity: bool = False
    exclude_chase_profiles: bool = Field(
        default=False,
        description=(
            "When true, drop coins already in an extended rally (7d at least 50% or 30d at "
            "least 100%), including sharp retracements and potential exhaustion of those "
            "rallies, before ranking. Default false keeps those coins and labels the risk."
        ),
    )

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class MoverRow(StrictModel):
    cmc_id: int | None = None
    symbol: str
    name: str | None = None
    market_cap: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    volume_to_mcap: FiniteFloat | None = None
    percent_change_24h: FiniteFloat | None = None
    percent_change_7d: FiniteFloat | None = None
    percent_change_30d: FiniteFloat | None = None
    percent_change_60d: FiniteFloat | None = None
    rs_vs_btc_7d: FiniteFloat | None = None
    rs_vs_btc_7d_arithmetic_pp: FiniteFloat | None = None
    rs_vs_btc_7d_geometric_pct: FiniteFloat | None = None
    composite_momentum_score: FiniteFloat | None = None
    timeframes_available: int | None = Field(default=None, ge=0, le=4)
    momentum_weight_coverage: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    momentum_missing_timeframes: list[str] = Field(default_factory=list)
    momentum_effective_weights: dict[str, float] = Field(default_factory=dict)
    low_liquidity_flagged: bool | None = None
    liquidity_warning: str | None = None
    multi_horizon_risk: MultiHorizonRisk | None = Field(
        default=None,
        description=(
            "Descriptive multi-horizon chase/retracement classification derived from "
            "24h/7d/30d returns (not a confirmed reversal signal)."
        ),
    )
    trending_rank: int | None = Field(
        default=None,
        ge=1,
        description="1-based rank in CMC trending/latest for the 24h window. Null when absent.",
    )
    gainer_rank: int | None = Field(
        default=None,
        ge=1,
        description="1-based rank in CMC trending gainers for 24h. Null when absent.",
    )
    most_visited_rank: int | None = Field(
        default=None,
        ge=1,
        description="1-based rank in CMC most-visited for 24h. Null when absent.",
    )
    newly_listed: bool | None = Field(
        default=None,
        description="True when the id is in the latest CMC new-listings window.",
    )


class ScanMoversData(StrictModel):
    quote_currency: str
    rank_by: RankBy
    benchmark_btc_change_7d_pct: FiniteFloat | None = None
    benchmark_timestamp: str | None = None
    movers: list[MoverRow]


class CompareAssetsInput(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "symbols": ["SOL", "AVAX", "NEAR"],
                    "quote_currency": "USD",
                }
            ]
        },
    )

    symbols: list[str] = Field(min_length=2, max_length=8)
    quote_currency: str = "USD"

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, values: list[str]) -> list[str]:
        symbols = [_normalize_symbol(value) for value in values]
        if len(set(symbols)) != len(symbols):
            raise ValueError("symbols must be unique")
        return symbols


class AssetComparison(StrictModel):
    cmc_id: int | None = None
    symbol: str
    name: str | None = None
    price: FiniteFloat | None = None
    market_cap: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    volume_to_mcap: FiniteFloat | None = None
    fdv_to_mcap_ratio: FiniteFloat | None = None
    circulating_supply_pct: FiniteFloat | None = None
    circulating_vs_total_supply_pct: FiniteFloat | None = None
    percent_change_24h: FiniteFloat | None = None
    percent_change_7d: FiniteFloat | None = None
    percent_change_30d: FiniteFloat | None = None
    percent_change_60d: FiniteFloat | None = None
    rs_vs_btc_24h: FiniteFloat | None = None
    rs_vs_btc_7d: FiniteFloat | None = None
    rs_vs_btc_30d: FiniteFloat | None = None
    rs_vs_btc_7d_arithmetic_pp: FiniteFloat | None = None
    rs_vs_btc_7d_geometric_pct: FiniteFloat | None = None
    composite_momentum_score: FiniteFloat | None = None
    timeframes_available: int | None = Field(default=None, ge=0, le=4)
    momentum_weight_coverage: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    momentum_missing_timeframes: list[str] = Field(default_factory=list)
    momentum_effective_weights: dict[str, float] = Field(default_factory=dict)
    annualized_volatility: FiniteFloat | None = None
    max_drawdown: FiniteFloat | None = None


class CompareAssetsData(StrictModel):
    quote_currency: str
    benchmark_btc_change_7d_pct: FiniteFloat | None = None
    benchmark_timestamp: str | None = None
    assets: list[AssetComparison]


class AnalyzeAssetInput(StrictModel):
    symbol: str
    quote_currency: str = "USD"
    include_dex: bool = True

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalize_symbol(value)

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class PricePerformance(StrictModel):
    period: str
    high: FiniteFloat | None = None
    low: FiniteFloat | None = None
    percent_change: FiniteFloat | None = None


class DexContractData(StrictModel):
    platform_name: str
    address: str
    platform_id: int | None = None


class DexSecurityData(StrictModel):
    security_level: str | None = None
    buy_tax: str | None = None
    sell_tax: str | None = None
    sell_tax_pct: FiniteFloat | None = None
    honeypot_status: str | None = None
    mintable_status: str | None = None
    freezable_status: str | None = None
    rug_pull_status: str | None = None
    fake_token_status: str | None = None
    source: str | None = None


class DexPoolData(StrictModel):
    pool_address: str | None = None
    exchange_name: str | None = None
    liquidity_usd: FiniteFloat | None = None


class DexProfileData(StrictModel):
    contracts: list[DexContractData] = Field(default_factory=list)
    security: DexSecurityData | None = None
    top_pool: DexPoolData | None = None
    block_reason: str | None = None


class AirdropSignal(StrictModel):
    status: str
    project_name: str | None = None
    end_date: str | None = None


class HolderTrendData(StrictModel):
    holders: FiniteFloat | None = None
    top10_holding_ratio: FiniteFloat | None = None
    top100_holding_ratio: FiniteFloat | None = None


class AnalyzeAssetData(StrictModel):
    symbol: str
    cmc_id: int | None = None
    name: str | None = None
    quote_currency: str
    price: FiniteFloat | None = None
    market_cap: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    volume_to_mcap: FiniteFloat | None = None
    fdv_to_mcap_ratio: FiniteFloat | None = None
    circulating_supply: FiniteFloat | None = None
    total_supply: FiniteFloat | None = None
    max_supply: FiniteFloat | None = None
    circulating_supply_pct: FiniteFloat | None = None
    circulating_vs_total_supply_pct: FiniteFloat | None = None
    tags: list[str] = Field(default_factory=list)
    percent_change_24h: FiniteFloat | None = None
    percent_change_7d: FiniteFloat | None = None
    percent_change_30d: FiniteFloat | None = None
    percent_change_60d: FiniteFloat | None = None
    rs_vs_btc_24h: FiniteFloat | None = None
    rs_vs_btc_7d: FiniteFloat | None = None
    rs_vs_btc_30d: FiniteFloat | None = None
    rs_vs_btc_7d_arithmetic_pp: FiniteFloat | None = None
    rs_vs_btc_7d_geometric_pct: FiniteFloat | None = None
    benchmark_btc_change_7d_pct: FiniteFloat | None = None
    benchmark_timestamp: str | None = None
    composite_momentum_score: FiniteFloat | None = None
    timeframes_available: int | None = Field(default=None, ge=0, le=4)
    momentum_weight_coverage: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    momentum_missing_timeframes: list[str] = Field(default_factory=list)
    momentum_effective_weights: dict[str, float] = Field(default_factory=dict)
    annualized_volatility: FiniteFloat | None = None
    max_drawdown: FiniteFloat | None = None
    price_performance: list[PricePerformance] = Field(
        default_factory=list,
        description=(
            "Empty when the price-performance endpoint returned no periods or is "
            "tier-restricted. Read field_provenance.price_performance before treating "
            "an empty list as a flat history."
        ),
    )
    dex: DexProfileData | None = None
    airdrop: AirdropSignal | None = None
    holder_trend: HolderTrendData | None = None


class AnalyzeMomentumInput(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "symbols": ["BTC", "ETH", "SOL", "AVAX", "NEAR"],
                    "quote_currency": "USD",
                }
            ]
        },
    )

    symbols: list[str] = Field(min_length=1, max_length=20)
    quote_currency: str = "USD"

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, values: list[str]) -> list[str]:
        symbols = [_normalize_symbol(value) for value in values]
        if len(set(symbols)) != len(symbols):
            raise ValueError("symbols must be unique")
        return symbols


class MomentumRow(StrictModel):
    symbol: str
    cmc_id: int | None = None
    percent_change_1h: FiniteFloat | None = None
    percent_change_24h: FiniteFloat | None = None
    percent_change_7d: FiniteFloat | None = None
    percent_change_30d: FiniteFloat | None = None
    percent_change_60d: FiniteFloat | None = None
    percent_change_90d: FiniteFloat | None = None
    rs_vs_btc_24h: FiniteFloat | None = None
    rs_vs_btc_7d: FiniteFloat | None = None
    rs_vs_btc_30d: FiniteFloat | None = None
    rs_vs_btc_7d_arithmetic_pp: FiniteFloat | None = None
    rs_vs_btc_7d_geometric_pct: FiniteFloat | None = None
    benchmark_btc_change_7d_pct: FiniteFloat | None = None
    benchmark_timestamp: str | None = None
    composite_momentum_score: FiniteFloat | None = None
    timeframes_available: int | None = Field(
        default=None,
        ge=0,
        le=4,
        description=(
            "Count of score horizons with a return (24h, 7d, 30d, 60d). "
            "1h and 90d are returned as context and are not part of this count."
        ),
    )
    momentum_weight_coverage: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    momentum_missing_timeframes: list[str] = Field(default_factory=list)
    momentum_effective_weights: dict[str, float] = Field(default_factory=dict)
    acceleration_7d_vs_30d: FiniteFloat | None = Field(
        default=None,
        description="Cumulative 7d minus 30d return spread in percentage points.",
    )
    daily_rate_spread_7d_vs_30d_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "Normalized average daily return spread: (percent_change_7d / 7) minus "
            "(percent_change_30d / 30) in percentage points per day."
        ),
    )
    compound_daily_rate_spread_7d_vs_30d_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "Compound geometric daily return spread: ((1+r7/100)^(1/7)-1) minus "
            "((1+r30/100)^(1/30)-1) in percentage points per day."
        ),
    )


class AnalyzeMomentumData(StrictModel):
    quote_currency: str
    benchmark_btc_change_7d_pct: FiniteFloat | None = None
    benchmark_timestamp: str | None = None
    assets: list[MomentumRow]


class DetectAnomaliesInput(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "quote_currency": "USD",
                    "universe_size": 150,
                }
            ]
        },
    )

    quote_currency: str = "USD"
    universe_size: int = Field(default=150, ge=10, le=200, strict=True)
    deep_scan: bool = False

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class AnomalyHit(StrictModel):
    symbol: str
    cmc_id: int | None = None
    metric: str
    value: FiniteFloat | None = None
    z_score: FiniteFloat | None = None
    modified_z_score: FiniteFloat | None = None
    direction: AnomalyDirection | None = Field(
        default=None,
        description=(
            "Descriptive statistical tail direction for volume-to-mcap outliers "
            "(HIGH_VOLUME_TO_MCAP, LOW_VOLUME_ILLIQUIDITY, or INSUFFICIENT_DATA); "
            "null for metrics where volume-tail direction does not apply."
        ),
    )
    statistical_classification: str | None = Field(
        default=None,
        description=(
            "Pure statistical outlier classification separate from market quality / tradability."
        ),
    )
    market_quality: MarketQualityClass | None = Field(
        default=None,
        description=(
            "Separate liquidity/tradability tier (TRUSTED_LIQUIDITY, LOW_LIQUIDITY_THIN_BOOK, "
            "or UNKNOWN_LIQUIDITY); anomalies on thin books are flagged, not silently discarded."
        ),
    )
    liquidity_flagged: bool | None = None


class BtcDivergence(StrictModel):
    symbol: str
    cmc_id: int | None = None
    asset_change_24h_pct: FiniteFloat | None = None
    btc_change_24h_pct: FiniteFloat | None = None
    divergence_pct: FiniteFloat | None = None
    divergence_type: BtcDivergenceType | None = None
    market_quality: MarketQualityClass | None = None
    liquidity_flagged: bool | None = None


class DetectAnomaliesData(StrictModel):
    quote_currency: str
    volume_mcap_outliers: list[AnomalyHit]
    price_change_outliers: list[AnomalyHit]
    btc_divergences: list[BtcDivergence]


class MarketRegimeData(StrictModel):
    regime: RegimeLabel | None = None
    total_mcap_change_24h_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "24h percent change of total market cap. Same quantity as "
            "total_market_cap_change_24h_pct."
        ),
    )
    total_market_cap_change_24h_pct: FiniteFloat | None = Field(
        default=None,
        description="Alias of total_mcap_change_24h_pct, matching get_market_overview.",
    )
    btc_dominance_change_24h: FiniteFloat | None = Field(
        default=None,
        description="BTC dominance change over 24h in percentage points, not a percent return.",
    )
    btc_dominance_change_24h_pp: FiniteFloat | None = None
    top50_breadth_positive_pct: FiniteFloat | None = None
    fear_greed_value: FiniteFloat | None = None
    btc_outperforming_median_alt: bool | None = None
    total_market_cap_change_7d_pct: FiniteFloat | None = None
    total_market_cap_change_30d_pct: FiniteFloat | None = None
    btc_dominance_change_7d: FiniteFloat | None = Field(
        default=None,
        description=(
            "BTC dominance change over 7d in percentage points, from the historical macro series."
        ),
    )
    btc_dominance_change_7d_pp: FiniteFloat | None = None
    btc_dominance_change_30d: FiniteFloat | None = Field(
        default=None,
        description="BTC dominance change over 30d in percentage points.",
    )
    btc_dominance_change_30d_pp: FiniteFloat | None = None
    fear_greed_avg_7d: FiniteFloat | None = None
    fear_greed_avg_30d: FiniteFloat | None = None
    fear_greed_change_7d: FiniteFloat | None = None
    fear_greed_change_30d: FiniteFloat | None = None
    signal_conflict: bool = False
    confidence: RegimeConfidence | None = None
    historical_context_skew_hours: FiniteFloat | None = None
    dominant_signals: list[str] = Field(default_factory=list)
    conflicting_signals: list[str] = Field(default_factory=list)
    rationale: list[str] = Field(default_factory=list)


class SectorRotationInput(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "quote_currency": "USD",
                    "sectors": [
                        "defi",
                        "ai-big-data",
                        "layer-1",
                        "layer-2",
                        "gaming",
                        "rwa",
                        "memes",
                    ],
                }
            ]
        },
    )

    quote_currency: str = "USD"
    sectors: list[SectorSlug] | None = None

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class SectorSnapshot(StrictModel):
    sector_slug: SectorSlug
    display_name: str
    constituent_count: int = Field(ge=0)
    median_change_24h_pct: FiniteFloat | None = None
    median_change_7d_pct: FiniteFloat | None = None
    excess_change_24h_vs_market_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "Sector median 24h return minus the matched-horizon non-stablecoin Top-200 "
            "market median 24h return (percentage points). Null if benchmark unavailable "
            "or source timestamps are misaligned."
        ),
    )
    excess_change_7d_vs_market_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "Sector median 7d return minus the matched-horizon non-stablecoin Top-200 "
            "market median 7d return (percentage points). Null if benchmark unavailable "
            "or source timestamps are misaligned."
        ),
    )
    cap_weighted_change_24h_pct: FiniteFloat | None = None
    cap_weighted_change_7d_pct: FiniteFloat | None = None
    breadth_positive_24h_pct: FiniteFloat | None = None
    total_volume_24h: FiniteFloat | None = None
    sector_volume_share_pct: FiniteFloat | None = Field(
        default=None,
        description=(
            "Share of top-200 listings 24h volume, including stablecoins. "
            "This is not a share of get_market_overview.total_volume_24h; those "
            "aggregates use different CoinMarketCap definitions."
        ),
    )
    rotation_signal: RotationSignal | None = None
    rotation_rule: str | None = Field(
        default=None,
        description="Rule id from sector_signal_rules that produced rotation_signal.",
    )
    taxonomy_source: TaxonomySource | None = None
    sample_sufficient: bool | None = None


class RwaAssetBrief(StrictModel):
    rwa_id: int | None = None
    symbol: str | None = None
    name: str | None = None
    asset_type: str | None = None
    rwa_rank: int | None = Field(default=None, ge=1)
    has_tokens: bool | None = None
    price: FiniteFloat | None = None
    market_cap: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    percent_change_24h: FiniteFloat | None = None
    percent_change_7d: FiniteFloat | None = None
    last_updated: str | None = None


class RwaUniverseContext(StrictModel):
    scope: Literal["underlying_rwa_universe"] = "underlying_rwa_universe"
    separated_from_crypto_sectors: bool = True
    total_rwa_assets: int | None = Field(default=None, ge=0)
    sampled_rwa_assets: int = Field(default=0, ge=0)
    asset_type_counts: dict[str, int] = Field(default_factory=dict)
    total_tokenized_market_cap: FiniteFloat | None = None
    total_tokenized_volume_24h: FiniteFloat | None = None
    top_rwa_assets: list[RwaAssetBrief] = Field(default_factory=list)
    source_endpoints: list[str] = Field(default_factory=list)


class SectorRotationData(StrictModel):
    quote_currency: str
    sectors: list[SectorSnapshot]
    unique_constituent_count: int | None = Field(default=None, ge=0)
    overlapping_asset_count: int | None = Field(default=None, ge=0)
    rwa_universe: RwaUniverseContext | None = None


class HistoricalPerformanceInput(StrictModel):
    symbol: str
    quote_currency: str = "USD"
    count: int = Field(default=30, ge=5, le=90)
    interval: Literal["daily"] = "daily"

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalize_symbol(value)

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class HistoricalPerformanceData(StrictModel):
    symbol: str
    cmc_id: int | None = None
    quote_currency: str
    overlap_days: int | None = Field(default=None, ge=0)
    simple_return: FiniteFloat | None = None
    log_return: FiniteFloat | None = None
    annualized_volatility: FiniteFloat | None = None
    max_drawdown: FiniteFloat | None = None
    beta_vs_btc: FiniteFloat | None = None
    correlation_vs_btc: FiniteFloat | None = None


class DerivativesAnalysisInput(StrictModel):
    symbol: str
    quote_currency: str = "USD"

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalize_symbol(value)

    @field_validator("quote_currency")
    @classmethod
    def normalize_quote(cls, value: str) -> str:
        return validate_quote_currency(value)


class DerivativePairObservation(StrictModel):
    market_id: int | None = None
    exchange_id: int | None = None
    exchange_name: str | None = None
    exchange_slug: str | None = None
    market_pair_symbol: str | None = None
    category: str | None = None
    quote_currency: str | None = None
    price: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    open_interest: FiniteFloat | None = None
    funding_rate: FiniteFloat | None = None
    index_price: FiniteFloat | None = None
    index_basis: FiniteFloat | None = None
    outlier_detected: bool | None = Field(
        default=None,
        description=(
            "CoinMarketCap upstream outlier flag only. CoinTrac filters are "
            "local_outlier_detected and local_exclusions."
        ),
    )
    local_outlier_detected: bool = Field(
        default=False,
        description="True when CoinTrac excluded the pair for price dislocation or index basis.",
    )
    exclusions: list[str] = Field(default_factory=list)
    cmc_source_exclusions: list[str] = Field(default_factory=list)
    local_exclusions: list[str] = Field(default_factory=list)
    included_in_open_interest: bool | None = None
    last_updated: str | None = None


class MarketWideLiquidationsContext(StrictModel):
    scope: Literal["market_wide"] = "market_wide"
    attribution: Literal["not_asset_specific"] = "not_asset_specific"
    data_kind: Literal["observed_exchange_aggregate"] = "observed_exchange_aggregate"
    quote_currency: str = "USD"
    total_24h: FiniteFloat | None = None
    long_24h: FiniteFloat | None = None
    short_24h: FiniteFloat | None = None
    total_1h: FiniteFloat | None = None
    total_4h: FiniteFloat | None = None
    last_updated: str | None = None
    source_endpoint: str = "/v5/derivatives/liquidations/quotes/latest"


class DerivativeVenueBrief(StrictModel):
    exchange_id: int | None = None
    name: str | None = None
    slug: str | None = None
    rank: int | None = Field(default=None, ge=1)
    num_market_pairs: int | None = Field(default=None, ge=0)
    exchange_score: FiniteFloat | None = None
    liquidity_score: FiniteFloat | None = None
    volume_24h: FiniteFloat | None = None
    volume_24h_adjusted: FiniteFloat | None = None
    open_interest: FiniteFloat | None = None
    last_updated: str | None = None


class DerivativesVenuesContext(StrictModel):
    scope: Literal["market_wide_venues"] = "market_wide_venues"
    attribution: Literal["not_asset_specific"] = "not_asset_specific"
    quote_currency: str = "USD"
    total_exchanges: int | None = Field(default=None, ge=0)
    sampled_exchanges: int = Field(default=0, ge=0)
    total_open_interest: FiniteFloat | None = None
    total_volume_24h: FiniteFloat | None = None
    venues: list[DerivativeVenueBrief] = Field(default_factory=list)
    source_endpoint: str = "/v5/exchange/derivatives/list"


class ToolAvailability(StrictModel):
    name: str
    mode: Literal["full", "fallback"]
    reason: str | None = None
    execution_kind: Literal[
        "live_cmc_analytics",
        "internal_snapshot",
        "persisted_user_read_only",
    ] | None = None
    requires_scoped_user: bool = False


class CapabilitiesData(StrictModel):
    quota_profile: str
    budget_state: str
    utilization_pct: float | None = Field(
        default=None,
        description=(
            "Percent of the monthly credit budget on a 0-100 scale. "
            "0.1896 means 0.1896 percent used, not 18.96 percent."
        ),
    )
    ledger_status: str
    data_mode: Literal["CACHED", "VERIFIED_SNAPSHOT_FALLBACK"]
    tools: list[ToolAvailability]


class DerivativesAnalysisData(StrictModel):
    symbol: str
    cmc_id: int | None = None
    quote_currency: str
    mode: Literal["derivatives", "spot_stress_proxy"]
    funding_rate: FiniteFloat | None = Field(
        default=None,
        description=(
            "Open-interest-weighted mean of exchange-reported funding rates on included "
            "pairs. Not normalized to a common 8h interval."
        ),
    )
    open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "Total CoinTrac-included derivative OI across retained non-spot pairs "
            "(equals clean_open_interest + cmc_excluded_venue_open_interest; equals "
            "raw_source_open_interest minus locally_excluded_open_interest and "
            "cmc_outlier_excluded_open_interest)."
        ),
    )
    raw_source_open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "Raw sum of positive pair open interest across sampled CMC rows before "
            "CoinTrac local and CMC-outlier exclusions."
        ),
    )
    sampled_open_interest: FiniteFloat | None = Field(
        default=None,
        description="Alias of open_interest retained for backward compatibility.",
    )
    clean_open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "Retained derivative OI from venues without CMC price/volume exclusion "
            "flags (legacy name; filters by CMC venue flags, not dislocation checks)."
        ),
    )
    cmc_excluded_venue_open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "Retained derivative OI on venues where CMC flagged is_cmc_excluded for "
            "price/volume/ranking; included in open_interest (CMC price/volume flags "
            "do not invalidate OI by themselves)."
        ),
    )
    cmc_excluded_venue_oi_share_pct: FiniteFloat | None = Field(
        default=None,
        description="Share of included open_interest residing on CMC-flagged venues.",
    )
    locally_excluded_open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "OI excluded locally by CoinTrac comparability/quality filters "
            "(spot pairs, mixed underlying, duplicate venue contracts, or price dislocation)."
        ),
    )
    cmc_outlier_excluded_open_interest: FiniteFloat | None = Field(
        default=None,
        description=(
            "OI from pairs flagged outlier_detected=True by CoinMarketCap and excluded "
            "by CoinTrac from included open_interest."
        ),
    )
    liquidations_24h: FiniteFloat | None = None
    market_pair_count: int | None = Field(default=None, ge=0)
    sampled_pair_count: int | None = Field(default=None, ge=0)
    open_interest_pairs_included: int | None = Field(default=None, ge=0)
    included_pair_count: int | None = Field(default=None, ge=0)
    clean_oi_pair_count: int | None = Field(
        default=None,
        ge=0,
        description="Included pairs on venues without CMC price/volume exclusion flags.",
    )
    cmc_excluded_venue_pair_count: int | None = Field(
        default=None,
        ge=0,
        description="Included pairs on venues flagged by CMC for price/volume exclusions.",
    )
    locally_excluded_pair_count: int | None = Field(
        default=None,
        ge=0,
        description="Pairs excluded locally by CoinTrac filters.",
    )
    cmc_outlier_excluded_pair_count: int | None = Field(
        default=None,
        ge=0,
        description="Pairs excluded due to CMC pair-level outlier_detected flag.",
    )
    excluded_pair_count: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Total pairs excluded from open_interest "
            "(locally_excluded_pair_count + cmc_outlier_excluded_pair_count)."
        ),
    )
    outlier_pairs_excluded: int | None = Field(
        default=None,
        ge=0,
        description="Alias of excluded_pair_count retained for backward compatibility.",
    )
    sample_limit: int | None = Field(default=None, ge=0)
    sample_selection_method: str | None = None
    earliest_pair_timestamp: str | None = None
    latest_pair_timestamp: str | None = None
    pair_timestamp_spread_seconds: float | None = Field(default=None, ge=0.0)
    venues_timestamp: str | None = None
    venues_vs_pairs_skew_minutes: float | None = Field(default=None, ge=0.0)
    timestamp_warning: str | None = None
    venue_count: int | None = Field(
        default=None,
        ge=0,
        description="Distinct venues contributing to included sampled open_interest.",
    )
    top1_venue_oi_share_pct: FiniteFloat | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Largest single-venue share (%) of included sampled open_interest.",
    )
    top3_venue_oi_share_pct: FiniteFloat | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Top-3 venue combined share (%) of included sampled open_interest.",
    )
    venue_hhi: FiniteFloat | None = Field(
        default=None,
        ge=0.0,
        le=10000.0,
        description="Herfindahl-Hirschman Index (0-10000) across included venues' OI shares.",
    )
    funding_observations_count: int | None = Field(
        default=None,
        ge=0,
        description="Sampled derivative pairs carrying a valid numeric funding_rate.",
    )
    funding_missing_count: int | None = Field(
        default=None,
        ge=0,
        description="Sampled derivative pairs missing a valid funding_rate.",
    )
    market_pairs: list[DerivativePairObservation] = Field(default_factory=list)
    market_wide_liquidations: MarketWideLiquidationsContext | None = None
    derivatives_venues: DerivativesVenuesContext | None = None
    spot_volume_24h: FiniteFloat | None = Field(
        default=None,
        description="Not computed by analyze_derivatives. Use analyze_asset for spot volume.",
    )
    annualized_volatility: FiniteFloat | None = Field(
        default=None,
        description=(
            "Not computed by analyze_derivatives. Use get_historical_performance "
            "when a daily close series is available."
        ),
    )
