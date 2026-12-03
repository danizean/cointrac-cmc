import asyncio
import hashlib
import hmac
import inspect
import math
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import pandas as pd

from app.adapters.cache import freshness_for_age
from app.adapters.cmc_client import (
    BASIC_AND_STARTUP_ENDPOINTS,
    BASIC_PLAN_RESTRICTED_ENDPOINTS,
    CMCClient,
    CMCEndpointUnavailableError,
    FetchMeta,
)
from app.adapters.normalizer import (
    DEFAULT_MAX_COMPARABILITY_SKEW_SECONDS,
    DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES,
    DEFAULT_MAX_INDEX_BASIS_ABS,
    DEFAULT_MAX_PRICE_DEVIATION_PCT,
    DEFAULT_MIN_COMPARABILITY_GROUP_SIZE,
    SymbolResolution,
    _parse_time,
    as_float,
    choose_ids,
    fear_greed,
    fear_greed_historical_trends,
    global_historical_trends,
    global_quote,
    keyed_assets,
    listing_rows,
    map_rows,
    ohlcv_points,
    parse_derivatives_exchanges,
    parse_derivatives_pairs,
    parse_market_wide_liquidations,
    parse_rwa_universe,
    performance_rows,
    quote_of,
    tag_labels,
)
from app.core.config import get_settings
from app.quant.anomalies import (
    ANOMALY_METHODOLOGY_VERSION,
    DEFAULT_OPPOSITE_DIVERGENCE_THRESHOLD_PCT,
    DEFAULT_SAME_DIRECTION_TAIL_THRESHOLD_PCT,
    MIN_ANOMALY_SAMPLE,
    classify_btc_divergence,
    classify_volume_anomaly_direction,
    log_volume_to_mcap,
    modified_zscores,
    standard_zscores,
)
from app.quant.dex_profile import (
    KLINE_CANDLES,
    PLATFORM_LIST,
    POOLS,
    SECURITY,
    DexContract,
    bind_platforms,
    canonical_dex_contract,
    contracts_from_info,
    info_native_platform_address,
    is_native_placeholder_contract,
    parse_security,
    parse_top_pool,
    platform_index,
    security_block_reason,
    select_primary_dex_contract,
)
from app.quant.dex_profile import (
    _number as _dex_number,
)
from app.quant.metrics import (
    METRICS_METHODOLOGY_VERSION,
    MIN_OBSERVATIONS,
    MOMENTUM_FORMULA_SPEC,
    MOMENTUM_WEIGHTS,
    annualized_volatility,
    beta,
    circulating_supply_pct,
    circulating_vs_total_supply_pct,
    compound_daily_rate_spread_7d_vs_30d,
    daily_rate_spread_7d_vs_30d,
    evaluate_momentum_with_coverage,
    fdv_to_mcap_ratio,
    geometric_relative_strength,
    log_returns,
    maximum_drawdown,
    pearson_correlation,
    relative_strength,
    simple_returns,
    utc_daily_close,
    volume_to_mcap,
)
from app.quant.regime import (
    DEFAULT_MAX_HISTORICAL_SKEW_HOURS,
    REGIME_RULES_VERSION,
    REGIME_THRESHOLDS,
    classify_regime,
)
from app.quant.screening import (
    DEFAULT_MIN_TRUSTED_VOL_TO_MCAP,
    DEFAULT_MIN_TRUSTED_VOLUME_24H_USD,
    EXTENDED_7D_PCT,
    EXTENDED_30D_PCT,
    MOMENTUM_METHODOLOGY_VERSION,
    UNIVERSE_POLICY_VERSION,
    UniverseAsset,
    classify_asset_universe,
    classify_stablecoin,
    screen_movers,
)
from app.quant.sectors import (
    CAP_WEIGHT_OUTLIER_RULES,
    MAX_BENCHMARK_TIMESTAMP_SKEW_SECONDS,
    MIN_SECTOR_CONSTITUENTS,
    SECTOR_SIGNAL_RULES,
    Constituent,
    aggregate_sector,
    classify_rotation_signal,
    excess_return,
    market_median_benchmark,
    rotation_decision_rule,
    timestamps_aligned,
)
from app.schemas.envelope import (
    AgentAction,
    DataMode,
    EvidenceEnvelope,
    EvidenceMeta,
    EvidenceStatus,
    FieldAvailability,
    FieldProvenance,
    Freshness,
    MethodologyMeta,
)
from app.schemas.tools import (
    AirdropSignal,
    AnalyzeAssetData,
    AnalyzeAssetInput,
    AnalyzeMomentumData,
    AnalyzeMomentumInput,
    AnomalyHit,
    AssetComparison,
    BtcDivergence,
    CapabilitiesData,
    CompareAssetsData,
    CompareAssetsInput,
    DerivativePairObservation,
    DerivativesAnalysisData,
    DerivativesAnalysisInput,
    DerivativesVenuesContext,
    DerivativeVenueBrief,
    DetectAnomaliesData,
    DetectAnomaliesInput,
    DexContractData,
    DexPoolData,
    DexProfileData,
    DexSecurityData,
    HistoricalPerformanceData,
    HistoricalPerformanceInput,
    HolderTrendData,
    MarketOverviewData,
    MarketQualityClass,
    MarketRegimeData,
    MarketWideLiquidationsContext,
    MomentumRow,
    MoverRow,
    PricePerformance,
    QuoteBrief,
    RwaAssetBrief,
    RwaUniverseContext,
    ScanMoversData,
    ScanMoversInput,
    SectorRotationData,
    SectorRotationInput,
    SectorSnapshot,
    ToolAvailability,
)
from app.services.daily_closes import (
    DAILY_CLOSE_SOURCE,
    MIN_WAREHOUSE_DAYS,
    OHLCV_DAILY_CLOSE_SOURCE,
    DailyCloseRow,
    DailyCloseStore,
    SupabaseDailyCloseStore,
    retain_ohlcv_daily_closes,
)
from app.services.evidence import (
    CallRecord,
    EvidenceDraft,
    EvidenceWriter,
    SupabaseEvidenceWriter,
    dedupe_limitations,
    new_evidence_id,
    raw_excerpt,
    summarize_calls,
)

GLOBAL = "/v1/global-metrics/quotes/latest"
GLOBAL_HISTORICAL = "/v1/global-metrics/quotes/historical"
FEAR = "/v3/fear-and-greed/latest"
FEAR_HISTORICAL = "/v3/fear-and-greed/historical"
HISTORICAL_TREND_TTL_SECONDS = 86400  # 24h cache per CMC credit budget; >6h skew triggers warning


def _historical_context_window() -> str:
    """Observation-window text generated from the same constants the runtime uses."""
    ttl_hours = HISTORICAL_TREND_TTL_SECONDS / 3600
    return (
        "latest; 7d-30d daily historical context "
        f"({ttl_hours:.0f}h TTL cached; skew above "
        f"{DEFAULT_MAX_HISTORICAL_SKEW_HOURS:.0f}h marks that history stale "
        "and not comparable with live 24h quotes)"
    )


LISTINGS = "/v3/cryptocurrency/listings/latest"
TRENDING_LATEST = "/v1/cryptocurrency/trending/latest"
TRENDING_GAINERS = "/v1/cryptocurrency/trending/gainers-losers"
TRENDING_VISITED = "/v1/cryptocurrency/trending/most-visited"
LISTINGS_NEW = "/v1/cryptocurrency/listings/new"
AIRDROPS = "/v1/cryptocurrency/airdrops"
HOLDERS_TREND = "/v1/dex/holders/trend/list"
_STARTUP_LISTS = (TRENDING_LATEST, TRENDING_GAINERS, TRENDING_VISITED, LISTINGS_NEW)
_ATTENTION_LIMIT = 50
QUOTES = "/v3/cryptocurrency/quotes/latest"
INFO = "/v2/cryptocurrency/info"
OHLCV = "/v5/cryptocurrency/ohlcv/historical"
PERFORMANCE = "/v2/cryptocurrency/price-performance-stats/latest"
USD_CONVERT_ID = "2781"
MAP = "/v1/cryptocurrency/map"
CATEGORIES = "/v1/cryptocurrency/categories"
CATEGORY = "/v1/cryptocurrency/category"
DERIVATIVES = "/v5/cryptocurrency/derivatives/market-pairs/list/latest"
LIQUIDATIONS = "/v5/derivatives/liquidations/quotes/latest"
DERIVATIVES_EXCHANGES = "/v5/exchange/derivatives/list"
RWA_MAP = "/v5/real-world-assets/map"
RWA_ASSETS_LIST = "/v5/real-world-assets/assets/list"
OUTLIER_Z = 3.0
OUTLIER_MODIFIED_Z = 3.5
SHARED_LISTINGS_LIMIT = 200
DERIVATIVES_PAIR_LIMIT = 25
BYOK_CAPABILITY_TTL_SECONDS = 900.0
CapabilityState = Literal["ALLOWED", "DENIED", "UNKNOWN"]


@dataclass(frozen=True)
class SectorDef:
    slug: str
    display_name: str
    category_id: str | None
    fallback_tags: tuple[str, ...]


DEFAULT_SECTORS = (
    SectorDef("defi", "DeFi", None, ("defi", "decentralized-finance")),
    SectorDef("ai-big-data", "AI & Big Data", None, ("ai-big-data", "artificial-intelligence")),
    SectorDef("layer-1", "Layer 1", None, ("layer-1",)),
    SectorDef("layer-2", "Layer 2", None, ("layer-2", "scaling")),
    SectorDef("gaming", "Gaming", None, ("gaming", "gamefi")),
    SectorDef("rwa", "Real World Assets", None, ("real-world-assets", "tokenized-assets")),
    SectorDef("memes", "Memes", None, ("memes", "meme")),
)


class AssetBook:
    async def resolve(self, symbols: list[str]) -> SymbolResolution:
        from app.adapters.normalizer import resolve_symbols_to_ids

        try:
            return await resolve_symbols_to_ids(symbols)
        except RuntimeError:
            return SymbolResolution({}, ["market_assets is not configured"])


_CANONICAL_CATEGORY_NAMES: dict[str, tuple[str, ...]] = {
    "defi": ("defi", "decentralized finance"),
    "ai-big-data": ("ai & big data", "ai and big data"),
    "layer-1": ("layer 1", "layer-1"),
    "layer-2": ("layer 2", "layer-2"),
    "gaming": ("gaming",),
    "rwa": ("real world assets", "real-world assets"),
    "memes": ("memes", "memecoins"),
}


def match_cmc_categories(
    sectors: list[SectorDef],
    categories_payload: dict[str, object] | None,
) -> list[SectorDef]:
    """Attach canonical CMC category IDs by exact normalized name when missing."""
    if not isinstance(categories_payload, dict):
        return sectors
    rows = categories_payload.get("data")
    if not isinstance(rows, list):
        return sectors
    by_name: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        cat_id = row.get("id")
        name = row.get("name")
        if isinstance(cat_id, str) and cat_id.strip() and isinstance(name, str) and name.strip():
            by_name[name.strip().lower()] = cat_id.strip()
    if not by_name:
        return sectors
    enriched: list[SectorDef] = []
    for sector in sectors:
        if sector.category_id is not None:
            enriched.append(sector)
            continue
        candidates = _CANONICAL_CATEGORY_NAMES.get(sector.slug, (sector.display_name.lower(),))
        matched_id = next((by_name[name] for name in candidates if name in by_name), None)
        enriched.append(
            SectorDef(sector.slug, sector.display_name, matched_id, sector.fallback_tags)
        )
    return enriched


class SectorBook:
    def __init__(
        self,
        *,
        client: object | None = None,
        use_db: bool = False,
        enrich_from_snapshots: bool = False,
    ) -> None:
        self._client = client
        self._use_db = use_db or client is not None
        self._enrich_from_snapshots = enrich_from_snapshots

    async def load(self) -> list[SectorDef]:
        if not self._use_db:
            return list(DEFAULT_SECTORS)
        try:
            db = self._client
            if db is None:
                from app.core.db import supabase_client

                db = supabase_client()

            def read() -> tuple[list[dict[str, object]], dict[str, object] | None]:
                table = db.table("sector_mappings")  # type: ignore[attr-defined]
                response = table.select(
                    "sector_slug,display_name,cmc_category_id,fallback_tags"
                ).execute()
                mapping_rows = [row for row in (response.data or []) if isinstance(row, dict)]
                cat_payload: dict[str, object] | None = None
                if self._enrich_from_snapshots:
                    snap_resp = (
                        db.table("cmc_snapshots")  # type: ignore[attr-defined]
                        .select("payload")
                        .eq("endpoint", CATEGORIES)
                        .order("retrieved_at", desc=True)
                        .limit(1)
                        .execute()
                    )
                    snaps = snap_resp.data or []
                    if snaps and isinstance(snaps[0], dict):
                        raw = snaps[0].get("payload")
                        if isinstance(raw, dict):
                            cat_payload = raw
                return mapping_rows, cat_payload

            rows, cat_payload = await asyncio.to_thread(read)
        except Exception:
            return list(DEFAULT_SECTORS)

        default_order = {item.slug: idx for idx, item in enumerate(DEFAULT_SECTORS)}
        loaded: list[SectorDef] = []
        for row in rows:
            slug = str(row.get("sector_slug") or "").strip().lower()
            if slug not in default_order:
                continue
            display_name = str(row.get("display_name") or slug).strip()
            raw_cat = row.get("cmc_category_id")
            category_id = (
                str(raw_cat).strip() if isinstance(raw_cat, str) and raw_cat.strip() else None
            )
            raw_tags = row.get("fallback_tags")
            tags = (
                tuple(str(tag).strip().lower() for tag in raw_tags if str(tag).strip())
                if isinstance(raw_tags, list)
                else ()
            )
            if not tags:
                tags = next((d.fallback_tags for d in DEFAULT_SECTORS if d.slug == slug), ())
            loaded.append(SectorDef(slug, display_name, category_id, tags))
        if not loaded:
            loaded = list(DEFAULT_SECTORS)
        else:
            loaded.sort(key=lambda item: default_order.get(item.slug, 999))
        return match_cmc_categories(loaded, cat_payload)


class CapabilityMap:
    def __init__(self, *, byok_ttl_seconds: float = BYOK_CAPABILITY_TTL_SECONDS) -> None:
        self._salt = secrets.token_bytes(32)
        self._byok_ttl = byok_ttl_seconds
        self._byok_states: dict[str, dict[str, tuple[float, CapabilityState]]] = {}

    def _ensure_state(self) -> None:
        if not hasattr(self, "_salt"):
            self._salt = secrets.token_bytes(32)
        if not hasattr(self, "_byok_ttl"):
            self._byok_ttl = BYOK_CAPABILITY_TTL_SECONDS
        if not hasattr(self, "_byok_states"):
            self._byok_states: dict[str, dict[str, tuple[float, CapabilityState]]] = {}

    def _fingerprint(self, credential: str) -> str:
        self._ensure_state()
        return hmac.new(
            self._salt,
            credential.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:24]

    def _prune_byok(self, now: float) -> None:
        self._ensure_state()
        if len(self._byok_states) <= 256:
            return
        stale_fps = []
        for fp, entries in self._byok_states.items():
            expired = [ep for ep, (exp, _) in entries.items() if exp <= now]
            for ep in expired:
                entries.pop(ep, None)
            if not entries:
                stale_fps.append(fp)
        for fp in stale_fps:
            self._byok_states.pop(fp, None)

    def state(self, endpoint: str, credential: str | None = None) -> CapabilityState:
        self._ensure_state()
        if credential is not None:
            now = time.monotonic()
            fp = self._fingerprint(credential)
            entries = self._byok_states.get(fp)
            if not entries:
                return "UNKNOWN"
            cached = entries.get(endpoint)
            if cached is None or cached[0] <= now:
                if cached is not None:
                    entries.pop(endpoint, None)
                return "UNKNOWN"
            return cached[1]
        return "ALLOWED" if self._server_allows(endpoint) else "DENIED"

    def record_outcome(
        self,
        endpoint: str,
        *,
        allowed: bool,
        credential: str | None = None,
    ) -> None:
        if credential is None:
            return
        self._ensure_state()
        now = time.monotonic()
        self._prune_byok(now)
        fp = self._fingerprint(credential)
        entries = self._byok_states.setdefault(fp, {})
        entries[endpoint] = (now + self._byok_ttl, "ALLOWED" if allowed else "DENIED")

    def allows(self, endpoint: str, credential: str | None = None) -> bool:
        if credential is not None:
            # Per-key state: DENIED blocks repeat calls for this key; UNKNOWN allows 1 probe.
            return self.state(endpoint, credential) != "DENIED"
        return self._server_allows(endpoint)

    def _matrix_entry(self, endpoint: str) -> tuple[str | None, dict[str, object] | None]:
        from app.core.config import get_settings

        path = get_settings().capability_matrix_path
        if not path.is_file():
            return None, None
        import json

        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None, None
        generated = payload.get("generated_at_utc")
        generated_str = str(generated) if isinstance(generated, str) and generated else None
        results = payload.get("results")
        if not isinstance(results, list):
            return generated_str, None
        for row in results:
            if isinstance(row, dict) and row.get("endpoint") == endpoint:
                return generated_str, row
        return generated_str, None

    def _startup_plan_open(self) -> bool:
        from app.core.config import get_settings
        from app.services.tier_detection import get_tier_detector

        return (
            get_tier_detector().effective_profile() == "startup"
            and not get_settings().force_simulate_basic_tier
        )

    def _server_allows(self, endpoint: str) -> bool:
        if endpoint in BASIC_AND_STARTUP_ENDPOINTS:
            return True
        startup_open = self._startup_plan_open()
        if endpoint in BASIC_PLAN_RESTRICTED_ENDPOINTS and not startup_open:
            return False
        _, row = self._matrix_entry(endpoint)
        if row is None:
            return True
        restricted = row.get("status") in {"TIER_RESTRICTED", "NOT_FOUND"}
        if restricted and startup_open and endpoint in BASIC_PLAN_RESTRICTED_ENDPOINTS:
            return True
        return not restricted

    def block_reason(self, endpoint: str, credential: str | None = None) -> str:
        if credential is not None:
            return (
                f"{endpoint} is unavailable without a live request: previously denied "
                "(HTTP 403 / CMC 1006) for this API key."
            )
        if endpoint in BASIC_PLAN_RESTRICTED_ENDPOINTS and not self._startup_plan_open():
            return (
                f"{endpoint} is unavailable without a live request: restricted on the "
                "Basic CoinMarketCap plan (Startup plan or caller BYOK required)."
            )
        generated, row = self._matrix_entry(endpoint)
        if row is not None:
            status = row.get("status") or "TIER_RESTRICTED"
            http_status = row.get("http_status")
            cmc_code = row.get("cmc_error_code")
            details = []
            if http_status is not None:
                details.append(f"HTTP {http_status}")
            if cmc_code is not None:
                details.append(f"CMC {cmc_code}")
            code_part = f" ({', '.join(details)})" if details else ""
            probe_part = f" in capability matrix probe {generated}" if generated else ""
            return (
                f"{endpoint} is unavailable without a live request: "
                f"marked {status}{code_part}{probe_part}."
            )
        return f"{endpoint} is unavailable without a live request: blocked by capability metadata."


def _capability_allows(deps: "ServiceDeps", endpoint: str, credential: str | None) -> bool:
    method = deps.capabilities.allows
    params = inspect.signature(method).parameters
    if len(params) >= 2:
        return method(endpoint, credential)
    return method(endpoint)


def _capability_block_reason(deps: "ServiceDeps", endpoint: str, credential: str | None) -> str:
    method = getattr(deps.capabilities, "block_reason", None)
    if callable(method):
        return str(method(endpoint, credential))
    return f"{endpoint} is unavailable without a live request: blocked by capability metadata."


@dataclass
class ServiceDeps:
    gateway: object
    evidence: EvidenceWriter
    assets: AssetBook
    sectors: SectorBook
    capabilities: CapabilityMap
    now: Callable[[], datetime]
    daily_closes: DailyCloseStore | None = None

    @classmethod
    def create(cls) -> "ServiceDeps":
        return cls(
            gateway=CMCClient(),
            evidence=SupabaseEvidenceWriter(),
            assets=AssetBook(),
            sectors=SectorBook(use_db=True, enrich_from_snapshots=True),
            capabilities=CapabilityMap(),
            now=lambda: datetime.now(UTC),
            daily_closes=SupabaseDailyCloseStore(),
        )


_installed: ServiceDeps | None = None
_default_deps: ServiceDeps | None = None


def install_deps(deps: ServiceDeps | None) -> None:
    global _installed
    _installed = deps


def set_default_deps(deps: ServiceDeps | None) -> None:
    global _default_deps
    _default_deps = deps


def _bound(deps: ServiceDeps | None) -> ServiceDeps:
    global _default_deps
    if deps is not None:
        return deps
    if _installed is not None:
        return _installed
    if _default_deps is None:
        _default_deps = ServiceDeps.create()
    return _default_deps


class Collector:
    def __init__(
        self,
        gateway: object,
        override: str | None,
        capabilities: CapabilityMap | None = None,
    ) -> None:
        self.gateway = gateway
        self.override = override
        self.capabilities = capabilities
        self.records: list[CallRecord] = []

    async def get(self, endpoint: str, params: dict[str, object]) -> dict[str, object] | None:
        payload, _ = await self.get_with_record(endpoint, params)
        return payload

    async def get_with_record(
        self,
        endpoint: str,
        params: dict[str, object],
    ) -> tuple[dict[str, object] | None, CallRecord]:
        try:
            payload, meta = await self.gateway.fetch(  # type: ignore[attr-defined]
                endpoint,
                params,
                None,
                self.override,
            )
        except CMCEndpointUnavailableError as exc:
            # Only true plan/endpoint access denial (403/1006) caches DENIED capability.
            # Auth failures (401), rate limits (429), and transient 5xx/network errors
            # must NEVER pollute per-key capability state.
            if (
                exc.category == "tier_restricted"
                and self.override is not None
                and self.capabilities is not None
            ):
                recorder = getattr(self.capabilities, "record_outcome", None)
                if callable(recorder):
                    recorder(endpoint, allowed=False, credential=self.override)
            record = CallRecord(endpoint, error=str(exc), error_category=exc.category)
            self.records.append(record)
            return None, record
        if not isinstance(payload, dict) or not isinstance(meta, FetchMeta):
            message = f"{endpoint} returned an unexpected payload"
            record = CallRecord(endpoint, error=message)
            self.records.append(record)
            return None, record
        if self.override is not None and self.capabilities is not None:
            recorder = getattr(self.capabilities, "record_outcome", None)
            if callable(recorder):
                recorder(endpoint, allowed=True, credential=self.override)
        record = CallRecord(endpoint, payload, meta)
        self.records.append(record)
        return payload, record

    async def get_optional(
        self,
        endpoint: str,
        params: dict[str, object],
        *,
        ttl_seconds: int | None = None,
        context_label: str = "optional context",
    ) -> tuple[dict[str, object] | None, str | None]:
        """Fetch optional enrichment endpoint without failing primary workflow status."""
        handlers = getattr(self.gateway, "handlers", None)
        if isinstance(handlers, dict) and endpoint not in handlers:
            return None, f"{endpoint} {context_label} was unavailable; optional fields left null."
        try:
            payload, meta = await self.gateway.fetch(  # type: ignore[attr-defined]
                endpoint,
                params,
                ttl_seconds,
                self.override,
            )
        except KeyError:
            if isinstance(self.gateway, CMCClient):
                raise
            return None, f"{endpoint} {context_label} was unavailable; optional fields left null."
        except CMCEndpointUnavailableError as exc:
            if (
                exc.category == "tier_restricted"
                and self.override is not None
                and self.capabilities is not None
            ):
                recorder = getattr(self.capabilities, "record_outcome", None)
                if callable(recorder):
                    recorder(endpoint, allowed=False, credential=self.override)
            if exc.category != "tier_restricted" and not (
                exc.http_status is None and exc.reason == "plan"
            ):
                self.records.append(
                    CallRecord(
                        endpoint,
                        error=f"{endpoint}: {exc.reason}",
                        error_category=exc.category,
                        network_dispatched=True,
                    )
                )
            return None, (
                f"{endpoint} {context_label} unavailable ({exc.reason}); optional fields left null."
            )
        if not isinstance(payload, dict) or not isinstance(meta, FetchMeta):
            return None, f"{endpoint} returned an unexpected {context_label} payload."
        if self.override is not None and self.capabilities is not None:
            recorder = getattr(self.capabilities, "record_outcome", None)
            if callable(recorder):
                recorder(endpoint, allowed=True, credential=self.override)
        self.records.append(CallRecord(endpoint, payload, meta))
        return payload, None


async def _fetch_historical_context(
    collector: Collector,
    bound: ServiceDeps,
    quote_currency: str,
) -> tuple[dict[str, float | None], dict[str, float | None], list[str]]:
    """Fetch 24h-cached 7d-30d macro & sentiment context via the existing CMCClient."""
    notes: list[str] = []

    async def _get_global_hist() -> dict[str, object] | None:
        if not _capability_allows(bound, GLOBAL_HISTORICAL, collector.override):
            notes.append(
                f"{GLOBAL_HISTORICAL} is outside the current CoinMarketCap plan; "
                "7d/30d market cap and BTC dominance trends left null."
            )
            return None
        payload, err = await collector.get_optional(
            GLOBAL_HISTORICAL,
            {"count": 30, "interval": "daily", "convert": quote_currency},
            ttl_seconds=HISTORICAL_TREND_TTL_SECONDS,
            context_label="historical trend context",
        )
        if err:
            notes.append(err)
        return payload

    async def _get_fear_hist() -> dict[str, object] | None:
        if not _capability_allows(bound, FEAR_HISTORICAL, collector.override):
            notes.append(
                f"{FEAR_HISTORICAL} is outside the current CoinMarketCap plan; "
                "7d/30d Fear & Greed trends left null."
            )
            return None
        payload, err = await collector.get_optional(
            FEAR_HISTORICAL,
            {"limit": 30},
            ttl_seconds=HISTORICAL_TREND_TTL_SECONDS,
            context_label="historical trend context",
        )
        if err:
            notes.append(err)
        return payload

    global_hist_payload, fear_hist_payload = await asyncio.gather(
        _get_global_hist(),
        _get_fear_hist(),
    )
    global_trends = global_historical_trends(global_hist_payload or {}, quote_currency)
    fear_trends = fear_greed_historical_trends(fear_hist_payload or {})
    if global_hist_payload is not None and all(v is None for v in global_trends.values()):
        notes.append(
            f"{GLOBAL_HISTORICAL} returned insufficient daily observations for 7d/30d trends."
        )
    if fear_hist_payload is not None and all(v is None for v in fear_trends.values()):
        notes.append(
            f"{FEAR_HISTORICAL} returned insufficient daily observations for 7d/30d trends."
        )
    return global_trends, fear_trends, notes


async def _listings_universe(
    collector: Collector,
    quote_currency: str,
    limit: int,
    *,
    page: bool = False,
) -> list[dict[str, object]]:
    """Fetch listings. Deep Scan pages by 200 rows up to the requested limit."""
    if not page or limit <= SHARED_LISTINGS_LIMIT:
        fetch_limit = SHARED_LISTINGS_LIMIT if limit <= SHARED_LISTINGS_LIMIT else limit
        payload = await collector.get(
            LISTINGS,
            {"start": 1, "limit": fetch_limit, "convert": quote_currency},
        )
        return listing_rows(payload or {})[:limit]
    rows: list[dict[str, object]] = []
    start = 1
    while len(rows) < limit:
        page_limit = min(SHARED_LISTINGS_LIMIT, limit - len(rows))
        payload = await collector.get(
            LISTINGS,
            {"start": start, "limit": page_limit, "convert": quote_currency},
        )
        batch = listing_rows(payload or {})
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < page_limit:
            break
        start += page_limit
    return rows[:limit]


async def _deep_scan_limit(
    requested: bool,
    universe_size: int,
    override_cmc_key: str | None,
    notes: list[str],
) -> tuple[int, bool]:
    if not requested:
        return universe_size, False
    if override_cmc_key:
        notes.append(
            "Deep Scan was requested and downgraded because a caller-supplied key "
            "does not use the server quota."
        )
        return universe_size, False
    from app.services.budget import get_budget_controller
    from app.services.tier_detection import get_tier_detector

    snap = await get_budget_controller().snapshot()
    if get_tier_detector().startup_features_open(
        state=snap.state,
        warning_level=snap.warning_level,
        ledger_status=snap.ledger_status,
    ):
        notes.append(
            "Deep Scan paged listings up to 1000 because the effective profile is startup "
            "and the budget state is NORMAL."
        )
        return 1000, True
    notes.append(
        "Deep Scan was requested and downgraded to the normal universe. "
        f"Effective profile is {get_tier_detector().effective_profile()} "
        f"and budget state is {snap.state}."
    )
    return universe_size, False


def _historical_skew_hours(
    collector: Collector,
    *,
    live_endpoint: str,
) -> float | None:
    live_ts = _latest_source_timestamp(collector, live_endpoint)
    if live_ts is None:
        live_ts = _latest_source_timestamp(collector, LISTINGS)
    hist_timestamps = [
        ts
        for ep in (GLOBAL_HISTORICAL, FEAR_HISTORICAL)
        if (ts := _latest_source_timestamp(collector, ep)) is not None
    ]
    if live_ts is None or not hist_timestamps:
        return None
    oldest_hist = min(hist_timestamps)
    skew = abs((live_ts - oldest_hist).total_seconds()) / 3600.0
    return round(skew, 2)


async def get_market_overview(
    quote_currency: str = "USD",
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[MarketOverviewData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    global_payload, fear_payload, rows, hist_context = await asyncio.gather(
        collector.get(GLOBAL, {"convert": quote_currency}),
        collector.get(FEAR, {}),
        _listings_universe(collector, quote_currency, 50),
        _fetch_historical_context(collector, bound, quote_currency),
    )
    global_trends, fear_trends, trend_notes = hist_context
    metrics = global_quote(global_payload or {}, quote_currency)
    fg_value, fg_label = fear_greed(fear_payload or {})
    briefs = [_brief(row, quote_currency) for row in rows]
    directional_briefs: list[QuoteBrief] = []
    overview_excluded_stables = 0
    for raw_row, brief in zip(rows, briefs, strict=True):
        if classify_stablecoin(_raw_tags(raw_row)) == "verified_stablecoin":
            overview_excluded_stables += 1
            continue
        if brief.percent_change_24h is not None:
            directional_briefs.append(brief)
    overview_notes: list[str] = list(trend_notes)
    if overview_excluded_stables > 0:
        overview_notes.append(
            f"{overview_excluded_stables} verified stablecoin(s) excluded from directional "
            "top_gainers/top_losers rankings while preserved in aggregate market overview metrics."
        )
    positive_briefs = [
        row for row in directional_briefs if (row.percent_change_24h or 0.0) > 0.0
    ]
    negative_briefs = [
        row for row in directional_briefs if (row.percent_change_24h or 0.0) < 0.0
    ]
    if not negative_briefs:
        overview_notes.append(
            "No non-stablecoin assets in the top 50 posted negative 24h returns; "
            "top_losers is empty rather than including positive performers."
        )
    elif len(negative_briefs) < 5:
        overview_notes.append(
            f"Only {len(negative_briefs)} non-stablecoin asset(s) in the top 50 posted "
            "negative 24h returns; top_losers excludes positive performers."
        )
    total_mcap = _non_negative(
        metrics.get("total_market_cap"), overview_notes, "total_market_cap"
    )
    total_vol = _non_negative(metrics.get("total_volume_24h"), overview_notes, "total_volume_24h")
    btc_dom = _bounded_pct(metrics.get("btc_dominance"), overview_notes, "btc_dominance")
    eth_dom = _bounded_pct(metrics.get("eth_dominance"), overview_notes, "eth_dominance")
    fg_bounded = _bounded_pct(fg_value, overview_notes, "fear_greed_value")
    top50_breadth = _bounded_pct(
        _breadth([row.percent_change_24h for row in briefs]),
        overview_notes,
        "top50_breadth_positive_pct",
    )
    skew_hours = _historical_skew_hours(collector, live_endpoint=GLOBAL)
    data = MarketOverviewData(
        quote_currency=quote_currency,
        total_market_cap=total_mcap,
        total_volume_24h=total_vol,
        total_market_cap_change_24h_pct=metrics.get("total_market_cap_change_24h_pct"),
        btc_dominance=btc_dom,
        eth_dominance=eth_dom,
        btc_dominance_change_24h=metrics.get("btc_dominance_change_24h"),
        btc_dominance_change_24h_pp=metrics.get("btc_dominance_change_24h"),
        btc_dominance_change_7d_pp=global_trends.get("btc_dominance_change_7d"),
        btc_dominance_change_30d_pp=global_trends.get("btc_dominance_change_30d"),
        fear_greed_value=fg_bounded,
        fear_greed_classification=fg_label if fg_bounded is not None else None,
        top50_breadth_positive_pct=top50_breadth,
        total_market_cap_change_7d_pct=global_trends.get("total_market_cap_change_7d_pct"),
        total_market_cap_change_30d_pct=global_trends.get("total_market_cap_change_30d_pct"),
        btc_dominance_change_7d=global_trends.get("btc_dominance_change_7d"),
        btc_dominance_change_30d=global_trends.get("btc_dominance_change_30d"),
        fear_greed_avg_7d=fear_trends.get("fear_greed_avg_7d"),
        fear_greed_avg_30d=fear_trends.get("fear_greed_avg_30d"),
        fear_greed_change_7d=fear_trends.get("fear_greed_change_7d"),
        fear_greed_change_30d=fear_trends.get("fear_greed_change_30d"),
        historical_context_skew_hours=skew_hours,
        btc=_find(briefs, "BTC"),
        eth=_find(briefs, "ETH"),
        sol=_find(briefs, "SOL"),
        top_gainers=sorted(
            positive_briefs, key=lambda row: row.percent_change_24h or 0.0, reverse=True
        )[:5],
        top_losers=sorted(negative_briefs, key=lambda row: row.percent_change_24h or 0.0)[:5],
    )
    hist_skewed = (
        skew_hours is not None and skew_hours > DEFAULT_MAX_HISTORICAL_SKEW_HOURS
    )
    overview_warnings: list[str] = []
    if hist_skewed and skew_hours is not None:
        overview_warnings.append(
            f"HISTORICAL_MACRO_CACHE_SKEW: 7d/30d historical context lags live quotes by "
            f"{skew_hours:.1f}h (>{DEFAULT_MAX_HISTORICAL_SKEW_HOURS:.1f}h)."
        )
        overview_notes.append(
            f"7d/30d historical context lags live quotes by {skew_hours:.1f}h; "
            "those series are not comparable with live 24h quotes. "
            f"Historical TTL is {HISTORICAL_TREND_TTL_SECONDS}s "
            f"({HISTORICAL_TREND_TTL_SECONDS / 3600:.0f}h) for credit budget, "
            f"while the skew SLA is {DEFAULT_MAX_HISTORICAL_SKEW_HOURS:.0f}h."
        )
    hist_prov = _endpoint_provenance(
        collector,
        GLOBAL_HISTORICAL,
        available=data.total_market_cap_change_7d_pct is not None,
        unavailable_availability="UNAVAILABLE_TIER",
        reason_code="CMC_HISTORICAL_GLOBAL_UNAVAILABLE",
    )
    if hist_skewed:
        hist_prov = hist_prov.model_copy(
            update={
                "freshness": Freshness.STALE,
                "reason_code": "HISTORICAL_MACRO_CACHE_SKEW",
            }
        )
    field_prov = {
        "macro_global": _endpoint_provenance(
            collector, GLOBAL, available=total_mcap is not None
        ),
        "fear_and_greed": _endpoint_provenance(
            collector, FEAR, available=fg_bounded is not None
        ),
        "top50_breadth": _endpoint_provenance(
            collector, LISTINGS, available=top50_breadth is not None
        ),
        "historical_trends_7d_30d": hist_prov,
    }
    return await _envelope(
        "get_market_overview",
        _status(collector, data.total_market_cap is not None),
        f"Market overview in {quote_currency}.",
        data,
        ["total_market_cap", "fear_greed", "top50_breadth", "historical_trends_7d_30d"],
        _historical_context_window(),
        [],
        collector,
        bound,
        overview_notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "quote_currency": quote_currency,
            "breadth_sample_size": len(briefs),
            "historical_context_ttl_seconds": HISTORICAL_TREND_TTL_SECONDS,
            "historical_context_skew_hours": skew_hours,
            "max_historical_skew_hours": DEFAULT_MAX_HISTORICAL_SKEW_HOURS,
        },
        request_parameters={"quote_currency": quote_currency},
        field_provenance=field_prov,
        warnings=overview_warnings,
    )


def _scripted_skips(collector: Collector, endpoint: str) -> bool:
    handlers = getattr(collector.gateway, "handlers", None)
    return isinstance(handlers, dict) and endpoint not in handlers


def _cmc_id_ranks(payload: dict[str, object] | None) -> dict[int, int]:
    if not isinstance(payload, dict):
        return {}
    rows = payload.get("data")
    if not isinstance(rows, list):
        return {}
    ranks: dict[int, int] = {}
    position = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_id = row.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            continue
        position += 1
        ranks.setdefault(raw_id, position)
    return ranks


def parse_airdrop(payload: dict[str, object] | None) -> AirdropSignal | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("status"), str):
            continue
        name = row.get("project_name")
        end = row.get("end_date")
        return AirdropSignal(
            status=row["status"],
            project_name=name if isinstance(name, str) else None,
            end_date=end if isinstance(end, str) else None,
        )
    return None


def parse_holder_trend(payload: dict[str, object] | None) -> HolderTrendData | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        return None
    last = next((row for row in reversed(rows) if isinstance(row, dict)), None)
    if last is None:
        return None
    holders = _dex_number(last.get("holders"))
    top10 = _dex_number(last.get("holdingRatioOfTop10"))
    top100 = _dex_number(last.get("holdingRatioOfTop100"))
    if holders is None and top10 is None and top100 is None:
        return None
    return HolderTrendData(
        holders=holders,
        top10_holding_ratio=top10,
        top100_holding_ratio=top100,
    )


async def _optional_startup_payload(
    collector: Collector,
    bound: ServiceDeps,
    endpoint: str,
    params: dict[str, object],
    ttl_seconds: int,
) -> tuple[dict[str, object] | None, str | None]:
    if not _capability_allows(bound, endpoint, collector.override):
        return None, "plan"
    if _scripted_skips(collector, endpoint):
        return None, None
    return await collector.get_optional(
        endpoint,
        params,
        ttl_seconds=ttl_seconds,
        context_label="startup context",
    )


async def _startup_attention(
    collector: Collector,
    bound: ServiceDeps,
) -> tuple[dict[int, int], dict[int, int], dict[int, int], set[int] | None, list[str]]:
    notes: list[str] = []
    if not all(
        _capability_allows(bound, endpoint, collector.override)
        for endpoint in _STARTUP_LISTS
    ):
        notes.append(
            "CMC trending, gainers, most-visited, and new listings are outside the current plan."
        )
        return {}, {}, {}, None, notes
    window = {"start": 1, "limit": _ATTENTION_LIMIT, "time_period": "24h"}
    calls = (
        (TRENDING_LATEST, window),
        (TRENDING_GAINERS, {**window, "sort": "percent_change_24h", "sort_dir": "desc"}),
        (TRENDING_VISITED, window),
        (LISTINGS_NEW, {"start": 1, "limit": _ATTENTION_LIMIT}),
    )
    fetched = await asyncio.gather(
        *(
            _optional_startup_payload(collector, bound, endpoint, params, 600)
            for endpoint, params in calls
        )
    )
    payloads: list[dict[str, object] | None] = []
    for payload, note in fetched:
        if note and note != "plan":
            notes.append(note)
        payloads.append(payload)
    new_ids = set(_cmc_id_ranks(payloads[3])) if payloads[3] is not None else None
    return (
        _cmc_id_ranks(payloads[0]),
        _cmc_id_ranks(payloads[1]),
        _cmc_id_ranks(payloads[2]),
        new_ids,
        notes,
    )


async def scan_market_movers(
    params: ScanMoversInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[ScanMoversData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    # Attention lists do not depend on the listings page. Start them now so
    # their wall time overlaps the listings fetch instead of following it.
    attention_task = asyncio.create_task(_startup_attention(collector, bound))
    try:
        scan_notes: list[str] = []
        scan_limit, page = await _deep_scan_limit(
            params.deep_scan,
            params.universe_size,
            override_cmc_key,
            scan_notes,
        )
        rows = await _listings_universe(collector, params.quote_currency, scan_limit, page=page)
        trending, gainers, visited, new_ids, attention_notes = await attention_task
    except Exception:
        if not attention_task.done():
            attention_task.cancel()
        try:
            await attention_task
        except (asyncio.CancelledError, Exception):
            pass
        raise
    btc = _find_raw(rows, "BTC")
    btc_7d = None
    if btc is not None:
        btc_7d = as_float(quote_of(btc, params.quote_currency).get("percent_change_7d"))
    if btc_7d is None:
        collector.records.append(CallRecord(LISTINGS, error="BTC 7d change was missing"))
    eligible_universe: list[UniverseAsset] = []
    excluded_stables = 0
    excluded_tokenized_equities = 0
    excluded_leveraged_tokens = 0
    excluded_benchmark = 0
    unknown_class_count = 0
    corrupt_excluded = 0
    universe_class_counts: dict[str, int] = {}
    for row in rows:
        tags = _raw_tags(row)
        stable_cls = classify_stablecoin(tags)
        u_cls = classify_asset_universe(
            tags,
            symbol=str(row.get("symbol") or ""),
            name=_text(row, "name"),
        )
        universe_class_counts[u_cls] = universe_class_counts.get(u_cls, 0) + 1
        if row.get("symbol") == "BTC":
            excluded_benchmark += 1
            continue
        if stable_cls == "verified_stablecoin" or u_cls == "verified_stablecoin":
            excluded_stables += 1
            continue
        if u_cls == "tokenized_equity_rwa" and not params.include_tokenized_equities:
            excluded_tokenized_equities += 1
            continue
        if u_cls == "leveraged_token" and not params.include_leveraged_tokens:
            excluded_leveraged_tokens += 1
            continue
        if _is_corrupt_listing_quote(row, params.quote_currency):
            corrupt_excluded += 1
            continue
        if stable_cls == "unknown" or u_cls == "unknown":
            unknown_class_count += 1
        eligible_universe.append(_universe(row, params.quote_currency))
    btc_ts_dt = _latest_source_timestamp(collector, LISTINGS)
    btc_ts_iso = btc_ts_dt.isoformat() if btc_ts_dt is not None else None
    trusted_vol_floor = (
        params.min_trusted_volume_24h_usd
        if params.min_trusted_volume_24h_usd is not None
        else DEFAULT_MIN_TRUSTED_VOLUME_24H_USD
    )
    dropped_chase: list[str] = []
    screened = screen_movers(
        eligible_universe,
        btc_percent_change_7d=btc_7d,
        min_market_cap_usd=params.min_market_cap_usd,
        min_volume_24h_usd=params.min_volume_24h_usd,
        min_vol_to_mcap=params.min_vol_to_mcap,
        min_rs_vs_btc_7d=params.min_rs_vs_btc_7d,
        max_24h_gain_pct=params.max_24h_gain_pct,
        max_7d_gain_pct=params.max_7d_gain_pct,
        rank_by=params.rank_by,
        limit=params.limit,
        min_trusted_volume_24h_usd=trusted_vol_floor,
        exclude_low_liquidity=params.exclude_low_liquidity,
        exclude_chase_profiles=params.exclude_chase_profiles,
        dropped_chase=dropped_chase,
    )
    data = ScanMoversData(
        quote_currency=params.quote_currency,
        rank_by=params.rank_by,
        benchmark_btc_change_7d_pct=btc_7d,
        benchmark_timestamp=btc_ts_iso,
        movers=[
            MoverRow(
                cmc_id=row.cmc_id,
                symbol=row.symbol,
                name=row.name,
                market_cap=row.market_cap,
                volume_24h=row.volume_24h,
                volume_to_mcap=row.volume_to_mcap,
                percent_change_24h=row.percent_change_24h,
                percent_change_7d=row.percent_change_7d,
                percent_change_30d=row.percent_change_30d,
                percent_change_60d=row.percent_change_60d,
                rs_vs_btc_7d=row.rs_vs_btc_7d,
                rs_vs_btc_7d_arithmetic_pp=row.rs_vs_btc_7d_arithmetic_pp,
                rs_vs_btc_7d_geometric_pct=row.rs_vs_btc_7d_geometric_pct,
                composite_momentum_score=row.composite_momentum_score,
                timeframes_available=row.timeframes_available,
                momentum_weight_coverage=row.momentum_weight_coverage,
                momentum_missing_timeframes=list(row.momentum_missing_timeframes),
                momentum_effective_weights=row.momentum_effective_weights,
                low_liquidity_flagged=row.low_liquidity_flagged,
                liquidity_warning=row.liquidity_warning,
                multi_horizon_risk=row.multi_horizon_risk,
            )
            for row in screened
        ],
    )
    if trending or gainers or visited or new_ids is not None:
        data = data.model_copy(
            update={
                "movers": [
                    row.model_copy(
                        update={
                            "trending_rank": (
                                trending.get(row.cmc_id) if row.cmc_id is not None else None
                            ),
                            "gainer_rank": (
                                gainers.get(row.cmc_id) if row.cmc_id is not None else None
                            ),
                            "most_visited_rank": (
                                visited.get(row.cmc_id) if row.cmc_id is not None else None
                            ),
                            "newly_listed": (
                                row.cmc_id in new_ids
                                if new_ids is not None and row.cmc_id is not None
                                else None
                            ),
                        }
                    )
                    for row in data.movers
                ]
            }
        )
    notes: list[str] = []
    notes.extend(scan_notes)
    notes.extend(attention_notes)
    if excluded_benchmark > 0:
        notes.append(
            "BTC is excluded from mover rankings because it is the relative-strength "
            f"benchmark (excluded_benchmark={excluded_benchmark}). A market-cap filter "
            "therefore cannot return BTC."
        )
    if params.exclude_chase_profiles:
        shown = dropped_chase[:20]
        extra = len(dropped_chase) - len(shown)
        removed = ", ".join(shown) if shown else "none"
        if extra > 0:
            removed = f"{removed}, and {extra} more"
        notes.append(
            "Anti-chase profile filter removed coins whose 7d return is at least "
            f"{EXTENDED_7D_PCT:.0f}% or whose 30d return is at least {EXTENDED_30D_PCT:.0f}%, "
            "including sharp retracements and potential exhaustion of those rallies, "
            f"before ranking. Removed: {removed}."
        )
    if params.quote_currency != "USD" and (
        params.min_market_cap_usd is not None or params.min_volume_24h_usd is not None
    ):
        notes.append(
            "Market-cap and volume floors were applied in "
            f"{params.quote_currency} units. They were not converted to USD."
        )
    if excluded_stables > 0:
        notes.append(
            f"{excluded_stables} verified stablecoin(s) excluded from directional mover "
            "rankings using CoinMarketCap canonical stablecoin tags."
        )
    if excluded_tokenized_equities > 0:
        notes.append(
            f"{excluded_tokenized_equities} tokenized equity/ETF RWA instrument(s) excluded "
            "from crypto mover rankings under default universe_policy_v2 (set "
            "include_tokenized_equities=true to opt in)."
        )
    if excluded_leveraged_tokens > 0:
        notes.append(
            f"{excluded_leveraged_tokens} leveraged token(s) excluded from crypto mover "
            "rankings under default universe_policy_v2."
        )
    if unknown_class_count > 0:
        notes.append(
            f"{unknown_class_count} asset(s) had missing/empty classification tags "
            "(unknown stablecoin status) and were preserved rather than silently discarded."
        )
    if corrupt_excluded > 0:
        notes.append(
            f"{corrupt_excluded} zero-volume or extreme-outlier listing(s) excluded from "
            "mover rankings to prevent upstream data corruption."
        )
    if any(
        row.timeframes_available is not None and row.timeframes_available < 4 for row in data.movers
    ):
        notes.append(
            "One or more movers had fewer than 4 momentum timeframes (24h/7d/30d/60d); "
            "composite_momentum_score re-normalized available timeframes."
        )
    risk_warnings: list[str] = []
    missing_horizon_syms: list[str] = []
    for mover in data.movers:
        risk = mover.multi_horizon_risk
        if risk in {"EXTENDED_RALLY", "SHARP_RETRACEMENT", "POTENTIAL_EXHAUSTION"}:
            c24 = (
                f"{mover.percent_change_24h:+.1f}%"
                if mover.percent_change_24h is not None
                else "n/a"
            )
            c7 = (
                f"{mover.percent_change_7d:+.1f}%" if mover.percent_change_7d is not None else "n/a"
            )
            c30 = (
                f"{mover.percent_change_30d:+.1f}%"
                if mover.percent_change_30d is not None
                else "n/a"
            )
            risk_warnings.append(f"{mover.symbol}={risk} (24h {c24}, 7d {c7}, 30d {c30})")
        elif risk == "INSUFFICIENT_HISTORY":
            missing_horizon_syms.append(mover.symbol)
    if risk_warnings:
        notes.append(
            "Multi-horizon anti-chase risk warning (descriptive return profile only, "
            "not a confirmed reversal): " + "; ".join(risk_warnings) + "."
        )
    if missing_horizon_syms:
        notes.append(
            "Multi-horizon anti-chase history incomplete (missing 7d or 30d returns, "
            "not zero-filled) for: " + ", ".join(missing_horizon_syms) + "."
        )
    low_liq_movers = [m.symbol for m in data.movers if m.low_liquidity_flagged]
    mover_warnings: list[str] = []
    if low_liq_movers:
        mover_warnings.append(
            f"LOW_LIQUIDITY_MOVER_WARNING: {', '.join(low_liq_movers)} fell below "
            f"trusted liquidity threshold (${trusted_vol_floor:,.0f} 24h vol or "
            f"{DEFAULT_MIN_TRUSTED_VOL_TO_MCAP:.4f} turnover); score does not imply tradability."
        )
    if not data.movers:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif any(record.error for record in collector.records):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    return await _envelope(
        "scan_market_movers",
        status,
        f"{len(data.movers)} movers ranked by {params.rank_by}.",
        data,
        ["composite_momentum_score", "rs_vs_btc_7d", "volume_to_mcap"],
        f"top {scan_limit} listings",
        [row.cmc_id for row in data.movers if row.cmc_id is not None],
        collector,
        bound,
        notes,
        methodology_version=MOMENTUM_METHODOLOGY_VERSION,
        methodology_parameters={
            "universe_policy_version": UNIVERSE_POLICY_VERSION,
            "momentum_weights": MOMENTUM_WEIGHTS,
            "momentum_formula": MOMENTUM_FORMULA_SPEC,
            "rs_formula": "arithmetic_spread_pp (asset_change - btc_change); geometric optional",
            "min_trusted_volume_24h_usd": trusted_vol_floor,
            "min_trusted_vol_to_mcap": DEFAULT_MIN_TRUSTED_VOL_TO_MCAP,
            "exclude_low_liquidity": params.exclude_low_liquidity,
            "low_liquidity_mover_count": len(low_liq_movers),
            "benchmark_btc_change_7d_pct": btc_7d,
            "universe_requested": params.universe_size,
            "universe_scanned": len(rows),
            "universe_eligible": len(eligible_universe),
            "universe_accounted": (
                len(eligible_universe)
                + excluded_benchmark
                + excluded_stables
                + excluded_tokenized_equities
                + excluded_leveraged_tokens
                + corrupt_excluded
            ),
            "excluded_benchmark": excluded_benchmark,
            "benchmark_symbol": "BTC",
            "eligibility_definition": (
                "scanned minus benchmark BTC, verified stablecoins, tokenized equities "
                "(unless opted in), leveraged tokens (unless opted in), and corrupt quotes. "
                "detect_market_anomalies keeps BTC in its eligible population."
            ),
            "filters_applied": {
                "min_market_cap_usd": params.min_market_cap_usd,
                "min_volume_24h_usd": params.min_volume_24h_usd,
                "min_vol_to_mcap": params.min_vol_to_mcap,
                "min_rs_vs_btc_7d": params.min_rs_vs_btc_7d,
                "max_24h_gain_pct": params.max_24h_gain_pct,
                "max_7d_gain_pct": params.max_7d_gain_pct,
                "exclude_low_liquidity": params.exclude_low_liquidity,
                "exclude_chase_profiles": params.exclude_chase_profiles,
                "quote_currency": params.quote_currency,
            },
            "ranked_count": len(data.movers),
            "excluded_stablecoins": excluded_stables,
            "excluded_tokenized_equities": excluded_tokenized_equities,
            "excluded_leveraged_tokens": excluded_leveraged_tokens,
            "excluded_corrupt_or_zero_volume": corrupt_excluded,
            "unknown_classification_retained": unknown_class_count,
            "universe_class_breakdown": universe_class_counts,
            "include_tokenized_equities": params.include_tokenized_equities,
            "include_leveraged_tokens": params.include_leveraged_tokens,
            "rank_by": params.rank_by,
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "movers_universe": _endpoint_provenance(
                collector, LISTINGS, available=bool(rows)
            ),
            "btc_benchmark_7d": _endpoint_provenance(
                collector,
                LISTINGS,
                available=btc_7d is not None,
                unavailable_availability="UNAVAILABLE_SOURCE",
                reason_code="BTC_7D_MISSING",
            ),
        },
        warnings=mover_warnings,
    )


async def compare_assets(
    params: CompareAssetsInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[CompareAssetsData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    unresolved_syms: list[str] = []
    ambiguous_syms: dict[str, list[dict[str, object]]] = {}
    ids, notes = await _resolve(
        bound,
        collector,
        [*params.symbols, "BTC"],
        unresolved_out=unresolved_syms,
        ambiguous_out=ambiguous_syms,
    )
    assets = await _quoted(collector, ids, params.quote_currency)
    btc_quote = quote_of(assets.get("BTC") or {}, params.quote_currency)
    comparisons: list[AssetComparison] = []
    any_ohlcv_available = False
    quoted_symbols: list[tuple[str, dict[str, object], int | None]] = []
    for symbol in params.symbols:
        asset = assets.get(symbol)
        if asset is None:
            notes.append(f"{symbol} had no quote")
            continue
        cmc_id = asset.get("id") if isinstance(asset.get("id"), int) else None
        quoted_symbols.append((symbol, asset, cmc_id))
    unique_ids = list(
        dict.fromkeys(cmc_id for _, _, cmc_id in quoted_symbols if cmc_id is not None)
    )
    close_rows = await asyncio.gather(
        *(_closes(collector, bound, cmc_id, params.quote_currency) for cmc_id in unique_ids)
    )
    closes_by_id = dict(zip(unique_ids, close_rows, strict=True))
    for symbol, asset, cmc_id in quoted_symbols:
        closes = closes_by_id.get(cmc_id, []) if cmc_id is not None else []
        if closes:
            any_ohlcv_available = True
        series = utc_daily_close(closes)
        comparisons.append(_comparison(symbol, asset, params.quote_currency, series, btc_quote))
    if any(
        row.timeframes_available is not None and row.timeframes_available < 4 for row in comparisons
    ):
        notes.append(
            "One or more assets had fewer than 4 momentum timeframes (24h/7d/30d/60d); "
            "composite_momentum_score re-normalized available timeframes."
        )
    btc_ts_dt = _latest_source_timestamp(collector, QUOTES)
    btc_ts_iso = btc_ts_dt.isoformat() if btc_ts_dt is not None else None
    data = CompareAssetsData(
        quote_currency=params.quote_currency,
        benchmark_btc_change_7d_pct=as_float(btc_quote.get("percent_change_7d")),
        benchmark_timestamp=btc_ts_iso,
        assets=comparisons,
    )
    if not comparisons:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif len(comparisons) < len(params.symbols) or any(
        record.error for record in collector.records
    ):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    warnings: list[str] = []
    if unresolved_syms:
        warnings.append(f"SYMBOL_NOT_FOUND: {', '.join(unresolved_syms)}")
    if ambiguous_syms:
        warnings.append(f"AMBIGUOUS_SYMBOL_RANK_SELECTED: {', '.join(sorted(ambiguous_syms))}")
    return await _envelope(
        "compare_assets",
        status,
        (
            f"Compared {len(comparisons)} of {len(params.symbols)} requested assets."
            if len(comparisons) < len(params.symbols)
            else f"Compared {len(comparisons)} assets."
        ),
        data,
        [
            "volume_to_mcap",
            "fdv_to_mcap_ratio",
            "relative_strength",
            "composite_momentum_score",
            "annualized_volatility",
        ],
        "latest quotes; daily OHLCV when available",
        [row.cmc_id for row in comparisons if row.cmc_id is not None],
        collector,
        bound,
        notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "momentum_weights": MOMENTUM_WEIGHTS,
            "momentum_formula": MOMENTUM_FORMULA_SPEC,
            "rs_formula": "arithmetic_spread_pp (asset_change - btc_change); geometric optional",
            "supply_metric_semantics": {
                "circulating_supply_pct": "circulating_supply / max_supply * 100",
                "circulating_vs_total_supply_pct": "circulating_supply / total_supply * 100",
            },
            "requested_symbols": params.symbols,
            "resolved_count": len(comparisons),
            "unresolved_symbols": unresolved_syms,
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "quotes": _endpoint_provenance(
                collector,
                QUOTES,
                available=bool(comparisons),
                unavailable_availability="INVALID_SYMBOL"
                if unresolved_syms and not comparisons
                else "UNAVAILABLE_SOURCE",
                reason_code="SYMBOL_NOT_FOUND" if unresolved_syms and not comparisons else None,
            ),
            "historical_risk_365d": _endpoint_provenance(
                collector,
                OHLCV,
                available=any_ohlcv_available,
                unavailable_availability="INVALID_SYMBOL"
                if unresolved_syms and not comparisons
                else "UNAVAILABLE_TIER",
                reason_code=(
                    "SYMBOL_NOT_FOUND"
                    if unresolved_syms and not comparisons
                    else "CMC_OHLCV_TIER_RESTRICTED"
                ),
            ),
        },
        warnings=warnings,
    )


def _is_native_coin_placeholder(
    info: dict[str, object],
    cmc_id: int,
    contracts: tuple[DexContract, ...],
) -> bool:
    """True when CMC info identifies a native L1 coin via a placeholder address."""
    native_cat, native_addr = info_native_platform_address(info, cmc_id)
    if (
        native_cat == "coin"
        and native_addr is not None
        and is_native_placeholder_contract(native_addr)
    ):
        return True
    return bool(contracts and is_native_placeholder_contract(contracts[0].address))


def _record_skipped_endpoints(collector: Collector, *endpoints: str) -> None:
    """Record pre-network skipped endpoints so evidence.cmc_endpoints_skipped stays accurate."""
    seen = {record.endpoint for record in collector.records}
    for endpoint in endpoints:
        if endpoint not in seen:
            collector.records.append(CallRecord(endpoint, network_dispatched=False))
            seen.add(endpoint)


async def _load_dex_profile(
    collector: Collector,
    info: dict[str, object],
    cmc_id: int,
    notes: list[str],
    *,
    quote_currency: str,
    want_candles: bool,
) -> tuple[DexProfileData | None, list[tuple[datetime, float]]]:
    """Basic and Startup share platform, security, pools, and k-line."""
    contracts = contracts_from_info(info, cmc_id)
    if not contracts:
        return None, []
    want_kline = want_candles and quote_currency.strip().upper() == "USD"
    skipped_dex = [SECURITY, POOLS, *([KLINE_CANDLES] if want_kline else [])]
    if _is_native_coin_placeholder(info, cmc_id, contracts):
        if any(item.platform_id is None for item in contracts):
            platforms, _ = await collector.get_optional(
                PLATFORM_LIST,
                {},
                ttl_seconds=86400,
                context_label="DEX platform list",
            )
            if platforms:
                contracts = bind_platforms(contracts, platform_index(platforms))
        _record_skipped_endpoints(collector, *skipped_dex)
        notes.append(
            "DEX security, pool, and k-line lookups were skipped for native placeholder "
            "contract(s)."
        )
        return (
            DexProfileData(
                contracts=[
                    DexContractData(
                        platform_name=item.platform_name,
                        address=item.address,
                        platform_id=item.platform_id,
                    )
                    for item in contracts
                ],
            ),
            [],
        )
    primary = select_primary_dex_contract(contracts)
    if primary is None:
        _record_skipped_endpoints(collector, *skipped_dex)
        notes.append(
            "DEX security, pool, and k-line lookups were skipped because no non-placeholder "
            "contract address was available."
        )
        return (
            DexProfileData(
                contracts=[
                    DexContractData(
                        platform_name=item.platform_name,
                        address=item.address,
                        platform_id=item.platform_id,
                    )
                    for item in contracts
                ],
            ),
            [],
        )
    platforms, platform_note = await collector.get_optional(
        PLATFORM_LIST,
        {},
        ttl_seconds=86400,
        context_label="DEX platform list",
    )
    if platforms:
        contracts = bind_platforms(contracts, platform_index(platforms))
        primary = select_primary_dex_contract(contracts) or primary
    canonical_primary = canonical_dex_contract(primary)
    if canonical_primary.address != primary.address:
        notes.append(
            f"DEX security and pool lookups used Wrapped {canonical_primary.platform_name} "
            f"({canonical_primary.address}) as the canonical on-chain proxy for "
            f"{primary.address}."
        )
    primary = canonical_primary
    security_task = collector.get_optional(
        SECURITY,
        {"platformName": primary.platform_name, "address": primary.address},
        ttl_seconds=3600,
        context_label="DEX security",
    )
    pools_task = collector.get_optional(
        POOLS,
        {"platform": primary.platform_name, "address": primary.address, "size": 50},
        ttl_seconds=900,
        context_label="DEX pools",
    )
    kline_task = (
        collector.get_optional(
            KLINE_CANDLES,
            {
                "platform": primary.platform_name,
                "address": primary.address,
                "interval": "1d",
                "unit": "usd",
                "limit": 365,
            },
            ttl_seconds=3600,
            context_label="DEX k-line",
        )
        if want_kline
        else None
    )
    if kline_task is None:
        (security_payload, security_note), (pools_payload, pools_note) = await asyncio.gather(
            security_task, pools_task
        )
        kline_payload, kline_note = None, None
    else:
        (
            (security_payload, security_note),
            (pools_payload, pools_note),
            (kline_payload, kline_note),
        ) = await asyncio.gather(security_task, pools_task, kline_task)
    for note in (platform_note, security_note, pools_note, kline_note):
        if note:
            notes.append(note)
    security = parse_security(security_payload) if security_payload else None
    pool = parse_top_pool(pools_payload) if pools_payload else None
    block = security_block_reason(security)
    if block:
        notes.append(block)
    candles = ohlcv_points(kline_payload, "USD") if kline_payload else []
    profile = DexProfileData(
        contracts=[
            DexContractData(
                platform_name=item.platform_name,
                address=item.address,
                platform_id=item.platform_id,
            )
            for item in contracts
        ],
        security=(
            None
            if security is None
            else DexSecurityData(
                security_level=security.security_level,
                buy_tax=security.buy_tax,
                sell_tax=security.sell_tax,
                sell_tax_pct=security.sell_tax_pct,
                honeypot_status=security.honeypot_status,
                mintable_status=security.mintable_status,
                freezable_status=security.freezable_status,
                rug_pull_status=security.rug_pull_status,
                fake_token_status=security.fake_token_status,
                source=security.source,
            )
        ),
        top_pool=(
            None
            if pool is None
            else DexPoolData(
                pool_address=pool.pool_address,
                exchange_name=pool.exchange_name,
                liquidity_usd=pool.liquidity_usd,
            )
        ),
        block_reason=block,
    )
    return profile, candles


async def analyze_asset(
    params: AnalyzeAssetInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[AnalyzeAssetData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    unresolved_syms: list[str] = []
    ambiguous_syms: dict[str, list[dict[str, object]]] = {}
    ids, notes = await _resolve(
        bound,
        collector,
        [params.symbol, "BTC"],
        unresolved_out=unresolved_syms,
        ambiguous_out=ambiguous_syms,
    )
    resolved_id = ids.get(params.symbol)
    assets = await _quoted(collector, ids, params.quote_currency) if resolved_id is not None else {}
    asset = assets.get(params.symbol)
    btc = assets.get("BTC")
    tags: list[str] = []
    periods: list[PricePerformance] = []
    closes: list[tuple[datetime, float]] = []
    dex_profile: DexProfileData | None = None
    airdrop: AirdropSignal | None = None
    holder_trend: HolderTrendData | None = None
    performance_unavailable = False
    if resolved_id is None:
        notes.append(f"{params.symbol} could not be resolved to a canonical CoinMarketCap ID.")
    else:
        async def _performance() -> tuple[dict[str, object] | None, bool]:
            if not _capability_allows(bound, PERFORMANCE, collector.override):
                return None, True
            payload = await collector.get(PERFORMANCE, {"id": str(resolved_id)})
            return payload, payload is None

        info, performance_result, closes = await asyncio.gather(
            collector.get(INFO, {"id": str(resolved_id)}),
            _performance(),
            _closes(collector, bound, resolved_id, params.quote_currency),
        )
        tags = _tags(info or {}, resolved_id)
        performance, performance_unavailable = performance_result
        if performance_unavailable and not _capability_allows(
            bound, PERFORMANCE, collector.override
        ):
            notes.append("Price performance stats are outside the current CoinMarketCap plan.")
        elif performance is not None:
            periods = [
                PricePerformance(**row)
                for row in performance_rows(performance, params.quote_currency)
            ]
        contracts = contracts_from_info(info or {}, resolved_id)
        selected_contract = (
            None
            if not contracts or _is_native_coin_placeholder(info or {}, resolved_id, contracts)
            else select_primary_dex_contract(contracts)
        )
        contract = canonical_dex_contract(selected_contract) if selected_contract else None

        async def _airdrop() -> tuple[AirdropSignal | None, str | None]:
            payload, note = await _optional_startup_payload(
                collector,
                bound,
                AIRDROPS,
                {"id": str(resolved_id), "status": "ONGOING", "limit": 5},
                900,
            )
            return parse_airdrop(payload), note

        async def _holders() -> tuple[HolderTrendData | None, str | None]:
            if not params.include_dex:
                if contracts:
                    _record_skipped_endpoints(collector, HOLDERS_TREND)
                return None, None
            if not _capability_allows(bound, HOLDERS_TREND, collector.override):
                return None, "plan"
            if contract is None or _scripted_skips(collector, HOLDERS_TREND):
                if contracts:
                    _record_skipped_endpoints(collector, HOLDERS_TREND)
                return None, None
            payload, note = await _optional_startup_payload(
                collector,
                bound,
                HOLDERS_TREND,
                {
                    "platform": contract.platform_name,
                    "tokenAddress": contract.address,
                    "interval": "1d",
                    "limit": 30,
                },
                3600,
            )
            return parse_holder_trend(payload), note

        async def _dex_or_skip() -> tuple[DexProfileData | None, list[tuple[datetime, float]]]:
            if not params.include_dex:
                if contracts:
                    want_kline = not closes and params.quote_currency.strip().upper() == "USD"
                    _record_skipped_endpoints(
                        collector,
                        SECURITY,
                        POOLS,
                        *([KLINE_CANDLES] if want_kline else []),
                    )
                notes.append(
                    "DEX profile and holder trend lookups were skipped (include_dex=false)."
                )
                if contracts:
                    return (
                        DexProfileData(
                            contracts=[
                                DexContractData(
                                    platform_name=item.platform_name,
                                    address=item.address,
                                    platform_id=item.platform_id,
                                )
                                for item in contracts
                            ]
                        ),
                        [],
                    )
                return None, []
            return await _load_dex_profile(
                collector,
                info or {},
                resolved_id,
                notes,
                quote_currency=params.quote_currency,
                want_candles=not closes,
            )

        dex_result, airdrop_result, holder_result = await asyncio.gather(
            _dex_or_skip(),
            _airdrop(),
            _holders(),
        )
        dex_profile, kline_closes = dex_result
        airdrop, airdrop_note = airdrop_result
        holder_trend, holder_note = holder_result
        plan_parts = [
            label
            for label, note in (("airdrops", airdrop_note), ("holder trend", holder_note))
            if note == "plan"
        ]
        if plan_parts:
            notes.append(
                f"{' and '.join(plan_parts)} are outside the current CoinMarketCap plan."
            )
        for note in (airdrop_note, holder_note):
            if note and note != "plan":
                notes.append(note)
        if not closes and kline_closes:
            closes = kline_closes
            notes.append(
                f"{params.symbol} daily closes came from {KLINE_CANDLES} "
                "for the primary contract."
            )
    series = utc_daily_close(closes)
    quote = quote_of(asset or {}, params.quote_currency)
    btc_quote = quote_of(btc or {}, params.quote_currency)
    change_24h = as_float(quote.get("percent_change_24h"))
    change_7d = as_float(quote.get("percent_change_7d"))
    change_30d = as_float(quote.get("percent_change_30d"))
    change_60d = as_float(quote.get("percent_change_60d"))
    mom_eval = evaluate_momentum_with_coverage(
        {
            "24h": change_24h,
            "7d": change_7d,
            "30d": change_30d,
            "60d": change_60d,
        }
    )
    momentum_score = mom_eval.score
    tf_count = mom_eval.timeframes_available
    if 0 < tf_count < 4:
        notes.append(
            f"{params.symbol} had {tf_count} of 4 momentum timeframes (24h/7d/30d/60d; "
            f"weight_coverage={mom_eval.weight_coverage:.2f}, "
            f"missing={list(mom_eval.missing_timeframes)}); "
            "composite_momentum_score re-normalized available timeframes."
        )
    data = AnalyzeAssetData(
        symbol=params.symbol,
        cmc_id=resolved_id,
        name=_text(asset, "name") if asset else None,
        quote_currency=params.quote_currency,
        price=as_float(quote.get("price")),
        market_cap=as_float(quote.get("market_cap")),
        volume_24h=as_float(quote.get("volume_24h")),
        volume_to_mcap=volume_to_mcap(
            as_float(quote.get("volume_24h")),
            as_float(quote.get("market_cap")),
        ),
        fdv_to_mcap_ratio=fdv_to_mcap_ratio(
            as_float(quote.get("fully_diluted_market_cap")),
            as_float(quote.get("market_cap")),
        ),
        circulating_supply=as_float((asset or {}).get("circulating_supply")),
        total_supply=as_float((asset or {}).get("total_supply")),
        max_supply=as_float((asset or {}).get("max_supply")),
        circulating_supply_pct=circulating_supply_pct(
            as_float((asset or {}).get("circulating_supply")),
            as_float((asset or {}).get("max_supply")),
        ),
        circulating_vs_total_supply_pct=circulating_vs_total_supply_pct(
            as_float((asset or {}).get("circulating_supply")),
            as_float((asset or {}).get("total_supply")),
        ),
        tags=tags,
        percent_change_24h=change_24h,
        percent_change_7d=change_7d,
        percent_change_30d=change_30d,
        percent_change_60d=change_60d,
        rs_vs_btc_24h=relative_strength(
            change_24h,
            as_float(btc_quote.get("percent_change_24h")),
        ),
        rs_vs_btc_7d=relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        rs_vs_btc_30d=relative_strength(
            change_30d,
            as_float(btc_quote.get("percent_change_30d")),
        ),
        rs_vs_btc_7d_arithmetic_pp=relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        rs_vs_btc_7d_geometric_pct=geometric_relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        benchmark_btc_change_7d_pct=as_float(btc_quote.get("percent_change_7d")),
        benchmark_timestamp=(
            ts.isoformat() if (ts := _latest_source_timestamp(collector, QUOTES)) else None
        ),
        composite_momentum_score=momentum_score,
        timeframes_available=tf_count,
        momentum_weight_coverage=mom_eval.weight_coverage,
        momentum_missing_timeframes=list(mom_eval.missing_timeframes),
        momentum_effective_weights=mom_eval.effective_weights,
        annualized_volatility=annualized_volatility(log_returns(series)),
        max_drawdown=maximum_drawdown(series),
        price_performance=periods,
        dex=dex_profile,
        airdrop=airdrop,
        holder_trend=holder_trend,
    )
    if data.max_supply is None and data.circulating_vs_total_supply_pct is not None:
        notes.append(
            f"{params.symbol} max_supply is unavailable/uncapped; circulating_supply_pct "
            "(ratio to max_supply) is null while circulating_vs_total_supply_pct is provided."
        )
    if asset is None:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif performance_unavailable or any(record.error for record in collector.records):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    warnings: list[str] = []
    if resolved_id is None:
        warnings.append(f"SYMBOL_NOT_FOUND: {params.symbol}")
    elif params.symbol in ambiguous_syms:
        warnings.append(f"AMBIGUOUS_SYMBOL_RANK_SELECTED: {params.symbol} -> cmc_id={resolved_id}")
    for rec in collector.records:
        if rec.error and rec.error_category not in {None, "symbol_not_found", "tier_restricted"}:
            warnings.append(f"ENDPOINT_ERROR: {rec.endpoint} ({rec.error_category})")
    return await _envelope(
        "analyze_asset",
        status,
        f"{params.symbol} asset profile.",
        data,
        [
            "supply",
            "relative_strength",
            "composite_momentum_score",
            "annualized_volatility",
            "max_drawdown",
        ],
        "latest quote and info; daily history when available",
        [resolved_id] if resolved_id is not None else [],
        collector,
        bound,
        notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "momentum_weights": MOMENTUM_WEIGHTS,
            "momentum_formula": MOMENTUM_FORMULA_SPEC,
            "rs_formula": "arithmetic_spread_pp (asset_change - btc_change); geometric optional",
            "supply_metric_semantics": {
                "circulating_supply_pct": "circulating_supply / max_supply * 100",
                "circulating_vs_total_supply_pct": "circulating_supply / total_supply * 100",
            },
            "symbol_resolved": resolved_id is not None,
            "ambiguous_candidates": ambiguous_syms.get(params.symbol),
        },
        request_parameters=params.model_dump(
            mode="json",
            exclude={"include_dex"} if params.include_dex else set(),
        ),
        field_provenance={
            "quote": _endpoint_provenance(
                collector,
                QUOTES,
                available=asset is not None,
                unavailable_availability="INVALID_SYMBOL"
                if resolved_id is None
                else "UNAVAILABLE_SOURCE",
                reason_code="SYMBOL_NOT_FOUND" if resolved_id is None else None,
            ),
            "price_performance": _endpoint_provenance(
                collector,
                PERFORMANCE,
                available=bool(periods),
                unavailable_availability="INVALID_SYMBOL"
                if resolved_id is None
                else "UNAVAILABLE_TIER",
                reason_code=(
                    "SYMBOL_NOT_FOUND"
                    if resolved_id is None
                    else "CMC_PERFORMANCE_TIER_RESTRICTED"
                ),
            ),
            "historical_risk_365d": _endpoint_provenance(
                collector,
                OHLCV,
                available=data.annualized_volatility is not None,
                unavailable_availability="INVALID_SYMBOL"
                if resolved_id is None
                else "UNAVAILABLE_TIER",
                reason_code=(
                    "SYMBOL_NOT_FOUND"
                    if resolved_id is None
                    else "CMC_OHLCV_TIER_RESTRICTED"
                ),
            ),
        },
        warnings=warnings,
    )


async def analyze_momentum(
    params: AnalyzeMomentumInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[AnalyzeMomentumData]:
    bound = _bound(deps)
    symbols = list(dict.fromkeys([*params.symbols, "BTC"]))
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    unresolved_syms: list[str] = []
    ambiguous_syms: dict[str, list[dict[str, object]]] = {}
    ids, notes = await _resolve(
        bound,
        collector,
        symbols,
        unresolved_out=unresolved_syms,
        ambiguous_out=ambiguous_syms,
    )
    assets = await _quoted(collector, ids, params.quote_currency)
    btc = quote_of(assets.get("BTC") or {}, params.quote_currency)
    rows: list[MomentumRow] = []
    resolved_count = 0
    for symbol in params.symbols:
        asset = assets.get(symbol)
        if asset is None:
            notes.append(f"{symbol} had no quote")
        else:
            resolved_count += 1
        rows.append(_momentum_row(symbol, asset, params.quote_currency, btc))
    if any(
        row.timeframes_available is not None and 0 < row.timeframes_available < 4 for row in rows
    ):
        notes.append(
            "One or more assets had fewer than 4 momentum timeframes (24h/7d/30d/60d); "
            "composite_momentum_score re-normalized available timeframes."
        )
    btc_ts_dt = _latest_source_timestamp(collector, QUOTES)
    btc_ts_iso = btc_ts_dt.isoformat() if btc_ts_dt is not None else None
    rows = [
        row.model_copy(
            update={
                "benchmark_btc_change_7d_pct": as_float(btc.get("percent_change_7d")),
                "benchmark_timestamp": btc_ts_iso,
            }
        )
        for row in rows
    ]
    data = AnalyzeMomentumData(
        quote_currency=params.quote_currency,
        benchmark_btc_change_7d_pct=as_float(btc.get("percent_change_7d")),
        benchmark_timestamp=btc_ts_iso,
        assets=rows,
    )
    if resolved_count == 0:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif resolved_count < len(params.symbols) or any(record.error for record in collector.records):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    warnings: list[str] = []
    if unresolved_syms:
        warnings.append(f"SYMBOL_NOT_FOUND: {', '.join(unresolved_syms)}")
    return await _envelope(
        "analyze_momentum",
        status,
        f"Momentum for {resolved_count} of {len(params.symbols)} assets.",
        data,
        [
            "multi_timeframe_return",
            "relative_strength",
            "composite_momentum_score",
            "acceleration_7d_vs_30d",
            "daily_rate_spread_7d_vs_30d_pct",
            "compound_daily_rate_spread_7d_vs_30d_pct",
        ],
        "latest quotes",
        [row.cmc_id for row in rows if row.cmc_id is not None],
        collector,
        bound,
        notes,
        methodology_version=MOMENTUM_METHODOLOGY_VERSION,
        methodology_parameters={
            "momentum_weights": MOMENTUM_WEIGHTS,
            "momentum_formula": MOMENTUM_FORMULA_SPEC,
            "rs_formula": "arithmetic_spread_pp (asset_change - btc_change); geometric optional",
            "daily_rate_spread_formulas": {
                "daily_rate_spread_7d_vs_30d_pct": "simple_average: (r7/7) - (r30/30) pp/day",
                "compound_daily_rate_spread_7d_vs_30d_pct": (
                    "compound_geometric: ((1+r7/100)^(1/7)-1) - ((1+r30/100)^(1/30)-1) pp/day"
                ),
            },
            "acceleration_note": (
                "acceleration_7d_vs_30d is cumulative (7d - 30d) pp spread; "
                "daily_rate_spread_7d_vs_30d_pct uses simple daily average and "
                "compound_daily_rate_spread_7d_vs_30d_pct uses geometric daily compounding."
            ),
            "resolved_count": resolved_count,
            "requested_count": len(params.symbols),
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "quotes": _endpoint_provenance(
                collector,
                QUOTES,
                available=resolved_count > 0,
                unavailable_availability="INVALID_SYMBOL"
                if resolved_count == 0 and unresolved_syms
                else "UNAVAILABLE_SOURCE",
            ),
            "btc_benchmark": _endpoint_provenance(
                collector,
                QUOTES,
                available=bool(btc),
                unavailable_availability="UNAVAILABLE_SOURCE",
                reason_code="BTC_BENCHMARK_MISSING",
            ),
        },
        warnings=warnings,
    )


async def detect_market_anomalies(
    params: DetectAnomaliesInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[DetectAnomaliesData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    scan_notes: list[str] = []
    scan_limit, page = await _deep_scan_limit(
        params.deep_scan,
        params.universe_size,
        override_cmc_key,
        scan_notes,
    )
    rows = await _listings_universe(collector, params.quote_currency, scan_limit, page=page)
    btc = _find_raw(rows, "BTC")
    btc_change = (
        as_float(quote_of(btc, params.quote_currency).get("percent_change_24h"))
        if btc is not None
        else None
    )
    norm_quote = params.quote_currency.strip().upper() or "USD"
    usd_per_quote = await _resolve_usd_per_quote(collector, btc, norm_quote)
    eligible_rows: list[dict[str, object]] = []
    excluded_stables = 0
    excluded_tokenized_equities = 0
    excluded_leveraged_tokens = 0
    unknown_class_count = 0
    corrupt_excluded = 0
    for row in rows:
        tags = _raw_tags(row)
        stable_cls = classify_stablecoin(tags)
        u_cls = classify_asset_universe(
            tags,
            symbol=str(row.get("symbol") or ""),
            name=_text(row, "name"),
        )
        if stable_cls == "verified_stablecoin" or u_cls == "verified_stablecoin":
            excluded_stables += 1
            continue
        if u_cls == "tokenized_equity_rwa":
            excluded_tokenized_equities += 1
            continue
        if u_cls == "leveraged_token":
            excluded_leveraged_tokens += 1
            continue
        if _is_corrupt_listing_quote(row, params.quote_currency, allow_zero_volume=True):
            corrupt_excluded += 1
            continue
        if stable_cls == "unknown" or u_cls == "unknown":
            unknown_class_count += 1
        eligible_rows.append(row)
    notes: list[str] = []
    notes.extend(scan_notes)
    if btc is not None:
        notes.append(
            "BTC remains inside the anomaly population because it is the divergence "
            "benchmark. scan_market_movers excludes that same BTC row from rankings, "
            "so universe_eligible there is one lower when both tools read this page."
        )
    if excluded_stables > 0:
        notes.append(
            f"{excluded_stables} verified stablecoin(s) excluded from anomaly distribution "
            "calculations using CoinMarketCap canonical stablecoin tags."
        )
    if excluded_tokenized_equities > 0:
        notes.append(
            f"{excluded_tokenized_equities} tokenized equity/ETF RWA instrument(s) excluded from "
            "crypto anomaly distribution under universe_policy_v2."
        )
    if excluded_leveraged_tokens > 0:
        notes.append(
            f"{excluded_leveraged_tokens} leveraged token(s) excluded from anomaly distribution."
        )
    if corrupt_excluded > 0:
        notes.append(
            f"{corrupt_excluded} listing(s) with extreme corrupt return values (>5,000% 24h) "
            "excluded so statistical anomaly thresholds remain valid."
        )
    if unknown_class_count > 0:
        notes.append(
            f"{unknown_class_count} asset(s) had missing/empty classification tags "
            "(unknown stablecoin status) and were preserved in the eligible population."
        )
    ratios = [
        log_volume_to_mcap(
            volume_to_mcap(
                as_float(quote_of(row, params.quote_currency).get("volume_24h")),
                as_float(quote_of(row, params.quote_currency).get("market_cap")),
            )
        )
        for row in eligible_rows
    ]
    changes = [
        as_float(quote_of(row, params.quote_currency).get("percent_change_24h"))
        for row in eligible_rows
    ]
    valid_ratio_count = sum(1 for val in ratios if val is not None)
    valid_change_count = sum(1 for val in changes if val is not None)
    insufficient_sample = False
    if valid_ratio_count < MIN_ANOMALY_SAMPLE:
        volume_hits: list[AnomalyHit] = []
        insufficient_sample = True
        notes.append(
            f"Eligible non-stablecoin sample for ln_volume_to_mcap ({valid_ratio_count}) is "
            f"below minimum {MIN_ANOMALY_SAMPLE}; volume outlier detection withheld."
        )
    else:
        volume_hits = _outlier_hits(
            eligible_rows,
            ratios,
            "ln_volume_to_mcap",
            quote_currency=params.quote_currency,
            usd_per_quote=usd_per_quote,
        )
    if valid_change_count < MIN_ANOMALY_SAMPLE:
        change_hits: list[AnomalyHit] = []
        insufficient_sample = True
        notes.append(
            f"Eligible non-stablecoin sample for percent_change_24h ({valid_change_count}) is "
            f"below minimum {MIN_ANOMALY_SAMPLE}; price-change outlier detection withheld."
        )
    else:
        change_hits = _outlier_hits(
            eligible_rows,
            changes,
            "percent_change_24h",
            quote_currency=params.quote_currency,
            usd_per_quote=usd_per_quote,
        )
    high_vol_syms: list[str] = []
    low_vol_syms: list[str] = []
    unclear_vol_syms: list[str] = []
    for hit in volume_hits:
        direction = hit.direction
        if direction == "HIGH_VOLUME_TO_MCAP":
            high_vol_syms.append(hit.symbol)
        elif direction == "LOW_VOLUME_ILLIQUIDITY":
            low_vol_syms.append(hit.symbol)
        else:
            unclear_vol_syms.append(hit.symbol)
    if volume_hits:
        parts: list[str] = []
        if high_vol_syms:
            parts.append(
                f"high volume/mcap positive tail ({len(high_vol_syms)}): "
                + ", ".join(high_vol_syms)
            )
        if low_vol_syms:
            parts.append(
                f"low volume/possible illiquidity negative tail, NOT volume spikes "
                f"({len(low_vol_syms)}): " + ", ".join(low_vol_syms)
            )
        if unclear_vol_syms:
            parts.append(
                f"insufficient/mixed tail direction ({len(unclear_vol_syms)}): "
                + ", ".join(unclear_vol_syms)
            )
        notes.append(
            "Volume/MCap outlier direction breakdown (statistical anomalies alone are "
            "neither bullish nor bearish): " + "; ".join(parts) + "."
        )
    divergences = []
    illiquid_divergences: list[str] = []
    for row in eligible_rows:
        change = as_float(quote_of(row, params.quote_currency).get("percent_change_24h"))
        symbol = str(row.get("symbol") or "")
        if symbol == "BTC":
            continue
        div_cls = classify_btc_divergence(change, btc_change)
        if div_cls is None:
            continue
        mq, liq_flag = _classify_row_market_quality(
            row, params.quote_currency, usd_per_quote=usd_per_quote
        )
        if liq_flag:
            illiquid_divergences.append(symbol)
        divergences.append(
            BtcDivergence(
                symbol=symbol,
                cmc_id=row.get("id") if isinstance(row.get("id"), int) else None,
                asset_change_24h_pct=change,
                btc_change_24h_pct=btc_change,
                divergence_pct=div_cls.divergence_pct,
                divergence_type=div_cls.divergence_type,
                market_quality=mq,
                liquidity_flagged=liq_flag,
            )
        )
    if btc_change is None:
        notes.append(
            "BTC 24h benchmark return was unavailable in sampled listings; btc_divergences "
            "detection skipped cleanly."
        )
    max_abs_24h = max((abs(v) for v in changes if v is not None), default=0.0)
    if max_abs_24h >= 200.0:
        notes.append(
            f"Extreme 24h return tail ({max_abs_24h:.1f}%) expands sample standard deviation; "
            "compare modified_z_score (MAD-based) alongside standard z_score."
        )
    data = DetectAnomaliesData(
        quote_currency=params.quote_currency,
        volume_mcap_outliers=volume_hits,
        price_change_outliers=change_hits,
        btc_divergences=divergences,
    )
    if not eligible_rows or (
        valid_ratio_count < MIN_ANOMALY_SAMPLE and valid_change_count < MIN_ANOMALY_SAMPLE
    ):
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif insufficient_sample or any(record.error for record in collector.records):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    summary = (
        f"{len(volume_hits) + len(change_hits)} outliers "
        f"({len(high_vol_syms)} high-volume, {len(low_vol_syms)} low-volume/illiquidity, "
        f"{len(change_hits)} price-change) and {len(divergences)} BTC divergences."
    )
    illiquid_price_outliers = [
        hit.symbol for hit in change_hits if hit.liquidity_flagged is True
    ]
    anom_warnings: list[str] = []
    if illiquid_price_outliers:
        anom_warnings.append(
            "Low-liquidity price outlier warning (unreliable / thin-book move): "
            + ", ".join(illiquid_price_outliers)
        )
    if illiquid_divergences:
        anom_warnings.append(
            "Low-liquidity BTC divergence warning (thin-book move, not confirmed liquidity): "
            + ", ".join(illiquid_divergences)
        )
    if usd_per_quote is None:
        notes.append(
            f"24h USD volume liquidity floor (${DEFAULT_MIN_TRUSTED_VOLUME_24H_USD:,.0f}) was not "
            f"applied in {norm_quote} without a USD conversion rate; market_quality checks "
            f"vol/mcap >= {DEFAULT_MIN_TRUSTED_VOL_TO_MCAP:.4f} only."
        )
    notes.append(
        "Statistical anomalies (z_score / modified_z_score / BTC divergence) measure distribution "
        "deviation only and are separated from market_quality; thin-book signals do not imply "
        "tradable or actionable opportunities."
    )
    return await _envelope(
        "detect_market_anomalies",
        status,
        summary,
        data,
        ["z_score", "modified_z_score", "btc_divergence"],
        f"top {scan_limit} listings (verified stablecoins excluded)",
        [],
        collector,
        bound,
        notes,
        methodology_version=ANOMALY_METHODOLOGY_VERSION,
        methodology_parameters={
            "universe_policy_version": UNIVERSE_POLICY_VERSION,
            "population_scanned": len(rows),
            "population_eligible": len(eligible_rows),
            "population_accounted": (
                len(eligible_rows)
                + excluded_stables
                + excluded_tokenized_equities
                + excluded_leveraged_tokens
                + corrupt_excluded
            ),
            "benchmark_retained_in_population": 1 if btc is not None else 0,
            "eligibility_definition": (
                "scanned minus verified stablecoins, tokenized equities, leveraged tokens, "
                "and corrupt quotes. BTC stays in this population as the divergence benchmark, "
                "so population_eligible is one higher than scan_market_movers.universe_eligible "
                "when BTC is in the same listings page."
            ),
            "sample_size_ln_volume_to_mcap": valid_ratio_count,
            "sample_size_percent_change_24h": valid_change_count,
            "z_score_threshold": OUTLIER_Z,
            "modified_z_score_threshold": OUTLIER_MODIFIED_Z,
            "btc_divergence_threshold_pct": DEFAULT_OPPOSITE_DIVERGENCE_THRESHOLD_PCT,
            "btc_same_direction_tail_threshold_pct": DEFAULT_SAME_DIRECTION_TAIL_THRESHOLD_PCT,
            "excluded_stablecoins": excluded_stables,
            "excluded_tokenized_equities": excluded_tokenized_equities,
            "excluded_leveraged_tokens": excluded_leveraged_tokens,
            "excluded_corrupt_returns": corrupt_excluded,
            "unknown_classification_retained": unknown_class_count,
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "volume_mcap_outliers": _endpoint_provenance(
                collector,
                LISTINGS,
                available=valid_ratio_count >= MIN_ANOMALY_SAMPLE,
                unavailable_availability="INSUFFICIENT_SAMPLE",
                reason_code="SAMPLE_BELOW_MIN",
            ),
            "price_change_outliers": _endpoint_provenance(
                collector,
                LISTINGS,
                available=valid_change_count >= MIN_ANOMALY_SAMPLE,
                unavailable_availability="INSUFFICIENT_SAMPLE",
                reason_code="SAMPLE_BELOW_MIN",
            ),
            "btc_divergences": _endpoint_provenance(
                collector,
                LISTINGS,
                available=btc_change is not None,
                unavailable_availability="UNAVAILABLE_SOURCE",
                reason_code="BTC_24H_MISSING",
            ),
        },
        warnings=anom_warnings,
    )


async def analyze_market_regime(
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
    quote_currency: str = "USD",
) -> EvidenceEnvelope[MarketRegimeData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    global_payload, fear_payload, rows, hist_context = await asyncio.gather(
        collector.get(GLOBAL, {"convert": quote_currency}),
        collector.get(FEAR, {}),
        _listings_universe(collector, quote_currency, 50),
        _fetch_historical_context(collector, bound, quote_currency),
    )
    global_trends, fear_trends, trend_notes = hist_context
    metrics = global_quote(global_payload or {}, quote_currency)
    fg_value, _label = fear_greed(fear_payload or {})
    changes = [as_float(quote_of(row, quote_currency).get("percent_change_24h")) for row in rows]
    known_changes = [value for value in changes if value is not None]
    breadth = _breadth(changes)
    btc = _find_raw(rows, "BTC")
    btc_change = as_float(quote_of(btc, quote_currency).get("percent_change_24h")) if btc else None
    alt_changes = [
        as_float(quote_of(row, quote_currency).get("percent_change_24h"))
        for row in rows
        if str(row.get("symbol") or "").upper() != "BTC"
        and classify_stablecoin(_raw_tags(row)) != "verified_stablecoin"
    ]
    alt_known = [value for value in alt_changes if value is not None]
    outperforming = None
    if btc_change is not None and alt_known:
        outperforming = btc_change > float(pd.Series(alt_known).median())
    live_stale = any(
        record.meta.freshness != "FRESH"
        for record in collector.records
        if record.meta is not None and record.endpoint in {GLOBAL, FEAR, LISTINGS}
    )
    skew_hours = _historical_skew_hours(collector, live_endpoint=GLOBAL)
    hist_skewed = skew_hours is not None and skew_hours > DEFAULT_MAX_HISTORICAL_SKEW_HOURS
    non_stable_majors_7d = [
        val
        for row in rows
        if classify_stablecoin(_raw_tags(row)) != "verified_stablecoin"
        and (val := as_float(quote_of(row, quote_currency).get("percent_change_7d"))) is not None
    ][:10]
    stabilizing_7d_majors = sum(1 for val in non_stable_majors_7d if val > 0.0)
    assessment = classify_regime(
        total_mcap_change_24h_pct=metrics.get("total_market_cap_change_24h_pct"),
        btc_dominance_change_24h=metrics.get("btc_dominance_change_24h"),
        top50_breadth_positive_pct=breadth,
        fear_greed_value=fg_value,
        btc_outperforming_median_alt=outperforming,
        breadth_sample_size=len(known_changes),
        stale_inputs=live_stale,
        fear_greed_avg_7d=fear_trends.get("fear_greed_avg_7d"),
        fear_greed_avg_30d=fear_trends.get("fear_greed_avg_30d"),
        fear_greed_change_7d=fear_trends.get("fear_greed_change_7d"),
        total_mcap_change_7d_pct=global_trends.get("total_market_cap_change_7d_pct"),
        historical_context_skew_hours=skew_hours,
        stabilizing_7d_majors_count=stabilizing_7d_majors,
        majors_sample_count=len(non_stable_majors_7d),
    )
    data = MarketRegimeData(
        regime=assessment.regime,  # type: ignore[arg-type]
        total_mcap_change_24h_pct=metrics.get("total_market_cap_change_24h_pct"),
        total_market_cap_change_24h_pct=metrics.get("total_market_cap_change_24h_pct"),
        btc_dominance_change_24h=metrics.get("btc_dominance_change_24h"),
        btc_dominance_change_24h_pp=metrics.get("btc_dominance_change_24h"),
        btc_dominance_change_7d_pp=global_trends.get("btc_dominance_change_7d"),
        btc_dominance_change_30d_pp=global_trends.get("btc_dominance_change_30d"),
        top50_breadth_positive_pct=breadth,
        fear_greed_value=fg_value,
        btc_outperforming_median_alt=outperforming,
        total_market_cap_change_7d_pct=global_trends.get("total_market_cap_change_7d_pct"),
        total_market_cap_change_30d_pct=global_trends.get("total_market_cap_change_30d_pct"),
        btc_dominance_change_7d=global_trends.get("btc_dominance_change_7d"),
        btc_dominance_change_30d=global_trends.get("btc_dominance_change_30d"),
        fear_greed_avg_7d=fear_trends.get("fear_greed_avg_7d"),
        fear_greed_avg_30d=fear_trends.get("fear_greed_avg_30d"),
        fear_greed_change_7d=fear_trends.get("fear_greed_change_7d"),
        fear_greed_change_30d=fear_trends.get("fear_greed_change_30d"),
        signal_conflict=assessment.signal_conflict,
        confidence=assessment.confidence,  # type: ignore[arg-type]
        historical_context_skew_hours=skew_hours,
        dominant_signals=assessment.dominant_signals,
        conflicting_signals=assessment.conflicting_signals,
        rationale=assessment.rationale,
    )
    notes: list[str] = list(trend_notes)
    regime_warnings: list[str] = []
    if hist_skewed and skew_hours is not None:
        regime_warnings.append(
            f"HISTORICAL_MACRO_CACHE_SKEW: 7d/30d historical macro series lags live quotes by "
            f"{skew_hours:.1f}h (>{DEFAULT_MAX_HISTORICAL_SKEW_HOURS:.1f}h)."
        )
        notes.append(
            "Skewed 7d/30d macro series are reported for context and are excluded from "
            "signal_conflict. Live 7d returns on sampled majors can still conflict with "
            "the live 24h structure."
        )
    if assessment.signal_conflict:
        notes.append(
            "Market structure and sentiment signals conflict; treat regime classification "
            f"as {assessment.confidence or 'LOW'} confidence."
        )
    if data.regime is None:
        status = EvidenceStatus.INSUFFICIENT_DATA
        summary = "Regime inputs were incomplete."
    else:
        status = (
            EvidenceStatus.PARTIAL
            if any(record.error for record in collector.records)
            else EvidenceStatus.OK
        )
        summary = (
            f"{data.regime} (signal conflict; confidence {data.confidence})."
            if data.signal_conflict
            else f"{data.regime} (confidence {data.confidence})."
        )
    return await _envelope(
        "analyze_market_regime",
        status,
        summary,
        data,
        [
            "market_cap_change",
            "btc_dominance_change",
            "breadth",
            "fear_greed",
            "signal_conflict",
            "historical_trends_7d_30d",
        ],
        _historical_context_window(),
        [],
        collector,
        bound,
        notes,
        methodology_version=REGIME_RULES_VERSION,
        methodology_parameters={
            "quote_currency": quote_currency,
            "breadth_sample_size": len(known_changes),
            "stale_inputs": live_stale,
            "historical_context_ttl_seconds": HISTORICAL_TREND_TTL_SECONDS,
            "historical_context_skew_hours": skew_hours,
            "stabilizing_7d_majors_count": stabilizing_7d_majors,
            "majors_sample_count": len(non_stable_majors_7d),
            "median_alt_24h_excludes_verified_stablecoins": True,
            "thresholds": REGIME_THRESHOLDS,
        },
        request_parameters={"quote_currency": quote_currency},
        field_provenance={
            "macro_global": _endpoint_provenance(
                collector, GLOBAL, available=data.total_mcap_change_24h_pct is not None
            ),
            "fear_and_greed": _endpoint_provenance(
                collector, FEAR, available=data.fear_greed_value is not None
            ),
            "top50_breadth": _endpoint_provenance(
                collector, LISTINGS, available=data.top50_breadth_positive_pct is not None
            ),
            "historical_trends_7d_30d": (
                hist_prov.model_copy(
                    update={
                        "freshness": "STALE",
                        "reason_code": "HISTORICAL_MACRO_CACHE_SKEW",
                    }
                )
                if hist_skewed
                and (
                    hist_prov := _endpoint_provenance(
                        collector,
                        GLOBAL_HISTORICAL,
                        available=data.total_market_cap_change_7d_pct is not None,
                        unavailable_availability="UNAVAILABLE_TIER",
                        reason_code="CMC_HISTORICAL_GLOBAL_UNAVAILABLE",
                    )
                ).availability
                == "AVAILABLE"
                else _endpoint_provenance(
                    collector,
                    GLOBAL_HISTORICAL,
                    available=data.total_market_cap_change_7d_pct is not None,
                    unavailable_availability="UNAVAILABLE_TIER",
                    reason_code="CMC_HISTORICAL_GLOBAL_UNAVAILABLE",
                )
            ),
        },
        warnings=regime_warnings,
    )


async def analyze_sector_rotation(
    params: SectorRotationInput | None = None,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[SectorRotationData]:
    request = params or SectorRotationInput()
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    sectors = await bound.sectors.load()
    if request.sectors:
        sectors = [sector for sector in sectors if sector.slug in request.sectors]
    # Category membership does not need the listings page. Overlap those calls
    # with the benchmark listings fetch; tag fallback still waits for rows.
    category_tasks = [
        asyncio.create_task(
            _sector_category_members(sector, request.quote_currency, collector, bound)
        )
        for sector in sectors
    ]
    try:
        rows = await _listings_universe(collector, request.quote_currency, 200)
        listings_ts = _latest_source_timestamp(collector, LISTINGS)
        fetched_categories = await asyncio.gather(*category_tasks)
    except Exception:
        for task in category_tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*category_tasks, return_exceptions=True)
        raise
    market_volume = _sum_volume(rows, request.quote_currency)
    norm_quote = request.quote_currency.strip().upper() or "USD"
    usd_per_quote = await _resolve_usd_per_quote(collector, _find_raw(rows, "BTC"), norm_quote)
    benchmark_constituents = [
        _constituent(row, request.quote_currency)
        for row in rows
        if classify_stablecoin(_raw_tags(row)) != "verified_stablecoin"
    ]
    benchmark = market_median_benchmark(benchmark_constituents)
    snapshots: list[SectorSnapshot] = []
    notes: list[str] = []
    membership_counts: dict[str, int] = {}
    under_sampled: list[str] = []
    skewed_benchmark_sectors: list[str] = []
    zero_vol_filtered: list[str] = []
    outlier_filtered: list[str] = []
    rwa_requested = any(sector.slug == "rwa" for sector in sectors)
    sector_results = [
        fetched
        if fetched is not None
        else _sector_tag_fallback(sector, rows, request.quote_currency, listings_ts)
        for sector, fetched in zip(sectors, fetched_categories, strict=True)
    ]
    for sector, (constituents, member_keys, taxonomy_source, sector_ts) in zip(
        sectors, sector_results, strict=True
    ):
        for key in member_keys:
            membership_counts[key] = membership_counts.get(key, 0) + 1
        stats = aggregate_sector(
            constituents,
            market_volume_24h=market_volume,
            min_constituents=MIN_SECTOR_CONSTITUENTS,
            usd_per_quote=usd_per_quote,
        )
        if not stats.sample_sufficient:
            under_sampled.append(f"{sector.slug} (n={stats.constituent_count})")
        if stats.zero_volume_excluded > 0:
            zero_vol_filtered.append(f"{sector.slug} ({stats.zero_volume_excluded})")
        if stats.outlier_excluded > 0:
            outlier_filtered.append(f"{sector.slug} ({stats.outlier_excluded})")
        same_source = taxonomy_source == "listings_tag_fallback"
        if timestamps_aligned(
            sector_ts,
            listings_ts,
            same_source=same_source,
            max_skew_seconds=MAX_BENCHMARK_TIMESTAMP_SKEW_SECONDS,
        ):
            excess_24h = excess_return(stats.median_change_24h_pct, benchmark.median_change_24h_pct)
            excess_7d = excess_return(stats.median_change_7d_pct, benchmark.median_change_7d_pct)
        else:
            excess_24h = None
            excess_7d = None
            skewed_benchmark_sectors.append(sector.slug)
        rotation_signal = classify_rotation_signal(
            stats.median_change_24h_pct,
            stats.median_change_7d_pct,
            stats.breadth_positive_24h_pct,
            excess_24h=excess_24h,
            excess_7d=excess_7d,
            sample_sufficient=stats.sample_sufficient,
        )
        rotation_rule = rotation_decision_rule(
            stats.median_change_24h_pct,
            stats.median_change_7d_pct,
            stats.breadth_positive_24h_pct,
            excess_24h=excess_24h,
            excess_7d=excess_7d,
            sample_sufficient=stats.sample_sufficient,
        )
        snapshots.append(
            SectorSnapshot(
                sector_slug=sector.slug,  # type: ignore[arg-type]
                display_name=sector.display_name,
                constituent_count=stats.constituent_count,
                median_change_24h_pct=stats.median_change_24h_pct,
                median_change_7d_pct=stats.median_change_7d_pct,
                excess_change_24h_vs_market_pct=excess_24h,
                excess_change_7d_vs_market_pct=excess_7d,
                cap_weighted_change_24h_pct=stats.cap_weighted_change_24h_pct,
                cap_weighted_change_7d_pct=stats.cap_weighted_change_7d_pct,
                breadth_positive_24h_pct=stats.breadth_positive_24h_pct,
                total_volume_24h=stats.total_volume_24h,
                sector_volume_share_pct=stats.sector_volume_share_pct,
                rotation_signal=rotation_signal,  # type: ignore[arg-type]
                rotation_rule=rotation_rule,
                taxonomy_source=taxonomy_source,  # type: ignore[arg-type]
                sample_sufficient=stats.sample_sufficient,
            )
        )
    unique_count = len(membership_counts)
    overlap_count = sum(1 for count in membership_counts.values() if count > 1)
    if overlap_count > 0:
        notes.append(
            f"{overlap_count} of {unique_count} unique constituents appear in multiple sectors "
            "due to CoinMarketCap multi-tag overlap; sector volume shares are not "
            "mutually exclusive."
        )
    if skewed_benchmark_sectors:
        notes.append(
            "Sector excess returns vs market benchmark were set to null due to source "
            f"timestamp skew exceeding {int(MAX_BENCHMARK_TIMESTAMP_SKEW_SECONDS)}s or missing "
            f"source timestamps between /category and /listings/latest for: "
            f"{', '.join(skewed_benchmark_sectors)}."
        )
    if under_sampled:
        notes.append(
            f"Sectors below minimum sample size ({MIN_SECTOR_CONSTITUENTS} constituents) are "
            f"marked INSUFFICIENT_DATA rather than directional rotation: "
            f"{', '.join(under_sampled)}."
        )
    if zero_vol_filtered:
        notes.append(
            "Excluded zero-volume category constituents from cap-weighted sector returns to "
            "prevent untraded quote distortion: "
            f"{', '.join(zero_vol_filtered)}."
        )
    if outlier_filtered:
        notes.append(
            "Excluded extreme-return or illiquid large-cap category outliers from cap-weighted "
            "sector returns to prevent upstream CMC data corruption: "
            f"{', '.join(outlier_filtered)}."
        )
    rwa_universe: RwaUniverseContext | None = None
    if rwa_requested:
        notes.append(
            "CMC v5 RWA endpoints (/v5/real-world-assets/assets/list, /v5/real-world-assets/map) "
            "track underlying real-world assets keyed by rwa_id without crypto cmc_id, so crypto "
            "RWA protocol sector returns rely on sector_mappings/listings tags while underlying "
            "RWA universe context is returned separately in rwa_universe."
        )
        rwa_list_payload: dict[str, object] | None = None
        rwa_map_payload: dict[str, object] | None = None
        rwa_sources: list[str] = []

        async def _get_rwa_list() -> dict[str, object] | None:
            if not _capability_allows(bound, RWA_ASSETS_LIST, collector.override):
                notes.append(
                    f"{RWA_ASSETS_LIST} is outside the current CoinMarketCap plan; "
                    "underlying RWA tokenized quotes unavailable."
                )
                return None
            payload, err = await collector.get_optional(
                RWA_ASSETS_LIST,
                {"limit": 25},
                context_label="underlying RWA asset list",
            )
            if err:
                notes.append(err)
            return payload

        async def _get_rwa_map() -> dict[str, object] | None:
            if not _capability_allows(bound, RWA_MAP, collector.override):
                notes.append(
                    f"{RWA_MAP} is outside the current CoinMarketCap plan; "
                    "underlying RWA catalog map unavailable."
                )
                return None
            payload, err = await collector.get_optional(
                RWA_MAP,
                {"limit": 100},
                context_label="underlying RWA catalog map",
            )
            if err:
                notes.append(err)
            return payload

        rwa_list_payload, rwa_map_payload = await asyncio.gather(_get_rwa_list(), _get_rwa_map())
        if rwa_list_payload is not None:
            rwa_sources.append(RWA_ASSETS_LIST)
        if rwa_map_payload is not None:
            rwa_sources.append(RWA_MAP)
        if rwa_sources:
            parsed_rwa = parse_rwa_universe(
                rwa_list_payload,
                rwa_map_payload,
                request.quote_currency,
            )
            notes.extend(parsed_rwa.limitations)
            if parsed_rwa.sampled_rwa_assets > 0:
                rwa_universe = RwaUniverseContext(
                    total_rwa_assets=parsed_rwa.total_rwa_assets,
                    sampled_rwa_assets=parsed_rwa.sampled_rwa_assets,
                    asset_type_counts=parsed_rwa.asset_type_counts,
                    total_tokenized_market_cap=parsed_rwa.total_tokenized_market_cap,
                    total_tokenized_volume_24h=parsed_rwa.total_tokenized_volume_24h,
                    top_rwa_assets=[RwaAssetBrief(**item) for item in parsed_rwa.top_rwa_assets],
                    source_endpoints=rwa_sources,
                )
    used_snapshot_fallback = any(
        record.meta is not None and record.meta.data_mode == "VERIFIED_SNAPSHOT_FALLBACK"
        for record in collector.records
    )
    if used_snapshot_fallback:
        notes.append(
            "Sector rotation relied on verified snapshot fallback for one or more tier-restricted "
            "category endpoints; inspect evidence.freshness and source_timestamps."
        )
    if market_volume is not None:
        formatted_market_volume = (
            f"${market_volume:,.0f}"
            if norm_quote == "USD"
            else f"{market_volume:,.2f} {norm_quote}"
        )
        notes.append(
            "sector_volume_share_pct uses Top-200 listings aggregate 24h volume "
            f"({formatted_market_volume}, including stablecoins) as a cross-sector denominator, "
            "which can differ from get_market_overview.total_volume_24h because CoinMarketCap "
            "global metrics and listing quotes are different aggregates; overlapping multi-tag "
            "sectors are not mutually exclusive."
        )
    capped_sectors = [
        snap.sector_slug
        for snap in snapshots
        if snap.constituent_count >= 100 and snap.taxonomy_source == "cmc_category"
    ]
    if capped_sectors:
        notes.append(
            "constituent_count is capped at 100 by the CoinMarketCap category page. "
            "A count of 100 means the sector may be truncated, and the sample order is "
            "the order returned by that page. Capped sectors: " + ", ".join(capped_sectors) + "."
        )
    data = SectorRotationData(
        quote_currency=request.quote_currency,
        sectors=snapshots,
        unique_constituent_count=unique_count,
        overlapping_asset_count=overlap_count,
        rwa_universe=rwa_universe,
    )
    if not snapshots or all(item.constituent_count == 0 for item in snapshots):
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif (
        under_sampled
        or skewed_benchmark_sectors
        or outlier_filtered
        or used_snapshot_fallback
        or any(record.error for record in collector.records)
    ):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    return await _envelope(
        "analyze_sector_rotation",
        status,
        f"{len(snapshots)} sector snapshots ({unique_count} unique constituents).",
        data,
        [
            "median_change",
            "excess_change_vs_market",
            "cap_weighted_change",
            "breadth",
            "rotation_signal",
        ],
        "category endpoint or top 200 listings by tag",
        [],
        collector,
        bound,
        notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "min_constituents": MIN_SECTOR_CONSTITUENTS,
            "max_benchmark_timestamp_skew_seconds": MAX_BENCHMARK_TIMESTAMP_SKEW_SECONDS,
            "unique_constituent_count": unique_count,
            "overlapping_asset_count": overlap_count,
            "non_mutually_exclusive_shares": True,
            "sector_volume_share_denominator": "top_200_listings_sum_including_stablecoins",
            "sector_volume_share_market_volume": market_volume,
            "sector_signal_rules": SECTOR_SIGNAL_RULES,
            "cap_weight_outlier_rules": CAP_WEIGHT_OUTLIER_RULES,
        },
        request_parameters=request.model_dump(mode="json"),
        field_provenance={
            "listings_benchmark": _endpoint_provenance(
                collector, LISTINGS, available=benchmark.median_change_24h_pct is not None
            ),
            "rwa_universe_sample": _endpoint_provenance(
                collector,
                RWA_ASSETS_LIST,
                available=rwa_universe is not None,
                unavailable_availability="UNAVAILABLE_TIER"
                if rwa_requested
                else "NOT_APPLICABLE",
                reason_code="RWA_SUBSET_ONLY" if rwa_requested else "NOT_REQUESTED",
            ),
        },
    )


async def get_historical_performance(
    params: HistoricalPerformanceInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[HistoricalPerformanceData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    ids, notes = await _resolve(bound, collector, [params.symbol, "BTC"])
    asset_id = ids.get(params.symbol)
    btc_id = ids.get("BTC")
    norm_quote = params.quote_currency.strip().upper() or "USD"
    usd_params = (
        params
        if norm_quote == "USD"
        else params.model_copy(update={"quote_currency": "USD"})
    )
    if asset_id is not None and asset_id == btc_id:
        asset_points = await _history(collector, bound, asset_id, usd_params)
        btc_points = asset_points
    else:
        asset_points, btc_points = await asyncio.gather(
            _history(collector, bound, asset_id, usd_params),
            _history(collector, bound, btc_id, usd_params),
        )
    asset = utc_daily_close(asset_points)
    benchmark = utc_daily_close(btc_points)

    used_warehouse = False
    warehouse_source = DAILY_CLOSE_SOURCE
    warehouse_is_stored_ohlcv = False
    as_of_now = bound.now()
    as_of_utc_date = (
        as_of_now.astimezone(UTC).date() if as_of_now.tzinfo else as_of_now.date()
    )
    future_rows_excluded = 0
    if asset.empty and bound.daily_closes is not None and asset_id is not None:
        target_days = max(params.count, MIN_WAREHOUSE_DAYS)
        warehouse_rows: list[DailyCloseRow] = await bound.daily_closes.list_asset_closes(
            asset_id,
            limit=target_days + 10,
        )
        dedup_asset: dict[object, DailyCloseRow] = {}
        for row in warehouse_rows:
            if not (math.isfinite(row.close_price) and row.close_price > 0):
                continue
            if row.utc_date > as_of_utc_date:
                future_rows_excluded += 1
                continue
            dedup_asset[row.utc_date] = row
        valid_asset_rows = [dedup_asset[d] for d in sorted(dedup_asset)][-target_days:]  # type: ignore[type-var]
        if future_rows_excluded > 0:
            notes.append(
                f"Look-ahead guard excluded {future_rows_excluded} warehouse row(s) with "
                f"utc_date > {as_of_utc_date.isoformat()}."
            )
        if len(valid_asset_rows) >= MIN_WAREHOUSE_DAYS:
            used_warehouse = True
            warehouse_sources = {row.source for row in valid_asset_rows}
            warehouse_is_stored_ohlcv = warehouse_sources == {OHLCV_DAILY_CLOSE_SOURCE}
            warehouse_source = valid_asset_rows[-1].source or DAILY_CLOSE_SOURCE
            asset_points = [
                (
                    datetime(row.utc_date.year, row.utc_date.month, row.utc_date.day, tzinfo=UTC),
                    row.close_price,
                )
                for row in valid_asset_rows
            ]
            asset = utc_daily_close(asset_points)
            latest_obs = max(
                (
                    row.observed_at
                    or datetime(
                        row.utc_date.year,
                        row.utc_date.month,
                        row.utc_date.day,
                        tzinfo=UTC,
                    )
                    for row in valid_asset_rows
                ),
                default=bound.now(),
            )
            age = max(bound.now() - latest_obs, bound.now() - bound.now())
            collector.records.append(
                CallRecord(
                    endpoint="warehouse://daily_asset_closes",
                    payload={
                        "cmc_id": asset_id,
                        "days": len(valid_asset_rows),
                        "source": warehouse_source,
                    },
                    meta=FetchMeta(
                        data_mode="VERIFIED_SNAPSHOT_FALLBACK",
                        freshness=freshness_for_age(age),
                        cache_hit=False,
                        credit_cost=0,
                        source_timestamp=latest_obs,
                        retrieved_at=latest_obs,
                    ),
                )
            )
            if warehouse_is_stored_ohlcv:
                notes.append(
                    f"Historical performance computed from {len(valid_asset_rows)} daily closes "
                    "previously returned by CoinMarketCap /v5/cryptocurrency/ohlcv/historical "
                    f"and retained in daily_asset_closes (source={OHLCV_DAILY_CLOSE_SOURCE}). "
                    "This is stored official OHLCV, not a listings snapshot. "
                    "Volatility annualized with sqrt(365)."
                )
            else:
                notes.append(
                    f"Historical performance computed from daily_asset_closes warehouse "
                    f"({len(valid_asset_rows)} observed daily listings-snapshot reference closes, "
                    f"source={warehouse_source}); this is an observed snapshot/reference series, "
                    "not official CoinMarketCap OHLCV historical closes and not "
                    "survivorship-adjusted (duplicate or non-positive UTC closes "
                    "deduplicated/excluded). Volatility annualized with sqrt(365)."
                )
            if benchmark.empty and btc_id is not None:
                btc_rows = await bound.daily_closes.list_asset_closes(
                    btc_id,
                    limit=target_days + 10,
                )
                dedup_btc = {
                    row.utc_date: row
                    for row in btc_rows
                    if math.isfinite(row.close_price)
                    and row.close_price > 0
                    and row.utc_date <= as_of_utc_date
                }
                valid_btc_rows = [dedup_btc[d] for d in sorted(dedup_btc)][-target_days:]
                if len(valid_btc_rows) >= MIN_WAREHOUSE_DAYS:
                    btc_points = [
                        (
                            datetime(
                                row.utc_date.year,
                                row.utc_date.month,
                                row.utc_date.day,
                                tzinfo=UTC,
                            ),
                            row.close_price,
                        )
                        for row in valid_btc_rows
                    ]
                    benchmark = utc_daily_close(btc_points)
                else:
                    notes.append(
                        f"BTC benchmark in daily_asset_closes has {len(valid_btc_rows)} "
                        f"observed day(s) (< {MIN_WAREHOUSE_DAYS} required); beta_vs_btc and "
                        "correlation_vs_btc left null."
                    )
        elif valid_asset_rows:
            notes.append(
                f"daily_asset_closes warehouse currently holds {len(valid_asset_rows)} observed "
                f"day(s) for {params.symbol} (minimum {MIN_WAREHOUSE_DAYS} required); "
                "warehouse historical metrics withheld."
            )
        else:
            notes.append(
                f"daily_asset_closes warehouse has no usable closes for {params.symbol} "
                f"(minimum {MIN_WAREHOUSE_DAYS} required). Fallback mode does not imply "
                "a historical series is available."
            )
    elif asset.empty and bound.daily_closes is None and asset_id is not None:
        notes.append(
            "daily_asset_closes warehouse is not configured, so the declared fallback "
            "cannot return a historical series."
        )

    overlap = asset.index.intersection(benchmark.index) if not asset.empty else asset.index
    reported_quote = params.quote_currency
    if norm_quote == "BTC":
        if not asset.empty and not benchmark.empty:
            paired_btc_check = benchmark.reindex(overlap)
            valid_btc = paired_btc_check > 0
            if int(valid_btc.sum()) >= 2:
                overlap = valid_btc[valid_btc].index
                asset = asset.reindex(overlap) / benchmark.reindex(overlap)
                reported_quote = "BTC"
                notes.append(
                    "BTC-denominated historical returns, annualized volatility, and max drawdown "
                    "were derived on aligned UTC days using (asset_usd_close / btc_usd_close). "
                    "Beta and correlation compare asset/BTC returns against BTC/USD."
                )
            else:
                reported_quote = "USD"
                notes.append(
                    "BTC historical close series had fewer than 2 overlapping positive UTC days "
                    "to cross-rate into BTC; metrics remain reported in USD."
                )
        elif not asset.empty:
            reported_quote = "USD"
            notes.append(
                "BTC historical close series was unavailable to cross-rate into BTC; "
                "metrics remain reported in USD."
            )
    elif norm_quote not in {"USD", "USDT", "USDC"} and not asset.empty:
        reported_quote = "USD"
        notes.append(
            f"CoinMarketCap OHLCV and daily_asset_closes store USD closes only (no daily "
            f"{norm_quote}/USD FX close series is available); performance statistics remain "
            "reported in USD."
        )

    asset_log_returns = log_returns(asset)
    consecutive_return_obs = int(len(asset_log_returns))
    if len(asset) >= 2:
        skipped_gap_transitions = max(0, (len(asset) - 1) - consecutive_return_obs)
        if skipped_gap_transitions > 0:
            notes.append(
                f"{skipped_gap_transitions} non-consecutive calendar transition(s) (missing "
                "intermediate UTC days) were excluded from daily return/volatility estimation."
            )
    paired_asset = asset.reindex(overlap)
    paired_btc = benchmark.reindex(overlap)
    return_series = paired_asset if len(paired_asset) >= 2 else asset
    data = HistoricalPerformanceData(
        symbol=params.symbol,
        cmc_id=asset_id,
        quote_currency=reported_quote,
        overlap_days=int(len(overlap)),
        simple_return=_window_return(return_series, logarithmic=False),
        log_return=_window_return(return_series, logarithmic=True),
        annualized_volatility=annualized_volatility(asset_log_returns),
        max_drawdown=maximum_drawdown(asset),
        beta_vs_btc=beta(simple_returns(paired_asset), simple_returns(paired_btc)),
        correlation_vs_btc=pearson_correlation(
            simple_returns(paired_asset),
            simple_returns(paired_btc),
        ),
    )
    tier_blocked = any(
        record.error
        and OHLCV in record.endpoint
        and (
            record.error_category == "tier_restricted"
            or (record.error_category is None and "plan" in record.error.lower())
        )
        for record in collector.records
    )
    if asset_id is None:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif asset.empty:
        status = (
            EvidenceStatus.TIER_RESTRICTED if tier_blocked else EvidenceStatus.INSUFFICIENT_DATA
        )
    elif used_warehouse or data.annualized_volatility is None:
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    if used_warehouse and warehouse_is_stored_ohlcv:
        window = (
            f"{len(asset)} stored CoinMarketCap OHLCV daily closes "
            f"(daily_asset_closes; source={OHLCV_DAILY_CLOSE_SOURCE})"
        )
    elif used_warehouse:
        window = (
            f"{len(asset)} observed daily reference closes (daily_asset_closes warehouse; "
            f"source={warehouse_source}; not official CMC OHLCV)"
        )
    else:
        window = f"{params.count} daily closes"
    metrics = [
        "simple_return",
        "log_return",
        "annualized_volatility",
        "max_drawdown",
        "beta",
        "correlation",
    ]
    if used_warehouse:
        metrics.append(
            OHLCV_DAILY_CLOSE_SOURCE
            if warehouse_is_stored_ohlcv
            else "daily_asset_closes_observed_reference"
        )
    return await _envelope(
        "get_historical_performance",
        status,
        (
            f"{params.symbol} observed warehouse history over {len(asset)} daily closes "
            f"({data.overlap_days or 0} shared with BTC)."
            if used_warehouse
            else f"{params.symbol} history over {data.overlap_days or 0} shared days."
        ),
        data,
        metrics,
        window,
        [ids[params.symbol]] if params.symbol in ids else [],
        collector,
        bound,
        notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "min_observations": MIN_OBSERVATIONS,
            "used_warehouse_fallback": used_warehouse,
            "warehouse_observations": int(len(asset)) if used_warehouse else None,
            "consecutive_return_observations": consecutive_return_obs,
            "warehouse_as_of_utc_date": as_of_utc_date.isoformat(),
            "look_ahead_bias_guarded": True,
            "warehouse_annualization_basis": "sqrt(365)",
            "overlap_days": data.overlap_days,
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "asset_history": _endpoint_provenance(
                collector,
                "warehouse://daily_asset_closes" if used_warehouse else OHLCV,
                available=not asset.empty,
                unavailable_availability="INVALID_SYMBOL"
                if asset_id is None
                else ("UNAVAILABLE_TIER" if tier_blocked else "UNAVAILABLE_SOURCE"),
                reason_code=(
                    "SYMBOL_NOT_FOUND"
                    if asset_id is None
                    else ("CMC_OHLCV_TIER_RESTRICTED" if tier_blocked else "OHLCV_UNAVAILABLE")
                ),
            ),
            "btc_benchmark_history": _endpoint_provenance(
                collector,
                "warehouse://daily_asset_closes" if used_warehouse else OHLCV,
                available=not benchmark.empty,
                unavailable_availability=(
                    "UNAVAILABLE_TIER" if tier_blocked else "INSUFFICIENT_SAMPLE"
                ),
                reason_code=(
                    "CMC_OHLCV_TIER_RESTRICTED" if tier_blocked else "BTC_HISTORY_UNAVAILABLE"
                ),
            ),
        },
        agent_actions=(
            [
                AgentAction(
                    reason=(
                        "OHLCV history is unavailable and warehouse fallback did not "
                        "return a series. Use live multi-horizon momentum instead."
                    ),
                    suggested_tool="analyze_momentum",
                )
            ]
            if asset.empty and not used_warehouse
            else None
        ),
    )


async def analyze_derivatives(
    params: DerivativesAnalysisInput,
    override_cmc_key: str | None = None,
    deps: ServiceDeps | None = None,
) -> EvidenceEnvelope[DerivativesAnalysisData]:
    bound = _bound(deps)
    collector = Collector(bound.gateway, override_cmc_key, bound.capabilities)
    ids, notes = await _resolve(bound, collector, [params.symbol])
    cmc_id = ids.get(params.symbol)
    if cmc_id is None:
        return await _envelope(
            "analyze_derivatives",
            EvidenceStatus.INSUFFICIENT_DATA,
            f"{params.symbol} could not be resolved for derivatives analysis.",
            DerivativesAnalysisData(
                symbol=params.symbol,
                cmc_id=None,
                quote_currency=params.quote_currency,
                mode="spot_stress_proxy",
            ),
            ["funding_rate", "open_interest", "liquidations_24h"],
            "symbol resolution",
            [],
            collector,
            bound,
            notes,
        )

    async def _get_asset_derivatives() -> dict[str, object] | None:
        if cmc_id is not None and _capability_allows(bound, DERIVATIVES, collector.override):
            return await collector.get(
                DERIVATIVES,
                {"crypto_id": cmc_id, "limit": DERIVATIVES_PAIR_LIMIT},
            )
        return None

    async def _get_market_liquidations() -> dict[str, object] | None:
        if not _capability_allows(bound, LIQUIDATIONS, collector.override):
            notes.append(
                f"{LIQUIDATIONS} is outside the current CoinMarketCap plan; "
                "market-wide liquidation quotes left null."
            )
            return None
        payload, err = await collector.get_optional(
            LIQUIDATIONS,
            {},
            context_label="market-wide liquidations",
        )
        if err:
            notes.append(err)
        return payload

    async def _get_derivatives_venues() -> dict[str, object] | None:
        if not _capability_allows(bound, DERIVATIVES_EXCHANGES, collector.override):
            notes.append(
                f"{DERIVATIVES_EXCHANGES} is outside the current CoinMarketCap plan; "
                "derivatives venues context left null."
            )
            return None
        payload, err = await collector.get_optional(
            DERIVATIVES_EXCHANGES,
            {"limit": 100},
            context_label="derivatives exchanges",
        )
        if err:
            notes.append(err)
        return payload

    norm_quote = params.quote_currency.strip().upper() or "USD"

    async def _resolve_derivatives_usd_per_quote() -> float | None:
        if norm_quote in {"USD", "USDT", "USDC"}:
            return 1.0
        if norm_quote == "BTC":
            btc_usd_payload, _ = await collector.get_optional(
                QUOTES,
                {"id": "1", "convert": "USD"},
                ttl_seconds=300,
                context_label="BTC/USD conversion rate",
            )
            if isinstance(btc_usd_payload, dict):
                rows = keyed_assets(btc_usd_payload)
                if rows:
                    price = as_float(quote_of(rows[0], "USD").get("price"))
                    return price if price is not None and price > 0.0 else None
            return None
        btc_quote_payload, _ = await collector.get_optional(
            QUOTES,
            {"id": "1", "convert": norm_quote},
            ttl_seconds=300,
            context_label=f"BTC/{norm_quote} conversion rate",
        )
        btc_row: dict[str, object] | None = None
        if isinstance(btc_quote_payload, dict):
            rows = keyed_assets(btc_quote_payload)
            if rows:
                btc_row = rows[0]
        return await _resolve_usd_per_quote(collector, btc_row, norm_quote)

    derivative_payload, liquidations_payload, venues_payload, usd_per_quote = await asyncio.gather(
        _get_asset_derivatives(),
        _get_market_liquidations(),
        _get_derivatives_venues(),
        _resolve_derivatives_usd_per_quote(),
    )

    market_wide_liquidations: MarketWideLiquidationsContext | None = None
    if liquidations_payload is not None:
        parsed_liq = parse_market_wide_liquidations(
            liquidations_payload,
            params.quote_currency,
            usd_per_quote=usd_per_quote,
        )
        notes.extend(parsed_liq.limitations)
        if parsed_liq.has_data:
            market_wide_liquidations = MarketWideLiquidationsContext(
                quote_currency=parsed_liq.quote_currency,
                total_24h=parsed_liq.total_24h,
                long_24h=parsed_liq.long_24h,
                short_24h=parsed_liq.short_24h,
                total_1h=parsed_liq.total_1h,
                total_4h=parsed_liq.total_4h,
                last_updated=parsed_liq.last_updated,
            )

    derivatives_venues: DerivativesVenuesContext | None = None
    if venues_payload is not None:
        parsed_venues = parse_derivatives_exchanges(
            venues_payload,
            params.quote_currency,
            usd_per_quote=usd_per_quote,
        )
        notes.extend(parsed_venues.limitations)
        if parsed_venues.sampled_exchanges > 0:
            derivatives_venues = DerivativesVenuesContext(
                quote_currency=parsed_venues.quote_currency,
                total_exchanges=parsed_venues.total_exchanges,
                sampled_exchanges=parsed_venues.sampled_exchanges,
                total_open_interest=parsed_venues.total_open_interest,
                total_volume_24h=parsed_venues.total_volume_24h,
                venues=[DerivativeVenueBrief(**item) for item in parsed_venues.venues],
            )

    if derivative_payload is None:
        notes.append(
            "Derivatives endpoints are unavailable on this CoinMarketCap plan. "
            "Spot volume and realized volatility are the stress proxy."
        )
        assets, closes = await asyncio.gather(
            _quoted(collector, ids, params.quote_currency),
            _closes(collector, bound, cmc_id, params.quote_currency),
        )
        quote = quote_of(assets.get(params.symbol) or {}, params.quote_currency)
        data = DerivativesAnalysisData(
            symbol=params.symbol,
            cmc_id=cmc_id,
            quote_currency=params.quote_currency,
            mode="spot_stress_proxy",
            market_wide_liquidations=market_wide_liquidations,
            derivatives_venues=derivatives_venues,
            spot_volume_24h=as_float(quote.get("volume_24h")),
            annualized_volatility=annualized_volatility(log_returns(utc_daily_close(closes))),
        )
        proxy_metrics = ["spot_volume_24h", "annualized_volatility"]
        if market_wide_liquidations is not None:
            proxy_metrics.append("market_wide_liquidations")
        if derivatives_venues is not None:
            proxy_metrics.append("derivatives_venues")
        return await _envelope(
            "analyze_derivatives",
            EvidenceStatus.PARTIAL,
            f"{params.symbol} spot stress proxy.",
            data,
            proxy_metrics,
            "spot quote; daily history and market-wide derivatives context when available",
            [cmc_id] if cmc_id is not None else [],
            collector,
            bound,
            notes,
        )
    parsed = parse_derivatives_pairs(
        derivative_payload,
        params.quote_currency,
        expected_symbol=params.symbol,
        expected_cmc_id=cmc_id,
        usd_per_quote=usd_per_quote,
    )
    notes.extend(parsed.limitations)
    pair_models = [DerivativePairObservation(**obs) for obs in parsed.market_pairs]
    excluded_total = max(0, (parsed.sampled_pair_count or 0) - parsed.open_interest_pairs_included)

    venue_dts: list[datetime] = []
    if derivatives_venues is not None:
        for venue in derivatives_venues.venues:
            parsed_v_ts = _parse_time(venue.last_updated)
            if parsed_v_ts is not None:
                venue_dts.append(
                    parsed_v_ts.astimezone(UTC)
                    if parsed_v_ts.tzinfo is not None
                    else parsed_v_ts.replace(tzinfo=UTC)
                )
    if not venue_dts and (ep_v_ts := _latest_source_timestamp(collector, DERIVATIVES_EXCHANGES)):
        venue_dts.append(
            ep_v_ts.astimezone(UTC) if ep_v_ts.tzinfo is not None else ep_v_ts.replace(tzinfo=UTC)
        )
    venues_latest_dt = max(venue_dts) if venue_dts else None
    venues_timestamp_iso = venues_latest_dt.isoformat() if venues_latest_dt is not None else None
    pairs_latest_dt = _parse_time(parsed.latest_pair_timestamp)
    if pairs_latest_dt is not None and pairs_latest_dt.tzinfo is None:
        pairs_latest_dt = pairs_latest_dt.replace(tzinfo=UTC)
    venues_vs_pairs_skew_minutes: float | None = None
    if venues_latest_dt is not None and pairs_latest_dt is not None:
        venues_vs_pairs_skew_minutes = round(
            abs((venues_latest_dt - pairs_latest_dt).total_seconds()) / 60.0, 2
        )

    deriv_warnings = list(parsed.warnings)
    timestamp_warning_parts: list[str] = []
    if (
        parsed.pair_timestamp_spread_seconds is not None
        and parsed.pair_timestamp_spread_seconds
        > DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES * 60.0
    ):
        timestamp_warning_parts.append(
            f"Pair last_updated spread {parsed.pair_timestamp_spread_seconds:.0f}s "
            f"(>{DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES:.0f}m)."
        )
    if (
        venues_vs_pairs_skew_minutes is not None
        and venues_vs_pairs_skew_minutes > DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES
    ):
        skew_msg = (
            f"DERIVATIVES_VENUES_PAIRS_TIMESTAMP_SKEW: /v5/exchange/derivatives/list "
            f"({venues_timestamp_iso}) and derivatives market-pairs "
            f"({parsed.latest_pair_timestamp}) differ by {venues_vs_pairs_skew_minutes:.2f}m "
            f"(>{DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES:.0f}m threshold)."
        )
        deriv_warnings.append(skew_msg)
        notes.append(skew_msg)
        timestamp_warning_parts.append(skew_msg)
    timestamp_warning = " ".join(timestamp_warning_parts) if timestamp_warning_parts else None

    data = DerivativesAnalysisData(
        symbol=params.symbol,
        cmc_id=cmc_id,
        quote_currency=parsed.quote_currency,
        mode="derivatives",
        funding_rate=parsed.funding_rate,
        open_interest=parsed.open_interest,
        raw_source_open_interest=parsed.raw_source_open_interest,
        sampled_open_interest=parsed.open_interest,
        clean_open_interest=parsed.clean_open_interest,
        cmc_excluded_venue_open_interest=parsed.cmc_excluded_venue_open_interest,
        cmc_excluded_venue_oi_share_pct=parsed.cmc_excluded_venue_oi_share_pct,
        locally_excluded_open_interest=parsed.locally_excluded_open_interest,
        cmc_outlier_excluded_open_interest=parsed.cmc_outlier_excluded_open_interest,
        liquidations_24h=parsed.liquidations_24h,
        market_pair_count=parsed.market_pair_count,
        sampled_pair_count=parsed.sampled_pair_count,
        open_interest_pairs_included=parsed.open_interest_pairs_included,
        included_pair_count=parsed.open_interest_pairs_included,
        clean_oi_pair_count=parsed.clean_oi_pair_count,
        cmc_excluded_venue_pair_count=parsed.cmc_excluded_venue_pair_count,
        locally_excluded_pair_count=parsed.locally_excluded_pair_count,
        cmc_outlier_excluded_pair_count=parsed.cmc_outlier_excluded_pair_count,
        excluded_pair_count=excluded_total,
        outlier_pairs_excluded=parsed.outlier_pairs_excluded,
        sample_limit=DERIVATIVES_PAIR_LIMIT,
        sample_selection_method="cmc_v5_top_n_volume_ranked",
        earliest_pair_timestamp=parsed.earliest_pair_timestamp,
        latest_pair_timestamp=parsed.latest_pair_timestamp,
        pair_timestamp_spread_seconds=parsed.pair_timestamp_spread_seconds,
        venues_timestamp=venues_timestamp_iso,
        venues_vs_pairs_skew_minutes=venues_vs_pairs_skew_minutes,
        timestamp_warning=timestamp_warning,
        venue_count=parsed.venue_count,
        top1_venue_oi_share_pct=parsed.top1_venue_oi_share_pct,
        top3_venue_oi_share_pct=parsed.top3_venue_oi_share_pct,
        venue_hhi=parsed.venue_hhi,
        funding_observations_count=parsed.funding_observations_count,
        funding_missing_count=parsed.funding_missing_count,
        market_pairs=pair_models,
        market_wide_liquidations=market_wide_liquidations,
        derivatives_venues=derivatives_venues,
    )
    used_snapshot_fallback = any(
        record.meta is not None and record.meta.data_mode == "VERIFIED_SNAPSHOT_FALLBACK"
        for record in collector.records
    )
    if used_snapshot_fallback:
        notes.append(
            "Derivatives metrics were served from a verified snapshot fallback because the live "
            "derivatives endpoint was tier-restricted or unavailable; inspect evidence.freshness."
        )
    has_any_metric = any(
        value is not None
        for value in (data.funding_rate, data.open_interest, data.liquidations_24h)
    )
    if not has_any_metric and not pair_models:
        status = EvidenceStatus.INSUFFICIENT_DATA
    elif (
        used_snapshot_fallback
        or parsed.is_v5_nested
        or data.funding_rate is None
        or data.open_interest is None
        or data.liquidations_24h is None
        or (
            data.market_pair_count is not None
            and data.sampled_pair_count is not None
            and data.sampled_pair_count < data.market_pair_count
        )
    ):
        status = EvidenceStatus.PARTIAL
    else:
        status = EvidenceStatus.OK
    deriv_metrics = [
        "funding_rate",
        "open_interest",
        "liquidations_24h",
        "market_pair_count",
        "sampled_pair_count",
    ]
    if market_wide_liquidations is not None:
        deriv_metrics.append("market_wide_liquidations")
    if derivatives_venues is not None:
        deriv_metrics.append("derivatives_venues")
    return await _envelope(
        "analyze_derivatives",
        status,
        f"{params.symbol} derivatives context.",
        data,
        deriv_metrics,
        f"top {DERIVATIVES_PAIR_LIMIT} derivatives market pairs",
        [cmc_id] if cmc_id is not None else [],
        collector,
        bound,
        notes,
        methodology_version=METRICS_METHODOLOGY_VERSION,
        methodology_parameters={
            "pair_sample_limit": DERIVATIVES_PAIR_LIMIT,
            "sample_selection_method": "cmc_v5_top_n_volume_ranked",
            "market_pair_count": data.market_pair_count,
            "sampled_pair_count": data.sampled_pair_count,
            "open_interest_pairs_included": data.open_interest_pairs_included,
            "clean_oi_pair_count": data.clean_oi_pair_count,
            "cmc_excluded_venue_pair_count": data.cmc_excluded_venue_pair_count,
            "locally_excluded_pair_count": data.locally_excluded_pair_count,
            "outlier_pairs_excluded": data.outlier_pairs_excluded,
            "max_price_deviation_pct": DEFAULT_MAX_PRICE_DEVIATION_PCT,
            "max_index_basis_abs": DEFAULT_MAX_INDEX_BASIS_ABS,
            "max_comparability_skew_seconds": DEFAULT_MAX_COMPARABILITY_SKEW_SECONDS,
            "min_comparability_group_size": DEFAULT_MIN_COMPARABILITY_GROUP_SIZE,
            "max_timestamp_skew_minutes": DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES,
        },
        request_parameters=params.model_dump(mode="json"),
        field_provenance={
            "open_interest_sampled": _endpoint_provenance(
                collector,
                DERIVATIVES,
                available=data.open_interest is not None,
                unavailable_availability="INSUFFICIENT_SAMPLE",
                reason_code="NO_VALID_OI_PAIRS",
            ),
            "clean_open_interest": _endpoint_provenance(
                collector,
                DERIVATIVES,
                available=data.clean_open_interest is not None,
                unavailable_availability="INSUFFICIENT_SAMPLE",
                reason_code="NO_CLEAN_OI_PAIRS",
            ),
            "funding_rate_aggregate": _endpoint_provenance(
                collector,
                DERIVATIVES,
                available=data.funding_rate is not None,
                unavailable_availability="NOT_APPLICABLE",
                reason_code="NO_INCLUDED_FUNDING_OBSERVATIONS",
            ).model_copy(
                update={
                    "reason_code": (
                        "OI_WEIGHTED_REPORTED_INTERVAL_NOT_NORMALIZED"
                        if data.funding_rate is not None
                        else "NO_INCLUDED_FUNDING_OBSERVATIONS"
                    )
                }
            ),
            "asset_liquidations_24h": FieldProvenance(
                availability="UNAVAILABLE_SOURCE",
                reason_code="ASSET_LEVEL_LIQUIDATIONS_UNSUPPORTED_BY_CMC_V5",
                source="coinmarketcap",
                endpoint=LIQUIDATIONS,
            ),
            "market_wide_liquidations": _endpoint_provenance(
                collector,
                LIQUIDATIONS,
                available=market_wide_liquidations is not None,
                unavailable_availability="UNAVAILABLE_TIER",
                reason_code="MARKET_WIDE_LIQUIDATIONS_UNAVAILABLE",
            ),
            "derivatives_venues": _endpoint_provenance(
                collector,
                DERIVATIVES_EXCHANGES,
                available=derivatives_venues is not None,
                unavailable_availability="UNAVAILABLE_TIER",
                reason_code="DERIVATIVES_VENUES_UNAVAILABLE",
            ),
        },
        warnings=deriv_warnings,
    )


async def _resolve(
    deps: ServiceDeps,
    collector: Collector,
    symbols: list[str],
    *,
    unresolved_out: list[str] | None = None,
    ambiguous_out: dict[str, list[dict[str, object]]] | None = None,
) -> tuple[dict[str, int], list[str]]:
    resolution = await deps.assets.resolve(symbols)
    missing = [symbol for symbol in symbols if symbol not in resolution.ids]
    missing_set = set(missing)
    # Suppress generic "not found in market_assets" lines for symbols we are about to
    # disambiguate via /v1/cryptocurrency/map (internal-absent vs non-existent symbol).
    notes = [
        item
        for item in resolution.limitations
        if not any(item == f"{sym} was not found in market_assets" for sym in missing_set)
    ]
    if ambiguous_out is not None and resolution.ambiguous_symbols:
        ambiguous_out.update(resolution.ambiguous_symbols)
    still_unresolved: list[str] = []
    if missing:
        payload, record = await collector.get_with_record(MAP, {"symbol": ",".join(missing)})
        if record.error and record.error_category == "client_error":
            # CMC /v1/cryptocurrency/map returns HTTP 400 when a ticker symbol does not exist.
            # Translate user/domain lookup miss into a clean SYMBOL_NOT_FOUND note rather than
            # marking downstream state as an upstream service failure.
            record.error = None
            record.error_category = "symbol_not_found"
        extra = choose_ids(missing, map_rows(payload or {}))
        resolution.ids.update(extra.ids)
        for item in extra.limitations:
            if any(item == f"{sym} was not found in market_assets" for sym in missing_set):
                continue
            notes.append(item)
        for sym in missing:
            if sym in extra.ids:
                notes.append(
                    f"{sym} is not in internal market_assets; resolved via CoinMarketCap "
                    "/v1/cryptocurrency/map (ASSET_NOT_IN_INTERNAL_UNIVERSE)."
                )
            else:
                notes.append(
                    f"{sym}: SYMBOL_NOT_FOUND — not found in internal market_assets or "
                    "CoinMarketCap /v1/cryptocurrency/map."
                )
                still_unresolved.append(sym)
        if ambiguous_out is not None and extra.ambiguous_symbols:
            ambiguous_out.update(extra.ambiguous_symbols)
    if unresolved_out is not None:
        unresolved_out.extend(still_unresolved)
    return resolution.ids, notes


async def _quoted(
    collector: Collector,
    ids: dict[str, int],
    currency: str,
) -> dict[str, dict[str, object]]:
    if not ids:
        return {}
    ordered = sorted(set(ids.values()))
    id_to_symbols: dict[int, list[str]] = {}
    for sym, cid in ids.items():
        id_to_symbols.setdefault(cid, []).append(sym)
    payload = await collector.get(
        QUOTES,
        {"id": ",".join(str(item) for item in ordered), "convert": currency},
    )
    found: dict[str, dict[str, object]] = {}
    for asset in keyed_assets(payload or {}):
        raw_id = asset.get("id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id in id_to_symbols:
            for sym in id_to_symbols[raw_id]:
                found[sym] = asset
            continue
        symbol = str(asset.get("symbol") or "").upper()
        if symbol and symbol in ids:
            found[symbol] = asset
    return found


async def _closes(
    collector: Collector,
    deps: ServiceDeps,
    cmc_id: int | None,
    currency: str,
) -> list[tuple[datetime, float]]:
    if cmc_id is None or _plan_blocked(collector, deps, OHLCV):
        return []
    payload = await collector.get(OHLCV, _ohlcv_query(cmc_id, 30, "1d", currency))
    points = ohlcv_points(payload or {}, currency)
    if points and deps.daily_closes is not None:
        await retain_ohlcv_daily_closes(
            deps.daily_closes,
            cmc_id,
            points,
            retrieved_at=deps.now(),
        )
    return points


async def _history(
    collector: Collector,
    deps: ServiceDeps,
    cmc_id: int | None,
    params: HistoricalPerformanceInput,
) -> list[tuple[datetime, float]]:
    if cmc_id is None or _plan_blocked(collector, deps, OHLCV):
        return []
    payload = await collector.get(
        OHLCV,
        _ohlcv_query(cmc_id, params.count, params.interval, params.quote_currency),
    )
    points = ohlcv_points(payload or {}, params.quote_currency)
    if points and deps.daily_closes is not None:
        await retain_ohlcv_daily_closes(
            deps.daily_closes,
            cmc_id,
            points,
            retrieved_at=deps.now(),
        )
    return points


def _ohlcv_query(cmc_id: int, count: int, interval: str, currency: str) -> dict[str, object]:
    """Cryptocurrency candles by CMC id.

    `/v1/k-line/candles` is also on Basic, but it identifies a DEX token by
    `platform` and `address`, not by CMC id. This series uses
    `/v5/cryptocurrency/ohlcv/historical`: `interval` is `1d` for daily
    (both plans; Startup documents daily history from 2010). Intraday
    `1h`/`4h`/`15m` is requested only while the Startup plan is open,
    because that window is documented for Startup and not for Basic.
    `convert` is rejected; USD is `convert_id` 2781.
    """
    mapped = "1d" if interval in {"daily", "1d"} else interval
    if mapped in {"15m", "1h", "4h"} and not _startup_intraday_open():
        mapped = "1d"
    query: dict[str, object] = {"id": str(cmc_id), "count": count, "interval": mapped}
    if currency.strip().upper() == "USD":
        query["convert_id"] = USD_CONVERT_ID
    return query


def _startup_intraday_open() -> bool:
    from app.core.config import get_settings
    from app.services.tier_detection import get_tier_detector

    return (
        get_tier_detector().effective_profile() == "startup"
        and not get_settings().force_simulate_basic_tier
    )


def _member_key(row: dict[str, object]) -> str:
    raw_id = row.get("id")
    if isinstance(raw_id, int):
        return f"id:{raw_id}"
    return f"sym:{str(row.get('symbol') or '').upper()}"


def _latest_source_timestamp(collector: Collector, endpoint: str) -> datetime | None:
    for record in reversed(collector.records):
        if record.endpoint == endpoint and record.meta is not None:
            return record.meta.source_timestamp
    return None


async def _sector_category_members(
    sector: SectorDef,
    currency: str,
    collector: Collector,
    deps: ServiceDeps,
) -> tuple[list[Constituent], list[str], str, datetime | None] | None:
    if not sector.category_id or not _capability_allows(deps, CATEGORY, collector.override):
        return None
    payload, record = await collector.get_with_record(
        CATEGORY,
        {"id": sector.category_id, "limit": 100, "convert": currency},
    )
    cat_ts = record.meta.source_timestamp if record.meta is not None else None
    category_rows = listing_rows(payload or {})
    if not category_rows:
        data = (payload or {}).get("data")
        coins = data.get("coins") if isinstance(data, dict) else None
        if isinstance(coins, list):
            category_rows = [row for row in coins if isinstance(row, dict)]
    if not category_rows:
        return None
    deduped: list[Constituent] = []
    keys: list[str] = []
    seen: set[str] = set()
    for row in category_rows:
        key = _member_key(row)
        if key in seen:
            continue
        seen.add(key)
        keys.append(key)
        deduped.append(_constituent(row, currency))
    return deduped, keys, "cmc_category", cat_ts


def _sector_tag_fallback(
    sector: SectorDef,
    rows: list[dict[str, object]],
    currency: str,
    listings_ts: datetime | None,
) -> tuple[list[Constituent], list[str], str, datetime | None]:
    wanted = {tag.lower() for tag in sector.fallback_tags}
    matched: list[Constituent] = []
    keys: list[str] = []
    seen: set[str] = set()
    for row in rows:
        tags = {label.lower() for label in tag_labels(row.get("tags"))}
        if tags & wanted:
            key = _member_key(row)
            if key in seen:
                continue
            seen.add(key)
            keys.append(key)
            matched.append(_constituent(row, currency))
    return matched, keys, "listings_tag_fallback", listings_ts


async def _sector_members(
    sector: SectorDef,
    rows: list[dict[str, object]],
    currency: str,
    collector: Collector,
    deps: ServiceDeps,
    listings_ts: datetime | None,
) -> tuple[list[Constituent], list[str], str, datetime | None]:
    fetched = await _sector_category_members(sector, currency, collector, deps)
    if fetched is not None:
        return fetched
    return _sector_tag_fallback(sector, rows, currency, listings_ts)


def _plan_blocked(collector: Collector, deps: ServiceDeps, endpoint: str) -> bool:
    if _capability_allows(deps, endpoint, collector.override):
        return False
    message = _capability_block_reason(deps, endpoint, collector.override)
    collector.records.append(
        CallRecord(
            endpoint,
            error=message,
            error_category="tier_restricted",
            network_dispatched=False,
        )
    )
    return True


def _constituent(row: dict[str, object], currency: str) -> Constituent:
    quote = quote_of(row, currency)
    return Constituent(
        market_cap=as_float(quote.get("market_cap")),
        volume_24h=as_float(quote.get("volume_24h")),
        percent_change_24h=as_float(quote.get("percent_change_24h")),
        percent_change_7d=as_float(quote.get("percent_change_7d")),
    )


def _comparison(
    symbol: str,
    asset: dict[str, object],
    currency: str,
    series: pd.Series,
    btc_quote: dict[str, object],
) -> AssetComparison:
    quote = quote_of(asset, currency)
    change_24h = as_float(quote.get("percent_change_24h"))
    change_7d = as_float(quote.get("percent_change_7d"))
    change_30d = as_float(quote.get("percent_change_30d"))
    change_60d = as_float(quote.get("percent_change_60d"))
    mom_eval = evaluate_momentum_with_coverage(
        {
            "24h": change_24h,
            "7d": change_7d,
            "30d": change_30d,
            "60d": change_60d,
        }
    )
    return AssetComparison(
        cmc_id=asset.get("id") if isinstance(asset.get("id"), int) else None,
        symbol=symbol,
        name=_text(asset, "name"),
        price=as_float(quote.get("price")),
        market_cap=as_float(quote.get("market_cap")),
        volume_24h=as_float(quote.get("volume_24h")),
        volume_to_mcap=volume_to_mcap(
            as_float(quote.get("volume_24h")),
            as_float(quote.get("market_cap")),
        ),
        fdv_to_mcap_ratio=fdv_to_mcap_ratio(
            as_float(quote.get("fully_diluted_market_cap")),
            as_float(quote.get("market_cap")),
        ),
        circulating_supply_pct=circulating_supply_pct(
            as_float(asset.get("circulating_supply")),
            as_float(asset.get("max_supply")),
        ),
        circulating_vs_total_supply_pct=circulating_vs_total_supply_pct(
            as_float(asset.get("circulating_supply")),
            as_float(asset.get("total_supply")),
        ),
        percent_change_24h=change_24h,
        percent_change_7d=change_7d,
        percent_change_30d=change_30d,
        percent_change_60d=change_60d,
        rs_vs_btc_24h=relative_strength(
            change_24h,
            as_float(btc_quote.get("percent_change_24h")),
        ),
        rs_vs_btc_7d=relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        rs_vs_btc_30d=relative_strength(
            change_30d,
            as_float(btc_quote.get("percent_change_30d")),
        ),
        rs_vs_btc_7d_arithmetic_pp=relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        rs_vs_btc_7d_geometric_pct=geometric_relative_strength(
            change_7d,
            as_float(btc_quote.get("percent_change_7d")),
        ),
        composite_momentum_score=mom_eval.score,
        timeframes_available=mom_eval.timeframes_available,
        momentum_weight_coverage=mom_eval.weight_coverage,
        momentum_missing_timeframes=list(mom_eval.missing_timeframes),
        momentum_effective_weights=mom_eval.effective_weights,
        annualized_volatility=annualized_volatility(log_returns(series)),
        max_drawdown=maximum_drawdown(series),
    )


def _momentum_row(
    symbol: str,
    asset: dict[str, object] | None,
    currency: str,
    btc: dict[str, object],
) -> MomentumRow:
    quote = quote_of(asset or {}, currency)
    change_24h = as_float(quote.get("percent_change_24h"))
    change_7d = as_float(quote.get("percent_change_7d"))
    change_30d = as_float(quote.get("percent_change_30d"))
    change_60d = as_float(quote.get("percent_change_60d"))
    mom_eval = evaluate_momentum_with_coverage(
        {
            "24h": change_24h,
            "7d": change_7d,
            "30d": change_30d,
            "60d": change_60d,
        }
    )
    return MomentumRow(
        symbol=symbol,
        cmc_id=(asset or {}).get("id") if isinstance((asset or {}).get("id"), int) else None,
        percent_change_1h=as_float(quote.get("percent_change_1h")),
        percent_change_24h=change_24h,
        percent_change_7d=change_7d,
        percent_change_30d=change_30d,
        percent_change_60d=change_60d,
        percent_change_90d=as_float(quote.get("percent_change_90d")),
        rs_vs_btc_24h=relative_strength(
            change_24h,
            as_float(btc.get("percent_change_24h")),
        ),
        rs_vs_btc_7d=relative_strength(change_7d, as_float(btc.get("percent_change_7d"))),
        rs_vs_btc_30d=relative_strength(change_30d, as_float(btc.get("percent_change_30d"))),
        rs_vs_btc_7d_arithmetic_pp=relative_strength(
            change_7d, as_float(btc.get("percent_change_7d"))
        ),
        rs_vs_btc_7d_geometric_pct=geometric_relative_strength(
            change_7d, as_float(btc.get("percent_change_7d"))
        ),
        composite_momentum_score=mom_eval.score,
        timeframes_available=mom_eval.timeframes_available,
        momentum_weight_coverage=mom_eval.weight_coverage,
        momentum_missing_timeframes=list(mom_eval.missing_timeframes),
        momentum_effective_weights=mom_eval.effective_weights,
        acceleration_7d_vs_30d=relative_strength(change_7d, change_30d),
        daily_rate_spread_7d_vs_30d_pct=daily_rate_spread_7d_vs_30d(change_7d, change_30d),
        compound_daily_rate_spread_7d_vs_30d_pct=compound_daily_rate_spread_7d_vs_30d(
            change_7d, change_30d
        ),
    )


async def _resolve_usd_per_quote(
    collector: Collector,
    btc_row: dict[str, object] | None,
    quote_currency: str,
) -> float | None:
    """Resolve USD value of one unit of ``quote_currency`` without failing the main workflow."""
    norm_quote = quote_currency.strip().upper() or "USD"
    if norm_quote in {"USD", "USDT", "USDC"}:
        return 1.0
    if btc_row is None:
        return None
    btc_price_in_quote = as_float(quote_of(btc_row, norm_quote).get("price"))
    btc_usd_price = as_float(quote_of(btc_row, "USD").get("price"))
    if btc_usd_price is None and btc_price_in_quote and btc_price_in_quote > 0.0:
        btc_usd_payload, _rate_note = await collector.get_optional(
            QUOTES,
            {"id": "1", "convert": "USD"},
            ttl_seconds=300,
            context_label="BTC/USD rate",
        )
        if isinstance(btc_usd_payload, dict):
            btc_usd_rows = keyed_assets(btc_usd_payload)
            if btc_usd_rows:
                btc_usd_price = as_float(quote_of(btc_usd_rows[0], "USD").get("price"))
    if (
        btc_usd_price is not None
        and btc_usd_price > 0.0
        and btc_price_in_quote is not None
        and btc_price_in_quote > 0.0
    ):
        return btc_usd_price / btc_price_in_quote
    return None


def _classify_row_market_quality(
    row: dict[str, object],
    quote_currency: str,
    *,
    usd_per_quote: float | None = None,
) -> tuple[MarketQualityClass, bool]:
    quote = quote_of(row, quote_currency)
    vol = as_float(quote.get("volume_24h"))
    mcap = as_float(quote.get("market_cap"))
    v_mcap = volume_to_mcap(vol, mcap)
    if vol is None:
        return "UNKNOWN_LIQUIDITY", True
    norm_quote = quote_currency.strip().upper() or "USD"
    usd_quote = quote_of(row, "USD") if norm_quote not in {"USD", "USDT", "USDC"} else quote
    usd_vol = as_float(usd_quote.get("volume_24h"))
    if usd_vol is not None:
        vol_floor_hit = usd_vol < DEFAULT_MIN_TRUSTED_VOLUME_24H_USD
    elif norm_quote in {"USD", "USDT", "USDC"}:
        vol_floor_hit = vol < DEFAULT_MIN_TRUSTED_VOLUME_24H_USD
    elif usd_per_quote is not None and usd_per_quote > 0.0:
        vol_floor_hit = (vol * usd_per_quote) < DEFAULT_MIN_TRUSTED_VOLUME_24H_USD
    else:
        vol_floor_hit = False
    if vol_floor_hit or (
        v_mcap is not None and v_mcap < DEFAULT_MIN_TRUSTED_VOL_TO_MCAP
    ):
        return "LOW_LIQUIDITY_THIN_BOOK", True
    return "TRUSTED_LIQUIDITY", False


def _statistical_classification(
    metric: str,
    direction: str | None,
    value: float | None,
) -> str:
    if metric == "ln_volume_to_mcap":
        if direction == "HIGH_VOLUME_TO_MCAP":
            return "STATISTICAL_HIGH_TURNOVER_TAIL"
        if direction == "LOW_VOLUME_ILLIQUIDITY":
            return "STATISTICAL_LOW_TURNOVER_TAIL"
        return "STATISTICAL_TURNOVER_OUTLIER"
    if value is not None:
        return (
            "STATISTICAL_EXTREME_POSITIVE_RETURN"
            if value > 0
            else "STATISTICAL_EXTREME_NEGATIVE_RETURN"
        )
    return "STATISTICAL_OUTLIER"


def _outlier_hits(
    rows: list[dict[str, object]],
    values: list[float | None],
    metric: str,
    *,
    quote_currency: str = "USD",
    usd_per_quote: float | None = None,
) -> list[AnomalyHit]:
    z_scores = standard_zscores(values)
    robust = modified_zscores(values)
    hits: list[AnomalyHit] = []
    for row, value, z_score, modified in zip(rows, values, z_scores, robust, strict=True):
        extreme = (z_score is not None and abs(z_score) >= OUTLIER_Z) or (
            modified is not None and abs(modified) >= OUTLIER_MODIFIED_Z
        )
        if not extreme:
            continue
        direction = (
            classify_volume_anomaly_direction(z_score, modified)
            if metric == "ln_volume_to_mcap"
            else None
        )
        mq, liq_flag = _classify_row_market_quality(
            row, quote_currency, usd_per_quote=usd_per_quote
        )
        hits.append(
            AnomalyHit(
                symbol=str(row.get("symbol") or ""),
                cmc_id=row.get("id") if isinstance(row.get("id"), int) else None,
                metric=metric,
                value=value,
                z_score=z_score,
                modified_z_score=modified,
                direction=direction,
                statistical_classification=_statistical_classification(metric, direction, value),
                market_quality=mq,
                liquidity_flagged=liq_flag,
            )
        )
    return hits


def _brief(row: dict[str, object], currency: str) -> QuoteBrief:
    quote = quote_of(row, currency)
    return QuoteBrief(
        cmc_id=row.get("id") if isinstance(row.get("id"), int) else None,
        symbol=str(row.get("symbol") or ""),
        name=_text(row, "name"),
        price=as_float(quote.get("price")),
        market_cap=as_float(quote.get("market_cap")),
        volume_24h=as_float(quote.get("volume_24h")),
        percent_change_24h=as_float(quote.get("percent_change_24h")),
    )


def _is_corrupt_listing_quote(
    row: dict[str, object],
    currency: str,
    *,
    allow_zero_volume: bool = False,
) -> bool:
    """Filter untraded zero-volume listings and implausible CMC upstream return spikes."""
    quote = quote_of(row, currency)
    volume_24h = as_float(quote.get("volume_24h"))
    market_cap = as_float(quote.get("market_cap"))
    change_24h = as_float(quote.get("percent_change_24h"))
    change_7d = as_float(quote.get("percent_change_7d"))
    change_30d = as_float(quote.get("percent_change_30d"))
    change_60d = as_float(quote.get("percent_change_60d"))
    if not allow_zero_volume and volume_24h is not None and volume_24h <= 0.0:
        return True
    if change_24h is not None and abs(change_24h) > 5000.0:
        return True
    if not allow_zero_volume:
        if change_7d is not None and abs(change_7d) > 20000.0:
            return True
        if change_30d is not None and abs(change_30d) > 20000.0:
            return True
        if change_60d is not None and abs(change_60d) > 50000.0:
            return True
        if (
            market_cap is not None
            and market_cap >= 1_000_000.0
            and volume_24h is not None
            and volume_24h < 1_000.0
            and (
                (change_24h is not None and abs(change_24h) > 100.0)
                or (change_7d is not None and abs(change_7d) > 1000.0)
                or (change_30d is not None and abs(change_30d) > 1000.0)
            )
        ):
            return True
    return False


def _universe(row: dict[str, object], currency: str) -> UniverseAsset:
    quote = quote_of(row, currency)
    return UniverseAsset(
        symbol=str(row.get("symbol") or ""),
        cmc_id=row.get("id") if isinstance(row.get("id"), int) else None,
        name=_text(row, "name"),
        market_cap=as_float(quote.get("market_cap")),
        volume_24h=as_float(quote.get("volume_24h")),
        percent_change_24h=as_float(quote.get("percent_change_24h")),
        percent_change_7d=as_float(quote.get("percent_change_7d")),
        percent_change_30d=as_float(quote.get("percent_change_30d")),
        percent_change_60d=as_float(quote.get("percent_change_60d")),
    )


def _breadth(changes: list[float | None]) -> float | None:
    known = [value for value in changes if value is not None]
    if not known:
        return None
    return 100.0 * sum(1 for value in known if value > 0) / len(known)


def _find(rows: list[QuoteBrief], symbol: str) -> QuoteBrief | None:
    return next((row for row in rows if row.symbol == symbol), None)


def _find_raw(rows: list[dict[str, object]], symbol: str) -> dict[str, object] | None:
    return next((row for row in rows if row.get("symbol") == symbol), None)


def _text(row: dict[str, object] | None, key: str) -> str | None:
    if row is None:
        return None
    value = row.get(key)
    return value if isinstance(value, str) else None


def _raw_tags(row: dict[str, object]) -> list[str] | None:
    tags = row.get("tags")
    if not isinstance(tags, list):
        return None
    return tag_labels(tags)


def _tags(payload: dict[str, object], cmc_id: int | None) -> list[str]:
    for asset in keyed_assets(payload):
        if cmc_id is not None and asset.get("id") not in {cmc_id, str(cmc_id)}:
            continue
        tags = asset.get("tags")
        if isinstance(tags, list):
            return tag_labels(tags)
    return []


def _sum_volume(rows: list[dict[str, object]], currency: str) -> float | None:
    values = [as_float(quote_of(row, currency).get("volume_24h")) for row in rows]
    known = [value for value in values if value is not None]
    if not known:
        return None
    return float(sum(known))


def _window_return(prices: pd.Series, *, logarithmic: bool) -> float | None:
    clean = prices.dropna()
    if len(clean) < 2 or float(clean.iloc[0]) <= 0 or float(clean.iloc[-1]) <= 0:
        return None
    ratio = float(clean.iloc[-1]) / float(clean.iloc[0])
    if logarithmic:
        import math

        return math.log(ratio)
    return ratio - 1


_PERSISTED_HIDDEN_GEM_TOOLS = frozenset(
    {
        "list_hidden_gem_candidates",
        "get_hidden_gem_detail",
        "get_hidden_gem_quality_stats",
    }
)
_CAPABILITY_TOOLS = (
    "get_market_overview",
    "analyze_market_regime",
    "scan_market_movers",
    "detect_market_anomalies",
    "compare_assets",
    "analyze_asset",
    "analyze_momentum",
    "analyze_sector_rotation",
    "get_historical_performance",
    "analyze_derivatives",
    "get_capabilities",
    "list_hidden_gem_candidates",
    "get_hidden_gem_detail",
    "get_hidden_gem_quality_stats",
)
_EXPENSIVE_CAPABILITY_TOOLS = frozenset(
    {"analyze_derivatives", "analyze_sector_rotation", "get_historical_performance"}
)


async def get_capabilities(deps: ServiceDeps | None = None) -> EvidenceEnvelope[CapabilitiesData]:
    """Report the active profile and tool modes without calling CoinMarketCap."""
    bound = _bound(deps)
    from app.services.budget import get_budget_controller

    snap = await get_budget_controller().snapshot()
    tools: list[ToolAvailability] = []
    for name in _CAPABILITY_TOOLS:
        if name == "get_capabilities":
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="full",
                    execution_kind="internal_snapshot",
                    requires_scoped_user=False,
                    reason=(
                        "Reads the in-process capability and budget snapshot "
                        "(0 CoinMarketCap credits)."
                    ),
                )
            )
            continue
        if name in _PERSISTED_HIDDEN_GEM_TOOLS:
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="full",
                    execution_kind="persisted_user_read_only",
                    requires_scoped_user=True,
                    reason=(
                        "Reads persisted user-scoped Hidden Gem scan/outcome records "
                        "(0 CoinMarketCap credits; requires authenticated user-scoped key; "
                        "does not trigger a live CoinMarketCap scan)."
                    ),
                )
            )
            continue
        if snap.ledger_status != "ok" or snap.state == "CUTOFF":
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="fallback",
                    execution_kind="live_cmc_analytics",
                    reason="Server-key budget is cutoff or the credit ledger is unavailable.",
                )
            )
        elif snap.state == "EMERGENCY":
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="fallback",
                    execution_kind="live_cmc_analytics",
                    reason="Emergency budget keeps live misses on the core warmer only.",
                )
            )
        elif snap.state == "CONSERVATION" and name in _EXPENSIVE_CAPABILITY_TOOLS:
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="fallback",
                    execution_kind="live_cmc_analytics",
                    reason="Conservation budget keeps this tool on warm cache or a snapshot.",
                )
            )
        elif name == "get_historical_performance" and not _capability_allows(bound, OHLCV, None):
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="fallback",
                    execution_kind="live_cmc_analytics",
                    reason=(
                        "Historical OHLCV is unavailable on the active CoinMarketCap plan "
                        "without caller BYOK. The tool tries daily_asset_closes and returns "
                        "TIER_RESTRICTED with null metrics when that warehouse has fewer than "
                        f"{MIN_WAREHOUSE_DAYS} closes. Fallback does not guarantee a series."
                    ),
                )
            )
        elif name in {"analyze_asset", "compare_assets"} and not _capability_allows(
            bound, OHLCV, None
        ):
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="full",
                    execution_kind="live_cmc_analytics",
                    reason=(
                        "Primary quote and momentum path enabled ('full'); optional 365d "
                        "OHLCV risk sub-fields remain null without caller BYOK."
                    ),
                )
            )
        else:
            tools.append(
                ToolAvailability(
                    name=name,
                    mode="full",
                    execution_kind="live_cmc_analytics",
                )
            )
    data_mode = "VERIFIED_SNAPSHOT_FALLBACK" if snap.state == "CUTOFF" else "CACHED"
    data = CapabilitiesData(
        quota_profile=snap.quota_profile,
        budget_state=snap.state,
        utilization_pct=snap.utilization_pct,
        ledger_status=snap.ledger_status,
        data_mode=data_mode,
        tools=tools,
    )
    evidence_id = new_evidence_id()
    limitations = [
        "This response reads the in-process budget snapshot and does not call CoinMarketCap.",
        "Mode 'full' indicates the tool execution path is active; optional tier-restricted "
        "sub-fields stay null when a live request is denied. Basic and Startup may call "
        "current OHLCV, k-line, and price-performance endpoints.",
    ]
    try:
        await bound.evidence.persist(
            EvidenceDraft(
                evidence_id=evidence_id,
                tool_name="get_capabilities",
                asset_cmc_ids=[],
                endpoints_called=[],
                data_mode=data_mode,
                freshness="FRESH",
                credit_cost=0,
                engine_version=get_settings().engine_version,
                methodology={
                    "version": "capabilities_snapshot_v1",
                    "metrics": ["budget_state", "tool_mode"],
                    "observation_window": "current",
                    "annualization_basis": "365d",
                    "parameters": {
                        "snapshot_scope": "system_capability_only",
                        "is_market_data": False,
                        "utilization_pct_scale": "percent_0_to_100",
                        "annualization_applied": False,
                    },
                },
                limitations=limitations,
                raw_excerpt={},
            )
        )
    except Exception as exc:
        limitations.append(f"Evidence record could not be stored ({exc.__class__.__name__}).")
    return EvidenceEnvelope(
        tool="get_capabilities",
        engine_version=get_settings().engine_version,
        status=EvidenceStatus.OK,
        summary="Capability and budget mode without a CoinMarketCap call.",
        data=data,
        methodology=MethodologyMeta(
            version="capabilities_snapshot_v1",
            metrics=["budget_state", "tool_mode"],
            observation_window="current",
            annualization_basis="365d",
            parameters={
                "snapshot_scope": "system_capability_only",
                "is_market_data": False,
                "utilization_pct_scale": "percent_0_to_100",
                "annualization_applied": False,
            },
        ),
        evidence=EvidenceMeta(
            evidence_id=evidence_id,
            data_mode=data_mode,  # type: ignore[arg-type]
            freshness="FRESH",
            retrieved_at_utc=bound.now(),
            source_timestamps={"budget_snapshot": bound.now()},
            cmc_endpoints_called=[],
            cmc_credit_cost=0,
            cache_hit=True,
        ),
        limitations=limitations,
        agent_actions=(
            [
                AgentAction(
                    reason="Use a snapshot-backed overview when a tool is in fallback mode.",
                    suggested_tool="get_market_overview",
                )
            ]
            if any(tool.mode == "fallback" for tool in tools)
            else []
        ),
    )


def _status(collector: Collector, required_present: bool) -> EvidenceStatus:
    if any(record.error for record in collector.records):
        return EvidenceStatus.PARTIAL if required_present else EvidenceStatus.INSUFFICIENT_DATA
    return EvidenceStatus.OK if required_present else EvidenceStatus.INSUFFICIENT_DATA


def _endpoint_provenance(
    collector: Collector,
    endpoint: str,
    *,
    available: bool,
    unavailable_availability: FieldAvailability = "UNAVAILABLE_SOURCE",
    reason_code: str | None = None,
    source: str = "coinmarketcap",
) -> FieldProvenance:
    record = next(
        (rec for rec in reversed(collector.records) if rec.endpoint == endpoint),
        None,
    )
    meta = record.meta if record is not None else None
    availability: FieldAvailability = "AVAILABLE" if available else unavailable_availability
    if not available and reason_code is None and record is not None and record.error_category:
        reason_code = record.error_category.upper()
    return FieldProvenance(
        availability=availability,
        reason_code=reason_code if not available else None,
        source=source,
        endpoint=endpoint,
        source_timestamp=meta.source_timestamp if meta is not None else None,
        retrieved_at=meta.retrieved_at if meta is not None else None,
        data_mode=(DataMode(meta.data_mode) if meta is not None else DataMode.UNAVAILABLE),
        freshness=(Freshness(meta.freshness) if meta is not None else Freshness.STALE),
    )


def _bounded_pct(
    value: float | None,
    notes: list[str],
    field_name: str,
    *,
    min_val: float = 0.0,
    max_val: float = 100.0,
) -> float | None:
    if value is None:
        return None
    if value < min_val or value > max_val:
        notes.append(
            f"{field_name} ({value:.4g}) fell outside valid range [{min_val:g}, {max_val:g}] "
            "and was nulled rather than reported with an impossible percentage."
        )
        return None
    return value


def _non_negative(
    value: float | None,
    notes: list[str],
    field_name: str,
) -> float | None:
    if value is None:
        return None
    if value < 0.0:
        notes.append(
            f"{field_name} ({value:.4g}) was negative and nulled for data integrity."
        )
        return None
    return value


async def _envelope(
    tool: str,
    status: EvidenceStatus,
    summary: str,
    data: object,
    metrics: list[str],
    window: str,
    asset_ids: list[int],
    collector: Collector,
    deps: ServiceDeps,
    notes: list[str] | None = None,
    *,
    methodology_version: str | None = METRICS_METHODOLOGY_VERSION,
    methodology_parameters: dict[str, object] | None = None,
    request_parameters: dict[str, object] | None = None,
    field_provenance: dict[str, FieldProvenance] | None = None,
    warnings: list[str] | None = None,
    freshness_override: Freshness | None = None,
    agent_actions: list[AgentAction] | None = None,
) -> EvidenceEnvelope:
    summary_calls = summarize_calls(collector.records, deps.now())
    limitations = dedupe_limitations([*summary_calls.limitations, *(notes or [])])
    clean_warnings = dedupe_limitations(warnings or [])
    evidence_id = new_evidence_id()
    freshness_value = (
        freshness_override if freshness_override is not None else summary_calls.freshness
    )
    methodology: dict[str, object] = {
        "metrics": metrics,
        "observation_window": window,
        "annualization_basis": "365d",
        "response_status": status.value,
        "cmc_endpoints_skipped": summary_calls.endpoints_skipped,
        "data_source_endpoints": summary_calls.data_source_endpoints,
    }
    if methodology_version is not None:
        methodology["version"] = methodology_version
    if methodology_parameters is not None:
        methodology["parameters"] = methodology_parameters
    if request_parameters is not None:
        methodology["request_parameters"] = request_parameters
    draft = EvidenceDraft(
        evidence_id=evidence_id,
        tool_name=tool,
        asset_cmc_ids=asset_ids,
        endpoints_called=summary_calls.endpoints,
        data_mode=summary_calls.data_mode,
        freshness=(
            freshness_value.value if isinstance(freshness_value, Freshness) else freshness_value
        ),
        credit_cost=summary_calls.credit_cost,
        engine_version=get_settings().engine_version,
        methodology=methodology,
        limitations=limitations,
        raw_excerpt=raw_excerpt(collector.records),
    )
    try:
        await deps.evidence.persist(draft)
    except Exception as exc:
        limitations = dedupe_limitations(
            [*limitations, f"Evidence record could not be stored ({exc.__class__.__name__})."]
        )
    return EvidenceEnvelope(
        tool=tool,
        engine_version=get_settings().engine_version,
        status=status,
        summary=summary,
        data=data,
        methodology=MethodologyMeta(
            version=methodology_version,
            metrics=metrics,
            observation_window=window,
            annualization_basis="365d",
            parameters=methodology_parameters,
        ),
        evidence=EvidenceMeta(
            evidence_id=evidence_id,
            data_mode=summary_calls.data_mode,  # type: ignore[arg-type]
            freshness=freshness_value,  # type: ignore[arg-type]
            retrieved_at_utc=summary_calls.retrieved_at,
            source_timestamps=summary_calls.source_timestamps,
            cmc_endpoints_called=summary_calls.endpoints,
            cmc_endpoints_skipped=summary_calls.endpoints_skipped,
            data_source_endpoints=summary_calls.data_source_endpoints,
            cmc_credit_cost=summary_calls.credit_cost,
            cache_hit=summary_calls.cache_hit,
        ),
        field_provenance=field_provenance,
        limitations=limitations,
        warnings=clean_warnings,
        agent_actions=agent_actions or [],
    )
