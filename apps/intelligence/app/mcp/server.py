import asyncio
import json
import logging
import time
from collections.abc import Awaitable
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from app.api.deps import check_mcp_tool_limit, current_mcp_auth
from app.core.config import get_settings
from app.quant.hidden_gems import HIDDEN_GEM_SCORE_VERSION
from app.schemas.envelope import EvidenceEnvelope
from app.schemas.hidden_gems import (
    DiscoveryTrackType,
    HiddenGemCandidatesData,
    HiddenGemCandidatesInput,
    HiddenGemDetailData,
    HiddenGemDetailInput,
    HiddenGemQualityStatsData,
    HiddenGemQualityStatsInput,
    TradingHorizonType,
)
from app.schemas.tools import (
    SYMBOL_PATH_PATTERN,
    AnalyzeAssetData,
    AnalyzeAssetInput,
    AnalyzeMomentumData,
    AnalyzeMomentumInput,
    CapabilitiesData,
    CompareAssetsData,
    CompareAssetsInput,
    DerivativesAnalysisData,
    DerivativesAnalysisInput,
    DetectAnomaliesData,
    DetectAnomaliesInput,
    HistoricalPerformanceData,
    HistoricalPerformanceInput,
    MarketOverviewData,
    MarketRegimeData,
    RankBy,
    ScanMoversData,
    ScanMoversInput,
    SectorRotationData,
    SectorRotationInput,
    SectorSlug,
)
from app.services import intelligence as workflows
from app.services.evidence import EvidenceWriter, RequestLog, SupabaseEvidenceWriter
from app.services.hidden_gems import get_hidden_gem_service
from app.services.intelligence import ServiceDeps

logger = logging.getLogger("cointrac")
_PENDING_LOGS: set[asyncio.Task[None]] = set()

_LOCAL_TOOL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
_MARKET_TOOL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)


class CoinTracMCPServer(MCPServer):
    """MCP server that advertises only canonical `cointrac://*` resources."""


mcp = CoinTracMCPServer(
    "CoinTrac Market Intelligence",
    instructions=(
        "Pilih tool dari tugas pengguna. get_market_overview untuk snapshot makro; "
        "analyze_market_regime untuk label regime; scan_market_movers untuk filter; "
        "detect_market_anomalies untuk outlier; compare_assets untuk 2-8 aset; "
        "analyze_asset untuk satu aset; analyze_momentum untuk beberapa ticker; "
        "analyze_sector_rotation untuk sektor; get_historical_performance untuk risiko "
        "historis; analyze_derivatives untuk derivatif; list_hidden_gem_candidates, "
        "get_hidden_gem_detail, dan get_hidden_gem_quality_stats untuk riset & outcome "
        "Hidden Gems milik akun pengguna. Panggil get_capabilities dulu "
        "bila perlu tahu tier, persentase budget, dan tool yang sedang fallback. "
        "Resources: resources/list mengembalikan 3 URI statis; panggil resources/templates/list "
        "untuk 3 URI template (assets/{symbol}/profile, evidence/{evidence_id}, "
        "hidden-gems/candidates/{candidate_id}). "
        "Argumen prompts selalu berupa string (mis. 'BTC,ETH'). "
        "Jangan sebut data sebagai realtime. Angka yang hilang tetap null."
    ),
)
_deps: ServiceDeps | None = None
_writer: EvidenceWriter | None = None


def set_service_deps(deps: ServiceDeps | None) -> None:
    global _deps
    _deps = deps


def set_evidence_writer(writer: EvidenceWriter | None) -> None:
    global _writer
    _writer = writer


def _evidence_writer() -> EvidenceWriter:
    return _writer if _writer is not None else SupabaseEvidenceWriter()


def _format_validation_error(tool_name: str, exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(piece) for piece in err.get("loc", ()))
        msg = str(err.get("msg", "invalid value"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    summary = "; ".join(parts) if parts else "invalid arguments"
    return f"Invalid input for {tool_name}: {summary}"


def _build_input[M: BaseModel](model_cls: type[M], tool_name: str, **kwargs: object) -> M:
    try:
        return model_cls(**kwargs)
    except ValidationError as exc:
        raise ToolError(_format_validation_error(tool_name, exc)) from None


def _validated_quote(tool_name: str, quote_currency: str) -> str:
    from app.schemas.tools import validate_quote_currency

    try:
        return validate_quote_currency(quote_currency)
    except ValueError as exc:
        raise ToolError(f"Invalid input for {tool_name}: quote_currency: {exc}") from None


def _require_scoped_mcp_user(tool_name: str) -> str:
    record = current_mcp_auth.get()
    user_id = record.user_id.strip() if record is not None and record.user_id else ""
    if not user_id:
        raise ToolError(
            f"Authentication required for '{tool_name}': provide an account-scoped API key "
            "or OAuth session bound to a CoinTrac user account."
        )
    return user_id


async def _emit_request_log(entry: RequestLog) -> None:
    try:
        await _evidence_writer().log_request(entry)
    except Exception:
        logger.info("mcp request log skipped tool=%s", entry.tool_name)


async def _finish_request_log(entry: RequestLog) -> None:
    """Record the call without holding the MCP or REST payload on a database insert.

    One event-loop turn lets the in-memory writer finish before tests read it.
    A Supabase insert yields at the thread handoff, so the response is not blocked
    on the network round trip.
    """
    task = asyncio.create_task(_emit_request_log(entry))
    _PENDING_LOGS.add(task)
    task.add_done_callback(_PENDING_LOGS.discard)
    await asyncio.sleep(0)


async def _tracked(name: str, awaitable: Awaitable[EvidenceEnvelope]) -> dict[str, object]:
    record = current_mcp_auth.get()
    if record is not None:
        retry_after = await check_mcp_tool_limit(record)
        if retry_after is not None:
            close = getattr(awaitable, "close", None)
            if callable(close):
                close()
            raise ToolError(
                f"Rate limit exceeded for tool '{name}'. Retry after {retry_after} seconds "
                f"(all tools share the account rate limit). retry_after_seconds={retry_after}"
            )
    started = time.perf_counter()
    status_code = 200
    evidence_id: str | None = None
    cache_hit = False
    credit_cost = 0
    timeout_seconds = get_settings().mcp_tool_timeout_seconds
    try:
        envelope = await asyncio.wait_for(awaitable, timeout=timeout_seconds)
        payload = envelope.model_dump(mode="json")
        evidence = payload["evidence"]
        evidence_id = str(evidence["evidence_id"])
        cache_hit = bool(evidence["cache_hit"])
        credit_cost = int(evidence["cmc_credit_cost"])
        return payload
    except TimeoutError:
        status_code = 504
        logger.warning("mcp tool timeout tool=%s timeout_s=%.1f", name, timeout_seconds)
        raise ToolError(
            f"Tool '{name}' timed out after {timeout_seconds:.0f}s. Please retry."
        ) from None
    except ToolError:
        status_code = 400
        raise
    except Exception as exc:
        status_code = 500
        logger.warning("mcp tool internal error tool=%s error_type=%s", name, type(exc).__name__)
        raise ToolError(
            f"Tool '{name}' encountered an internal error. Please retry later."
        ) from None
    finally:
        latency_ms = int((time.perf_counter() - started) * 1000)
        await _finish_request_log(
            RequestLog(
                api_key_id=record.persisted_key_id if record is not None else None,
                user_id=record.user_id if record is not None else None,
                surface="mcp",
                tool_name=name,
                status_code=status_code,
                latency_ms=latency_ms,
                cache_hit=cache_hit,
                credit_cost=credit_cost,
                evidence_id=evidence_id,
            )
        )


@mcp.tool(
    description=(
        "Pakai tool ini untuk melihat tier, persentase budget, dan tool yang full atau fallback. "
        "Jangan pakai untuk harga atau analisis pasar. Tidak butuh input dan tidak memanggil CMC."
    ),
    annotations=_LOCAL_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def get_capabilities() -> EvidenceEnvelope[CapabilitiesData]:
    """Budget and tool mode. Zero CoinMarketCap credits."""
    return await _tracked("get_capabilities", workflows.get_capabilities(deps=_deps))  # type: ignore[return-value]


@mcp.tool(
    description=(
        "Pakai tool ini untuk snapshot makro (market cap, dominasi, Fear and Greed). "
        "Jangan pakai untuk label regime. Butuh input quote_currency opsional."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def get_market_overview(
    quote_currency: Annotated[
        str,
        Field(
            description=(
                "Fiat or crypto quote currency code for market cap, volume, and prices "
                "(ISO/CMC ticker, e.g. 'USD', 'EUR', 'BTC'). Default: 'USD'."
            ),
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
) -> EvidenceEnvelope[MarketOverviewData]:
    """Macro snapshot."""
    validated_quote = _validated_quote("get_market_overview", quote_currency)
    return await _tracked(  # type: ignore[return-value]
        "get_market_overview",
        workflows.get_market_overview(validated_quote, deps=_deps),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk label regime deterministik. "
        "Jangan pakai untuk daftar koin yang naik. Butuh input quote_currency opsional."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def analyze_market_regime(
    quote_currency: Annotated[
        str,
        Field(
            description=(
                "Quote currency code for macro market-cap metrics (e.g. 'USD'). Default: 'USD'."
            ),
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
) -> EvidenceEnvelope[MarketRegimeData]:
    """Regime classification."""
    validated_quote = _validated_quote("analyze_market_regime", quote_currency)
    return await _tracked(  # type: ignore[return-value]
        "analyze_market_regime",
        workflows.analyze_market_regime(
            deps=_deps,
            quote_currency=validated_quote,
        ),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk menyaring mover dengan aturan likuiditas dan momentum. "
        "Jangan pakai untuk outlier statistik. Butuh input filter opsional dan universe_size."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def scan_market_movers(
    quote_currency: Annotated[
        str,
        Field(
            description="Quote currency code for price, market cap, and volume (default: 'USD').",
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
    min_market_cap_usd: Annotated[
        float | None,
        Field(
            description=(
                "Optional minimum market capitalization floor in quote currency units "
                "(e.g. 100000000 for $100M USD). Omit or null for no floor."
            ),
            ge=0,
        ),
    ] = None,
    min_volume_24h_usd: Annotated[
        float | None,
        Field(
            description=(
                "Optional minimum 24-hour spot volume floor in quote currency units "
                "(e.g. 10000000 for $10M USD). Omit or null for no floor."
            ),
            ge=0,
        ),
    ] = None,
    min_vol_to_mcap: Annotated[
        float | None,
        Field(
            description=(
                "Optional minimum 24h volume-to-market-cap ratio as a decimal "
                "(e.g. 0.05 means 5% daily turnover, NOT 5). Omit or null for no floor."
            ),
            ge=0,
        ),
    ] = None,
    min_rs_vs_btc_7d: Annotated[
        float | None,
        Field(
            description=(
                "Optional minimum 7-day relative strength vs BTC in percentage points "
                "(asset 7d % minus BTC 7d %, e.g. 0.0 for outperforming BTC)."
            ),
        ),
    ] = None,
    max_24h_gain_pct: Annotated[
        float | None,
        Field(
            description=(
                "Optional anti-chase ceiling on 24h percent change in percentage points "
                "(e.g. 20.0 excludes assets already up >20% in 24h)."
            ),
        ),
    ] = None,
    max_7d_gain_pct: Annotated[
        float | None,
        Field(
            description=(
                "Optional multi-horizon anti-chase ceiling on 7d percent change in percentage "
                "points (-100.0 to 10000.0; e.g. 40.0 excludes assets already up >40% in 7d). "
                "Omit or null to disable."
            ),
            ge=-100.0,
            le=10000.0,
        ),
    ] = None,
    rank_by: Annotated[
        RankBy,
        Field(
            description=(
                "Ranking metric for matching assets: 'composite_momentum_score', "
                "'rs_vs_btc_7d', or 'volume_to_mcap'. Default: 'composite_momentum_score'."
            ),
        ),
    ] = "composite_momentum_score",
    limit: Annotated[
        int,
        Field(
            description="Maximum number of ranked movers to return (integer, 1–50). Default: 20.",
            ge=1,
            le=50,
        ),
    ] = 20,
    universe_size: Annotated[
        int,
        Field(
            description="Top market-cap listings count to screen (integer, 10–200). Default: 150.",
            ge=10,
            le=200,
        ),
    ] = 150,
    deep_scan: Annotated[
        bool,
        Field(
            description=(
                "Optional. Page listings up to 1000 only when the effective profile is startup "
                "and the budget is NORMAL. Otherwise the request stays on universe_size."
            ),
        ),
    ] = False,
    include_tokenized_equities: Annotated[
        bool,
        Field(
            description=(
                "Optional opt-in flag to include tokenized equity/ETF RWA listings in mover "
                "rankings. Default: false (excluded under universe_policy_v2)."
            ),
        ),
    ] = False,
    include_leveraged_tokens: Annotated[
        bool,
        Field(
            description=(
                "Optional opt-in flag to include leveraged tokens in mover rankings. "
                "Default: false (excluded under universe_policy_v2)."
            ),
        ),
    ] = False,
    min_trusted_volume_24h_usd: Annotated[
        float | None,
        Field(
            description=(
                "Threshold in quote currency below which assets receive a low_liquidity_flagged "
                "warning (default: 100000 USD when omitted)."
            ),
            ge=0,
        ),
    ] = None,
    exclude_low_liquidity: Annotated[
        bool,
        Field(
            description=(
                "When true, exclude low-liquidity flagged assets (below "
                "min_trusted_volume_24h_usd or min_trusted_vol_to_mcap) from mover rankings."
            ),
        ),
    ] = False,
    exclude_chase_profiles: Annotated[
        bool,
        Field(
            description=(
                "When true, remove coins already in an extended rally (7d at least 50% or "
                "30d at least 100%), including sharp retracements and potential exhaustion "
                "of those rallies, before ranking. Default false keeps them and labels the risk."
            ),
        ),
    ] = False,
) -> EvidenceEnvelope[ScanMoversData]:
    """Rule-based mover screen."""
    params = _build_input(
        ScanMoversInput,
        "scan_market_movers",
        quote_currency=quote_currency,
        min_market_cap_usd=min_market_cap_usd,
        min_volume_24h_usd=min_volume_24h_usd,
        min_vol_to_mcap=min_vol_to_mcap,
        min_rs_vs_btc_7d=min_rs_vs_btc_7d,
        max_24h_gain_pct=max_24h_gain_pct,
        max_7d_gain_pct=max_7d_gain_pct,
        rank_by=rank_by,
        limit=limit,
        universe_size=universe_size,
        deep_scan=deep_scan,
        include_tokenized_equities=include_tokenized_equities,
        include_leveraged_tokens=include_leveraged_tokens,
        min_trusted_volume_24h_usd=min_trusted_volume_24h_usd,
        exclude_low_liquidity=exclude_low_liquidity,
        exclude_chase_profiles=exclude_chase_profiles,
    )
    return await _tracked(  # type: ignore[return-value]
        "scan_market_movers", workflows.scan_market_movers(params, deps=_deps)
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk outlier volume dan divergensi terhadap BTC. "
        "Jangan pakai untuk filter momentum biasa. Butuh input universe_size opsional."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def detect_market_anomalies(
    quote_currency: Annotated[
        str,
        Field(
            description="Quote currency code for listings quotes (e.g. 'USD'). Default: 'USD'.",
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
    universe_size: Annotated[
        int,
        Field(
            description="Top market-cap listings count to scan (integer, 10–200). Default: 150.",
            ge=10,
            le=200,
        ),
    ] = 150,
    deep_scan: Annotated[
        bool,
        Field(
            description=(
                "Optional. Page listings up to 1000 only when the effective profile is startup "
                "and the budget is NORMAL. Otherwise the request stays on universe_size."
            ),
        ),
    ] = False,
) -> EvidenceEnvelope[DetectAnomaliesData]:
    """Statistical outlier scan."""
    params = _build_input(
        DetectAnomaliesInput,
        "detect_market_anomalies",
        quote_currency=quote_currency,
        universe_size=universe_size,
        deep_scan=deep_scan,
    )
    return await _tracked(  # type: ignore[return-value]
        "detect_market_anomalies",
        workflows.detect_market_anomalies(params, deps=_deps),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk membandingkan 2 sampai 8 aset. "
        "Jangan pakai untuk satu aset saja. Butuh input symbols."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def compare_assets(
    symbols: Annotated[
        list[str],
        Field(
            description=(
                "List of 2 to 8 unique cryptocurrency ticker symbols (1–20 uppercase "
                "alphanumeric chars each, e.g. ['SOL', 'AVAX', 'NEAR'])."
            ),
            min_length=2,
            max_length=8,
        ),
    ],
    quote_currency: Annotated[
        str,
        Field(
            description="Quote currency code for comparison metrics (e.g. 'USD'). Default: 'USD'.",
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
) -> EvidenceEnvelope[CompareAssetsData]:
    """Side-by-side asset comparison."""
    params = _build_input(
        CompareAssetsInput,
        "compare_assets",
        symbols=symbols,
        quote_currency=quote_currency,
    )
    return await _tracked(  # type: ignore[return-value]
        "compare_assets", workflows.compare_assets(params, deps=_deps)
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk profil satu aset dan CMC ID kanonik. "
        "Jangan pakai untuk perbandingan banyak aset. Butuh input symbol."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def analyze_asset(
    symbol: Annotated[
        str,
        Field(
            description=(
                "Single cryptocurrency ticker symbol (1–20 alphanumeric chars, e.g. 'SOL', "
                "'BTC'). Resolved canonically to numeric CMC ID via market_assets."
            ),
            min_length=1,
            max_length=20,
        ),
    ],
    quote_currency: Annotated[
        str,
        Field(
            description=(
                "Quote currency code for price, cap, and volume (e.g. 'USD'). Default: 'USD'."
            ),
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
    include_dex: Annotated[
        bool,
        Field(
            description=(
                "Whether to call optional CoinMarketCap DEX security, pool, and holder endpoints "
                "(set false to minimize credit usage when only CEX spot/risk metrics are needed)."
            ),
        ),
    ] = True,
) -> EvidenceEnvelope[AnalyzeAssetData]:
    """Single-asset profile."""
    params = _build_input(
        AnalyzeAssetInput,
        "analyze_asset",
        symbol=symbol,
        quote_currency=quote_currency,
        include_dex=include_dex,
    )
    return await _tracked(  # type: ignore[return-value]
        "analyze_asset", workflows.analyze_asset(params, deps=_deps)
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk momentum multi-horizon pada ticker yang disebut. "
        "Jangan pakai untuk menyaring seluruh pasar. Butuh input symbols."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def analyze_momentum(
    symbols: Annotated[
        list[str],
        Field(
            description=(
                "List of 1 to 20 unique cryptocurrency ticker symbols (1–20 alphanumeric "
                "chars each, e.g. ['BTC', 'ETH', 'SOL'])."
            ),
            min_length=1,
            max_length=20,
        ),
    ],
    quote_currency: Annotated[
        str,
        Field(
            description="Quote currency code for quote returns (e.g. 'USD'). Default: 'USD'.",
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
) -> EvidenceEnvelope[AnalyzeMomentumData]:
    """Multi-timeframe momentum."""
    params = _build_input(
        AnalyzeMomentumInput,
        "analyze_momentum",
        symbols=symbols,
        quote_currency=quote_currency,
    )
    return await _tracked(  # type: ignore[return-value]
        "analyze_momentum", workflows.analyze_momentum(params, deps=_deps)
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk rotasi dan breadth sektor. "
        "Jangan pakai untuk profil satu koin. Butuh input sectors opsional."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def analyze_sector_rotation(
    quote_currency: Annotated[
        str,
        Field(
            description=(
                "Quote currency code for sector cap/volume metrics (e.g. 'USD'). Default: 'USD'."
            ),
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
    sectors: Annotated[
        list[SectorSlug] | None,
        Field(
            description=(
                "Optional subset of canonical sector slugs to evaluate: 'defi', 'ai-big-data', "
                "'layer-1', 'layer-2', 'gaming', 'rwa', 'memes'. Omit or null for all 7 sectors."
            ),
        ),
    ] = None,
) -> EvidenceEnvelope[SectorRotationData]:
    """Sector breadth and rotation."""
    params = _build_input(
        SectorRotationInput,
        "analyze_sector_rotation",
        quote_currency=quote_currency,
        sectors=sectors,
    )
    return await _tracked(  # type: ignore[return-value]
        "analyze_sector_rotation",
        workflows.analyze_sector_rotation(params, deps=_deps),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk volatilitas, drawdown, dan beta historis. "
        "Jangan pakai bila yang diminta hanya harga terkini. Butuh input symbol."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def get_historical_performance(
    symbol: Annotated[
        str,
        Field(
            description=(
                "Single cryptocurrency ticker symbol (1–20 alphanumeric chars, e.g. 'SOL')."
            ),
            min_length=1,
            max_length=20,
        ),
    ],
    quote_currency: Annotated[
        str,
        Field(
            description="Quote currency code for daily OHLCV closes (e.g. 'USD'). Default: 'USD'.",
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
    count: Annotated[
        int,
        Field(
            description="Number of daily UTC close candles to fetch (integer, 5–90). Default: 30.",
            ge=5,
            le=90,
        ),
    ] = 30,
) -> EvidenceEnvelope[HistoricalPerformanceData]:
    """Historical risk versus BTC."""
    params = _build_input(
        HistoricalPerformanceInput,
        "get_historical_performance",
        symbol=symbol,
        quote_currency=quote_currency,
        count=count,
    )
    return await _tracked(  # type: ignore[return-value]
        "get_historical_performance",
        workflows.get_historical_performance(params, deps=_deps),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk open interest dan funding derivatif, atau proxy spot yang jujur. "
        "Jangan pakai untuk market cap spot saja. Butuh input symbol."
    ),
    annotations=_MARKET_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def analyze_derivatives(
    symbol: Annotated[
        str,
        Field(
            description=(
                "Single cryptocurrency ticker symbol (1–20 alphanumeric chars, e.g. 'BTC')."
            ),
            min_length=1,
            max_length=20,
        ),
    ],
    quote_currency: Annotated[
        str,
        Field(
            description=(
                "Quote currency code for USD-notional open interest (e.g. 'USD'). Default: 'USD'."
            ),
            min_length=2,
            max_length=10,
        ),
    ] = "USD",
) -> EvidenceEnvelope[DerivativesAnalysisData]:
    """Derivatives or spot-stress proxy."""
    params = _build_input(
        DerivativesAnalysisInput,
        "analyze_derivatives",
        symbol=symbol,
        quote_currency=quote_currency,
    )
    return await _tracked(  # type: ignore[return-value]
        "analyze_derivatives",
        workflows.analyze_derivatives(params, deps=_deps),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk daftar kandidat Hidden Gem yang sudah dipersist untuk akun "
        "pengguna (read-only, tanpa memanggil CMC). Jangan pakai untuk menjalankan scan baru."
    ),
    annotations=_LOCAL_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def list_hidden_gem_candidates(
    track: Annotated[
        DiscoveryTrackType | None,
        Field(description="Optional discovery track filter: 'EARLY' or 'CONFIRMED'."),
    ] = None,
    horizon: Annotated[
        TradingHorizonType | None,
        Field(description="Optional trading horizon filter: 'SHORT_TERM' or 'SWING'."),
    ] = None,
    min_score: Annotated[
        float | None,
        Field(
            description="Optional minimum adjusted score filter (0.0 to 100.0).",
            ge=0.0,
            le=100.0,
        ),
    ] = None,
    confidence: Annotated[
        Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] | None,
        Field(
            description=(
                "Optional confidence level filter: 'HIGH', 'MEDIUM', 'LOW', or 'INSUFFICIENT'."
            )
        ),
    ] = None,
    classification: Annotated[
        str | None,
        Field(description="Optional classification filter, e.g. 'HIGH_QUALITY_CANDIDATE'."),
    ] = None,
    eligibility: Annotated[
        str | None,
        Field(description="Optional eligibility status filter, e.g. 'ELIGIBLE' or 'WATCH'."),
    ] = None,
    run_id: Annotated[
        str | None,
        Field(description="Optional scan run UUID to restrict results to a single scan."),
    ] = None,
    latest_run_only: Annotated[
        bool,
        Field(
            description=(
                "When true (default) and run_id is omitted, restrict results to the user's "
                "latest completed scan run."
            ),
        ),
    ] = True,
    deduplicate_by_asset: Annotated[
        bool,
        Field(
            description=(
                "When true (default), deduplicate multiple track/horizon rows per asset by "
                "keeping the highest adjusted_score view."
            ),
        ),
    ] = True,
    limit: Annotated[
        int,
        Field(
            description="Maximum number of candidates to return (1-200). Default: 50.",
            ge=1,
            le=200,
        ),
    ] = 50,
    offset: Annotated[
        int,
        Field(description="Zero-based pagination offset (>= 0). Default: 0.", ge=0),
    ] = 0,
) -> EvidenceEnvelope[HiddenGemCandidatesData]:
    """Read-only list of persisted Hidden Gem candidates for the authenticated user."""
    user_id = _require_scoped_mcp_user("list_hidden_gem_candidates")
    params = _build_input(
        HiddenGemCandidatesInput,
        "list_hidden_gem_candidates",
        track=track,
        horizon=horizon,
        min_score=min_score,
        confidence=confidence,
        classification=classification,
        eligibility=eligibility,
        run_id=run_id,
        latest_run_only=latest_run_only,
        deduplicate_by_asset=deduplicate_by_asset,
        limit=limit,
        offset=offset,
    )
    return await _tracked(  # type: ignore[return-value]
        "list_hidden_gem_candidates",
        get_hidden_gem_service().list_candidates_envelope(
            user_id,
            params,
            evidence_writer=_evidence_writer(),
        ),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk detail lengkap kandidat Hidden Gem: breakdown skor komponen, "
        "bobot efektif, penalti, evidence per metrik, histori skor, dan outcome checkpoint."
    ),
    annotations=_LOCAL_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def get_hidden_gem_detail(
    candidate_id: Annotated[
        str,
        Field(
            description=(
                "Persisted candidate result ID (UUID) returned by list_hidden_gem_candidates."
            ),
            min_length=1,
            max_length=128,
        ),
    ],
) -> EvidenceEnvelope[HiddenGemDetailData]:
    """Read-only Hidden Gem candidate breakdown, evidence, and outcome checkpoint."""
    user_id = _require_scoped_mcp_user("get_hidden_gem_detail")
    params = _build_input(
        HiddenGemDetailInput,
        "get_hidden_gem_detail",
        candidate_id=candidate_id,
    )
    return await _tracked(  # type: ignore[return-value]
        "get_hidden_gem_detail",
        get_hidden_gem_service().get_candidate_detail_envelope(
            user_id,
            params,
            evidence_writer=_evidence_writer(),
        ),
    )


@mcp.tool(
    description=(
        "Pakai tool ini untuk melihat metrik kualitas outcome historis Hidden Gem "
        "(positive_7d_rate, avg_rel_btc_7d, mean_mae_30d) per versi skor, track, dan tier."
    ),
    annotations=_LOCAL_TOOL_ANNOTATIONS,
    structured_output=True,
)
async def get_hidden_gem_quality_stats(
    track: Annotated[
        DiscoveryTrackType | None,
        Field(description="Optional discovery track filter: 'EARLY' or 'CONFIRMED'."),
    ] = None,
    score_version: Annotated[
        str | None,
        Field(
            description=(
                "Optional scoring engine version filter. Stored versions look like "
                f"'{HIDDEN_GEM_SCORE_VERSION}'. A leading 'hg-' prefix is ignored."
            )
        ),
    ] = None,
) -> EvidenceEnvelope[HiddenGemQualityStatsData]:
    """Read-only aggregated forward outcome quality stats for the authenticated user."""
    user_id = _require_scoped_mcp_user("get_hidden_gem_quality_stats")
    params = _build_input(
        HiddenGemQualityStatsInput,
        "get_hidden_gem_quality_stats",
        track=track,
        score_version=score_version,
    )
    return await _tracked(  # type: ignore[return-value]
        "get_hidden_gem_quality_stats",
        get_hidden_gem_service().get_quality_stats_envelope(
            user_id,
            params,
            evidence_writer=_evidence_writer(),
        ),
    )


@mcp.resource("cointrac://market/overview", mime_type="application/json")
async def market_overview_resource() -> str:
    payload = await _tracked("get_market_overview", workflows.get_market_overview(deps=_deps))
    return json.dumps(payload)


@mcp.resource("cointrac://market/trending", mime_type="application/json")
async def market_trending_resource() -> str:
    params = ScanMoversInput(limit=10, max_24h_gain_pct=25, exclude_chase_profiles=True)
    payload = await _tracked("scan_market_movers", workflows.scan_market_movers(params, deps=_deps))
    return json.dumps(payload)


@mcp.resource("cointrac://market/sectors", mime_type="application/json")
async def market_sectors_resource() -> str:
    payload = await _tracked(
        "analyze_sector_rotation",
        workflows.analyze_sector_rotation(deps=_deps),
    )
    return json.dumps(payload)


@mcp.resource("cointrac://assets/{symbol}/profile", mime_type="application/json")
async def asset_profile_resource(symbol: str) -> str:
    params = AnalyzeAssetInput(symbol=symbol)
    payload = await _tracked("analyze_asset", workflows.analyze_asset(params, deps=_deps))
    return json.dumps(payload)


@mcp.resource("cointrac://evidence/{evidence_id}", mime_type="application/json")
async def evidence_resource(evidence_id: str) -> str:
    record = current_mcp_auth.get()
    started = time.perf_counter()
    status_code = 200
    if record is not None:
        retry_after = await check_mcp_tool_limit(record)
        if retry_after is not None:
            status_code = 429
            await _finish_request_log(
                RequestLog(
                    api_key_id=record.persisted_key_id,
                    user_id=record.user_id,
                    surface="mcp",
                    tool_name="resource:evidence",
                    status_code=status_code,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    cache_hit=False,
                    credit_cost=0,
                    evidence_id=evidence_id,
                )
            )
            return json.dumps(
                {
                    "evidence_id": evidence_id,
                    "status": "INSUFFICIENT_DATA",
                    "limitations": [
                        f"Rate limit exceeded. Retry after {retry_after} seconds.",
                    ],
                }
            )
    payload = await _read_evidence(evidence_id)
    if payload.get("status") == "INSUFFICIENT_DATA":
        status_code = 404
    await _finish_request_log(
        RequestLog(
            api_key_id=record.persisted_key_id if record is not None else None,
            user_id=record.user_id if record is not None else None,
            surface="mcp",
            tool_name="resource:evidence",
            status_code=status_code,
            latency_ms=int((time.perf_counter() - started) * 1000),
            cache_hit=False,
            credit_cost=0,
            evidence_id=evidence_id if status_code == 200 else None,
        )
    )
    return json.dumps(payload)


@mcp.resource("cointrac://hidden-gems/candidates/{candidate_id}", mime_type="application/json")
async def hidden_gem_candidate_resource(candidate_id: str) -> str:
    record = current_mcp_auth.get()
    user_id = record.user_id.strip() if record is not None and record.user_id else ""
    started = time.perf_counter()
    if record is not None:
        retry_after = await check_mcp_tool_limit(record)
        if retry_after is not None:
            await _finish_request_log(
                RequestLog(
                    api_key_id=record.persisted_key_id,
                    user_id=record.user_id,
                    surface="mcp",
                    tool_name="resource:hidden_gem_candidate",
                    status_code=429,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    cache_hit=False,
                    credit_cost=0,
                    evidence_id=None,
                )
            )
            return json.dumps(
                {
                    "candidate_id": candidate_id,
                    "status": "INSUFFICIENT_DATA",
                    "limitations": [f"Rate limit exceeded. Retry after {retry_after} seconds."],
                }
            )
    if not user_id:
        return json.dumps(
            {
                "candidate_id": candidate_id,
                "status": "INSUFFICIENT_DATA",
                "limitations": [
                    "Account-scoped authentication is required to read Hidden Gem candidates."
                ],
            }
        )
    try:
        params = HiddenGemDetailInput(candidate_id=candidate_id)
    except ValidationError:
        return json.dumps(
            {
                "candidate_id": candidate_id,
                "status": "INSUFFICIENT_DATA",
                "limitations": ["candidate_id must be a non-empty identifier."],
            }
        )
    envelope = await get_hidden_gem_service().get_candidate_detail_envelope(
        user_id,
        params,
        evidence_writer=_evidence_writer(),
    )
    payload = envelope.model_dump(mode="json")
    status_code = 200 if envelope.data.found else 404
    await _finish_request_log(
        RequestLog(
            api_key_id=record.persisted_key_id if record is not None else None,
            user_id=record.user_id if record is not None else None,
            surface="mcp",
            tool_name="resource:hidden_gem_candidate",
            status_code=status_code,
            latency_ms=int((time.perf_counter() - started) * 1000),
            cache_hit=True,
            credit_cost=0,
            evidence_id=envelope.evidence.evidence_id,
        )
    )
    return json.dumps(payload)


def _sanitize_prompt_ticker_list(raw: str, field_name: str, *, multiple: bool) -> str:
    import re

    cleaned_raw = raw.strip()
    if cleaned_raw.startswith("[") and cleaned_raw.endswith("]"):
        cleaned_raw = cleaned_raw[1:-1]

    ticker_re = re.compile(SYMBOL_PATH_PATTERN)
    parts = []
    for piece in cleaned_raw.split(","):
        part = piece.strip().strip("\"'").strip()
        if not part:
            continue
        if part.isascii():
            part = part.upper()
        parts.append(part)
    expected = "'BTC,ETH,SOL'" if multiple else "'BTC'"
    if not parts or (not multiple and len(parts) != 1):
        raise ValueError(
            f"Invalid prompt argument '{field_name}': expected comma-separated string "
            f"(e.g. {expected}; MCP prompt arguments are strings, not JSON arrays)."
        )
    if not all(ticker_re.fullmatch(part) for part in parts):
        raise ValueError(
            f"Invalid prompt argument '{field_name}': symbols must be 1-20 alphanumeric chars "
            f"in a comma-separated string (e.g. {expected})."
        )
    return ", ".join(parts)


@mcp.prompt(name="daily-market-briefing")
def daily_market_briefing() -> str:
    """Morning market briefing workflow."""
    return (
        "Workflow briefing pasar pagi: 1) get_capabilities. 2) get_market_overview. "
        "3) analyze_market_regime. 4) analyze_sector_rotation. "
        "Sebut setiap evidence_id. Jika sebuah tool berstatus fallback, tulis itu dan "
        "jangan mengisi angka yang hilang dengan 0. Do not give investment advice, "
        "recommendations, or price targets."
    )


@mcp.prompt(name="asset-due-diligence")
def asset_due_diligence(
    symbol: Annotated[
        str,
        Field(description="MCP string argument: single ticker symbol, e.g. 'BTC'."),
    ],
    peers: Annotated[
        str,
        Field(
            description=(
                "MCP string argument (NOT JSON array): "
                "comma-separated peer tickers, e.g. 'ETH,SOL'."
            )
        ),
    ],
) -> str:
    """Single-asset due diligence workflow."""
    clean_symbol = _sanitize_prompt_ticker_list(symbol, "symbol", multiple=False)
    clean_peers = _sanitize_prompt_ticker_list(peers, "peers", multiple=True)
    return (
        f"Workflow due diligence {clean_symbol}: 1) get_capabilities. "
        f"2) analyze_asset untuk {clean_symbol}. "
        f"3) compare_assets untuk {clean_symbol} dan {clean_peers}. "
        f"4) get_historical_performance untuk {clean_symbol}. "
        "Sebut evidence_id dan batasan data. Do not give investment advice, "
        "recommendations, or price targets."
    )


@mcp.prompt(name="market-risk-review")
def market_risk_review(
    symbols: Annotated[
        str,
        Field(
            description=(
                "MCP string argument (NOT JSON array): "
                "comma-separated ticker symbols, e.g. 'BTC,ETH,SOL'."
            )
        ),
    ],
) -> str:
    """Weekly sector rotation workflow. The prompt name stays stable for existing clients."""
    clean_symbols = _sanitize_prompt_ticker_list(symbols, "symbols", multiple=True)
    return (
        "Workflow rotasi sektor mingguan: 1) get_capabilities. 2) analyze_sector_rotation. "
        "3) scan_market_movers. 4) detect_market_anomalies. "
        f"Jika pengguna menyebut aset, tambahkan analyze_derivatives untuk {clean_symbols}. "
        "Sebut evidence_id. Do not give investment advice, recommendations, or price targets."
    )


async def _read_evidence(evidence_id: str) -> dict[str, object]:
    from app.api.deps import current_mcp_auth

    record = current_mcp_auth.get()
    owner = record.user_id if record is not None else None
    if not owner:
        return {
            "evidence_id": evidence_id,
            "status": "INSUFFICIENT_DATA",
            "limitations": [f"{evidence_id} was not found."],
        }
    try:
        from app.core.db import supabase_client

        response = await _query_evidence(supabase_client(), evidence_id, owner)
    except Exception:
        return {
            "evidence_id": evidence_id,
            "status": "INSUFFICIENT_DATA",
            "limitations": ["The evidence record is not available."],
        }
    if response is None:
        return {
            "evidence_id": evidence_id,
            "status": "INSUFFICIENT_DATA",
            "limitations": [f"{evidence_id} was not found."],
        }
    return response


async def _query_evidence(
    client: object,
    evidence_id: str,
    owner_id: str,
) -> dict[str, object] | None:
    if not owner_id:
        raise ValueError("evidence owner is required")
    import asyncio

    def read() -> dict[str, object] | None:
        table = client.table("evidence_records")  # type: ignore[attr-defined]
        response = (
            table.select("*")
            .eq("evidence_id", evidence_id)
            .eq("user_id", owner_id)
            .limit(1)
            .execute()
        )
        rows = response.data or []
        if not rows:
            return None
        row = dict(rows[0])
        row.pop("raw_excerpt", None)
        methodology = row.get("methodology")
        limitations = row.get("limitations")
        if (
            isinstance(methodology, dict) and methodology.get("actual_data_mode") == "UNAVAILABLE"
        ) or (
            row.get("credit_cost") == 0
            and isinstance(limitations, list)
            and "No CoinMarketCap payload was available." in limitations
        ):
            row["data_mode"] = "UNAVAILABLE"
        return {
            key: _jsonable(value)
            for key, value in row.items()
            if key not in {"api_key", "user_id", "api_key_id"}
        }

    return await asyncio.to_thread(read)


def _jsonable(value: object) -> object:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "isoformat") and callable(value.isoformat):
        return value.isoformat()
    return str(value)
