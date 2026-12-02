"""Permanent offline regression benchmark suite for the 20 Nov-29 blind/multi-agent audit cases."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import pytest
from tests.test_services import (
    BTC,
    NOW,
    STATUS,
    Book,
    Scripted,
    coin,
    common_handlers,
    envelope_deps,
)

from app.adapters.cmc_client import FetchMeta
from app.adapters.normalizer import parse_derivatives_pairs
from app.mcp.server import mcp
from app.quant.anomalies import classify_btc_divergence
from app.quant.hidden_gems import normalize_factor_weights
from app.quant.metrics import (
    annualized_volatility,
    circulating_supply_pct,
    circulating_vs_total_supply_pct,
    compound_daily_rate_spread_7d_vs_30d,
    geometric_relative_strength,
    log_returns,
    sigmoid_momentum_score,
    utc_daily_close,
)
from app.quant.regime import classify_regime
from app.quant.screening import DEFAULT_EXCLUDED_MOVER_CLASSES, classify_asset_universe
from app.schemas.envelope import DataMode, EvidenceStatus, Freshness
from app.schemas.hidden_gems import HiddenGemCandidatesInput, HiddenGemQualityStatsInput
from app.schemas.tools import (
    AnalyzeAssetInput,
    AnalyzeMomentumInput,
    CompareAssetsInput,
    DerivativesAnalysisInput,
    DetectAnomaliesInput,
    HistoricalPerformanceInput,
    ScanMoversInput,
    SectorRotationInput,
)
from app.services.budget import (
    BudgetController,
    MemoryBudgetStore,
    install_budget_controller,
)
from app.services.daily_closes import DAILY_CLOSE_SOURCE, DailyCloseRow, MemoryDailyCloseStore
from app.services.evidence import MemoryEvidence
from app.services.hidden_gem_store import MemoryHiddenGemStore
from app.services.hidden_gems import HiddenGemService
from app.services.intelligence import (
    CapabilityMap,
    SectorBook,
    ServiceDeps,
    analyze_asset,
    analyze_derivatives,
    analyze_momentum,
    analyze_sector_rotation,
    compare_assets,
    detect_market_anomalies,
    get_capabilities,
    get_historical_performance,
    get_market_overview,
    scan_market_movers,
)


def _listing(
    cid: int,
    symbol: str,
    name: str,
    *,
    c24: float = 4.0,
    c7: float = 12.0,
    c30: float = 20.0,
    mcap: float = 200_000_000.0,
    vol: float = 20_000_000.0,
    tags: list[str] | None = None,
) -> dict[str, object]:
    row = coin(
        cid, symbol, c24, change_7d=c7, change_30d=c30, market_cap=mcap, volume=vol, tags=tags
    )
    row["name"] = name
    return row


def test_scenario_01_02_03_universe_policy_tokenized_equities_vs_native_crypto() -> None:
    assert (
        classify_asset_universe(["rwa", "tokenized-stock"], symbol="NVDAB", name="NVIDIA (Backed)")
        == "tokenized_equity_rwa"
    )
    assert (
        classify_asset_universe(["tokenized-stock"], symbol="NVDAX", name="NVIDIA xStock")
        == "tokenized_equity_rwa"
    )
    assert (
        classify_asset_universe(["tokenized-etf"], symbol="SOXLB", name="SOXL Backed")
        == "tokenized_equity_rwa"
    )
    assert (
        classify_asset_universe(["tokenized-stock"], symbol="SPCXB", name="Backed SpaceX")
        == "tokenized_equity_rwa"
    )
    assert (
        classify_asset_universe(["tokenized-equity"], symbol="AAPLX", name="Apple xStock")
        == "tokenized_equity_rwa"
    )

    # False-positive regressions: native crypto/exchange tickers stay eligible (never excluded)
    for sym, name, tags in [
        ("BNB", "BNB", ["layer-1", "bnb-chain"]),
        ("OKB", "OKB", ["centralized-exchange"]),
        ("GMX", "GMX", ["defi", "derivatives"]),
        ("AVAX", "Avalanche", ["layer-1", "rwa-ecosystem"]),
    ]:
        cls_label = classify_asset_universe(tags, symbol=sym, name=name)
        assert cls_label in {"native_crypto", "exchange_token"}
        assert cls_label not in DEFAULT_EXCLUDED_MOVER_CLASSES


@pytest.mark.asyncio
async def test_scenario_04_05_06_07_derivatives_oi_dislocation_and_sample_disclosure() -> None:
    pairs = [
        {
            "market_id": 1,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": [],
            "exchange": {"exchange_id": 10, "exchange_name": "Binance", "exchange_slug": "binance"},
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 1644.5,
                    "volume_24h": 2e9,
                    "open_interest": 5e8,
                    "index_basis": 0.0,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
        {
            "market_id": 2,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": [],
            "exchange": {"exchange_id": 11, "exchange_name": "OKX", "exchange_slug": "okx"},
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 1645.0,
                    "volume_24h": 1.5e9,
                    "open_interest": 3e8,
                    "index_basis": 0.0,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
        {
            "market_id": 3,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": [],
            "exchange": {"exchange_id": 12, "exchange_name": "Bybit", "exchange_slug": "bybit"},
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 1644.0,
                    "volume_24h": 1.2e9,
                    "open_interest": 2e8,
                    "index_basis": 0.0,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
        {
            "market_id": 4,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": ["price_excluded"],
            "exchange": {"exchange_id": 13, "exchange_name": "Bitunix", "exchange_slug": "bitunix"},
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 1644.5,
                    "volume_24h": 9e8,
                    "open_interest": 1e9,
                    "index_basis": 0.0,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
        {
            "market_id": 5,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": [],
            "exchange": {
                "exchange_id": 14,
                "exchange_name": "BrokenVenue",
                "exchange_slug": "broken",
            },
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 164.45,
                    "volume_24h": 5e8,
                    "open_interest": 9e9,
                    "index_basis": -0.9,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
        {
            "market_id": 6,
            "market_pair_symbol": "ETH/USDT",
            "category": "perpetual",
            "outlier_detected": False,
            "exclusions": [],
            "exchange": {"exchange_id": 15, "exchange_name": "ZeroOI", "exchange_slug": "zero-oi"},
            "quotes": [
                {
                    "convert_symbol": "USD",
                    "price": 1644.5,
                    "volume_24h": 1e8,
                    "open_interest": 0.0,
                    "index_basis": 0.0,
                    "last_updated": "2026-11-29T10:00:00Z",
                }
            ],
        },
    ]
    parsed = parse_derivatives_pairs(
        {"data": {"num_market_pairs": 100, "market_pairs": pairs}},
        "USD",
        expected_symbol="ETH",
    )
    assert math.isclose(parsed.clean_open_interest or 0.0, 1.0e9, rel_tol=1e-9)
    assert math.isclose(parsed.cmc_excluded_venue_open_interest or 0.0, 1.0e9, rel_tol=1e-9)
    assert math.isclose(parsed.open_interest or 0.0, 2.0e9, rel_tol=1e-9)
    assert math.isclose(parsed.cmc_excluded_venue_oi_share_pct or 0.0, 50.0, rel_tol=1e-9)
    assert math.isclose(parsed.locally_excluded_open_interest or 0.0, 9.0e9, rel_tol=1e-9)
    assert any("HIGH_CMC_EXCLUSION_OI_SHARE" in w for w in parsed.warnings)
    assert any("LOCAL_DERIVATIVE_DISLOCATION_EXCLUDED" in w for w in parsed.warnings)
    assert not any("wash trading" in lim.lower() for lim in parsed.limitations)

    handlers = common_handlers()
    handlers["/v5/cryptocurrency/derivatives/market-pairs/list/latest"] = {
        "data": {"num_market_pairs": 100, "market_pairs": pairs},
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))
    res = await analyze_derivatives(DerivativesAnalysisInput(symbol="ETH"), deps=deps)
    assert res.data.sample_limit == 25
    assert res.data.sampled_pair_count == 6
    assert res.data.market_pair_count == 100
    assert res.data.sample_selection_method == "cmc_v5_top_n_volume_ranked"


def test_scenario_08_hidden_gems_regime_weight_normalization() -> None:
    norm = normalize_factor_weights({"f1": 4.0, "f2": 2.0, "f3": 1.0, "f4": 1.0})
    assert math.isclose(sum(norm.values()), 100.0, abs_tol=1e-9)
    assert math.isclose(norm["f1"], 50.0, abs_tol=1e-9)
    with pytest.raises(ValueError):
        normalize_factor_weights({"f1": -1.0, "f2": 10.0})
    with pytest.raises(ValueError):
        normalize_factor_weights({"f1": 0.0, "f2": 0.0})


@pytest.mark.asyncio
async def test_scenario_09_capabilities_matches_14_mcp_tools() -> None:
    store = MemoryBudgetStore()
    ctrl = BudgetController(
        quota_profile="basic", monthly_budget=10_000, store=store, now=lambda: NOW
    )
    install_budget_controller(ctrl)

    cap = await get_capabilities(deps=envelope_deps(Scripted(common_handlers()))[0])
    listed_names = {t.name for t in cap.data.tools}
    registered_tools = await mcp.list_tools()
    mcp_names = {t.name for t in registered_tools}
    assert listed_names == mcp_names
    assert len(listed_names) == 15


@pytest.mark.asyncio
async def test_scenario_10_11_12_movers_liquidity_momentum_and_rs_consistency() -> None:
    btc = _listing(1, "BTC", "Bitcoin", c24=1.0, c7=5.0, c30=10.0, mcap=1.8e12, vol=3.5e10)
    yzy = _listing(
        8801, "YZY", "YZY", c24=17.0, c7=24.0, c30=15.0, mcap=135e6, vol=19_500.0, tags=["memes"]
    )
    sol = _listing(
        5426, "SOL", "Solana", c24=4.0, c7=15.5, c30=12.0, mcap=9e10, vol=4.5e9, tags=["layer-1"]
    )
    nvdab = _listing(
        9901,
        "NVDAB",
        "NVIDIA (Backed)",
        c24=5.0,
        c7=20.0,
        c30=30.0,
        mcap=1e9,
        vol=1e7,
        tags=["rwa", "tokenized-stock"],
    )

    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {
        "data": [btc, sol, yzy, nvdab],
        "status": STATUS,
    }
    handlers["/v2/cryptocurrency/quotes/latest"] = {
        "data": {"1": btc, "5426": sol},
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))

    movers = await scan_market_movers(ScanMoversInput(universe_size=50, limit=20), deps=deps)
    syms = [m.symbol for m in movers.data.movers]
    assert "NVDAB" not in syms
    assert "YZY" in syms
    yzy_row = next(m for m in movers.data.movers if m.symbol == "YZY")
    assert yzy_row.low_liquidity_flagged is True

    # Independent reproduction of sigmoid momentum score
    sol_row = next(m for m in movers.data.movers if m.symbol == "SOL")
    expected_mom = sigmoid_momentum_score({"24h": 4.0, "7d": 15.5, "30d": 12.0, "60d": 3.0})
    assert expected_mom is not None and math.isclose(
        sol_row.composite_momentum_score or 0.0, expected_mom, abs_tol=1e-6
    )
    assert math.isclose(sol_row.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(
        sol_row.rs_vs_btc_7d_geometric_pct or 0.0,
        geometric_relative_strength(15.5, 5.0) or 0.0,
        abs_tol=1e-6,
    )

    cmp_res = await compare_assets(CompareAssetsInput(symbols=["SOL", "BTC"]), deps=deps)
    sol_cmp = next(a for a in cmp_res.data.assets if a.symbol == "SOL")
    assert math.isclose(sol_cmp.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(sol_cmp.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)

    asset_res = await analyze_asset(AnalyzeAssetInput(symbol="SOL"), deps=deps)
    assert math.isclose(asset_res.data.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(asset_res.data.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)

    mom_res = await analyze_momentum(AnalyzeMomentumInput(symbols=["SOL"]), deps=deps)
    assert math.isclose(
        mom_res.data.assets[0].rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6
    )
    assert math.isclose(
        mom_res.data.assets[0].rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6
    )


@pytest.mark.asyncio
async def test_scenario_13_14_btc_divergence_two_sided_and_outlier_tail() -> None:
    assert classify_btc_divergence(-45.0, 2.0) is not None
    assert classify_btc_divergence(-45.0, 2.0).divergence_type == "UNDERPERFORM_OPPOSITE"  # type: ignore[union-attr]
    assert classify_btc_divergence(15.0, -2.0).divergence_type == "OUTPERFORM_OPPOSITE"  # type: ignore[union-attr]
    assert classify_btc_divergence(240.0, 2.0).divergence_type == "TAIL_OUTPERFORM"  # type: ignore[union-attr]
    assert classify_btc_divergence(-35.0, -2.5).divergence_type == "TAIL_UNDERPERFORM"  # type: ignore[union-attr]

    btc = _listing(1, "BTC", "Bitcoin", c24=2.0)
    wlfi = _listing(8802, "WLFI", "WLFI", c24=-45.0, tags=["defi"])
    pippin = _listing(8803, "PIPPIN", "Pippin", c24=240.0, tags=["memes"])
    eth = _listing(1027, "ETH", "Ethereum", c24=2.2)
    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {
        "data": [btc, eth, wlfi, pippin],
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))
    anom = await detect_market_anomalies(DetectAnomaliesInput(universe_size=50), deps=deps)
    by_sym = {d.symbol: d for d in anom.data.btc_divergences}
    assert by_sym["WLFI"].divergence_type == "UNDERPERFORM_OPPOSITE"
    assert by_sym["PIPPIN"].divergence_type == "TAIL_OUTPERFORM"
    assert any("modified_z_score" in lim for lim in anom.limitations)


@pytest.mark.asyncio
async def test_scenario_15_16_hidden_gems_staleness_dedup_and_pending_outcomes() -> None:
    store = MemoryHiddenGemStore()
    stale_ts = datetime(2026, 11, 29, 2, 0, tzinfo=UTC)
    now_ts = stale_ts + timedelta(hours=9)
    deps = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=CapabilityMap(),
        now=lambda: now_ts,
    )
    svc = HiddenGemService(store=store, deps=deps)
    assets = await store.upsert_assets(
        [{"canonical_provider_id": "cmc:9010", "symbol": "GEM", "name": "Gem"}]
    )
    snaps = await store.insert_snapshots(
        [
            {
                "asset_id": assets["cmc:9010"],
                "price": 1.0,
                "market_cap": 15e6,
                "volume_24h": 1e6,
                "return_24h": 5.0,
                "return_7d": 15.0,
                "rs_btc_7d": 11.0,
                "source_timestamp": stale_ts.isoformat(),
            }
        ]
    )
    run_old = await store.create_scan_run(
        {
            "user_id": "u1",
            "status": "COMPLETED",
            "discovery_track": "BOTH",
            "trading_horizon": "BOTH",
        }
    )
    await store.persist_scan_outputs(
        user_id="u1",
        scan_run_id=str(run_old["id"]),
        candidates=[
            {
                "scan_run_id": run_old["id"],
                "asset_id": assets["cmc:9010"],
                "market_snapshot_id": snaps[assets["cmc:9010"]],
                "canonical_provider_id": "cmc:9010",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 60.0,
                "valid_weight_coverage": 0.9,
                "source_timestamp": stale_ts.isoformat(),
            }
        ],
        evidence_by_key={},
        rejections=[],
        history_rows=[],
        checkpoints=[],
        alerts=[],
        explanation_builder=lambda _c, _e: {},
        explain_keys=set(),
    )
    run_new = await store.create_scan_run(
        {
            "user_id": "u1",
            "status": "COMPLETED",
            "discovery_track": "BOTH",
            "trading_horizon": "BOTH",
        }
    )
    await store.persist_scan_outputs(
        user_id="u1",
        scan_run_id=str(run_new["id"]),
        candidates=[
            {
                "scan_run_id": run_new["id"],
                "asset_id": assets["cmc:9010"],
                "market_snapshot_id": snaps[assets["cmc:9010"]],
                "canonical_provider_id": "cmc:9010",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 84.0,
                "valid_weight_coverage": 0.9,
                "source_timestamp": stale_ts.isoformat(),
            },
            {
                "scan_run_id": run_new["id"],
                "asset_id": assets["cmc:9010"],
                "market_snapshot_id": snaps[assets["cmc:9010"]],
                "canonical_provider_id": "cmc:9010",
                "discovery_track": "CONFIRMED",
                "trading_horizon": "SHORT_TERM",
                "adjusted_score": 71.0,
                "valid_weight_coverage": 0.9,
                "source_timestamp": stale_ts.isoformat(),
            },
        ],
        evidence_by_key={},
        rejections=[],
        history_rows=[],
        checkpoints=[
            {
                "user_id": "u1",
                "asset_id": assets["cmc:9010"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "entry_observed_at": stale_ts.isoformat(),
            }
        ],
        alerts=[],
        explanation_builder=lambda _c, _e: {},
        explain_keys=set(),
    )
    res = await svc.list_candidates_envelope(
        "u1", HiddenGemCandidatesInput(), evidence_writer=MemoryEvidence()
    )
    assert res.data.count == 1
    assert res.data.candidates[0].adjusted_score == 84.0
    assert res.evidence.freshness == Freshness.STALE
    assert "STALE_PERSISTED_SNAPSHOT" in res.warnings

    qstats = await svc.get_quality_stats_envelope(
        "u1", HiddenGemQualityStatsInput(), evidence_writer=MemoryEvidence()
    )
    assert qstats.data.pending_7d_count == 1
    assert qstats.data.matured_evaluated_7d_count == 0
    assert qstats.data.rows[0].positive_7d_rate is None


@pytest.mark.asyncio
async def test_scenario_17_macro_skew_and_regime_stabilization_conflict() -> None:
    live_now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    hist_stale = live_now - timedelta(hours=10)

    class SkewGateway:
        async def fetch(self, endpoint: str, params: dict[str, object], _ttl=None, _ov=None):
            h = common_handlers()
            h["/v1/global-metrics/quotes/historical"] = {
                "data": {
                    "quotes": [
                        {
                            "timestamp": (hist_stale - timedelta(days=30 - i)).isoformat(),
                            "quote": {
                                "USD": {"total_market_cap": 2.2e12 + i * 5e9, "btc_dominance": 55.0}
                            },
                        }
                        for i in range(31)
                    ]
                },
                "status": STATUS,
            }
            if endpoint == "/v1/global-metrics/quotes/historical":
                return h[endpoint], FetchMeta(
                    data_mode="CACHED",
                    freshness="AGING",
                    cache_hit=True,
                    credit_cost=0,
                    source_timestamp=hist_stale,
                    retrieved_at=live_now,
                )
            return h[endpoint], FetchMeta(
                data_mode="LIVE",
                freshness="FRESH",
                cache_hit=False,
                credit_cost=1,
                source_timestamp=live_now,
                retrieved_at=live_now,
            )

    class AllowAll(CapabilityMap):
        def allows(self, endpoint: str) -> bool:
            return True

    deps = ServiceDeps(
        gateway=SkewGateway(),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=AllowAll(),
        now=lambda: live_now,
    )
    ov = await get_market_overview("USD", deps=deps)
    assert ov.data.historical_context_skew_hours == 10.0
    assert any("HISTORICAL_MACRO_CACHE_SKEW" in w for w in ov.warnings)

    assessed = classify_regime(
        total_mcap_change_24h_pct=-3.0,
        btc_dominance_change_24h=0.2,
        top50_breadth_positive_pct=20.0,
        fear_greed_value=20,
        btc_outperforming_median_alt=True,
        breadth_sample_size=25,
        total_mcap_change_7d_pct=2.0,
        stabilizing_7d_majors_count=4,
        majors_sample_count=5,
        historical_context_skew_hours=10.0,
    )
    assert assessed.confidence == "LOW"
    assert assessed.signal_conflict is True


@pytest.mark.asyncio
async def test_scenario_18_19_supply_math_compound_spread_and_sector_denominator() -> None:
    assert circulating_supply_pct(120e6, None) is None
    assert math.isclose(circulating_vs_total_supply_pct(120e6, 120e6) or 0.0, 100.0, abs_tol=1e-9)
    assert compound_daily_rate_spread_7d_vs_30d(-100.0, 5.0) is None

    stable = _listing(
        825, "USDT", "Tether", c24=0.0, c7=0.0, mcap=1e11, vol=6e10, tags=["stablecoin"]
    )
    rwa = [
        _listing(201 + i, f"RWA{i}", f"RWA {i}", mcap=1e8, vol=1e7, tags=["real-world-assets"])
        for i in range(2)
    ]
    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {"data": [BTC, stable, *rwa], "status": STATUS}
    sec = await analyze_sector_rotation(
        SectorRotationInput(sectors=["rwa"]), deps=envelope_deps(Scripted(handlers))[0]
    )
    assert sec.methodology.parameters is not None
    assert (
        sec.methodology.parameters["sector_volume_share_denominator"]
        == "top_200_listings_sum_including_stablecoins"
    )
    assert sec.data.sectors[0].rotation_signal == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_scenario_20_derivatives_timestamp_sync_and_daily_warehouse_sqrt365() -> None:
    class DeniedOhlcv(CapabilityMap):
        def allows(self, endpoint: str) -> bool:
            return "ohlcv" not in endpoint

    start_day = date(2026, 10, 20)
    rows = [
        DailyCloseRow(
            cmc_id=cid,
            utc_date=start_day + timedelta(days=i),
            close_price=base * (1.01**i if i % 2 == 0 else 0.995**i),
            market_cap=1e11,
            volume_24h=1e9,
            source=DAILY_CLOSE_SOURCE,
            observed_at=NOW,
        )
        for cid, base in [(1027, 1600.0), (1, 60000.0)]
        for i in range(31)
    ]
    deps = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=DeniedOhlcv(),
        now=lambda: NOW,
        daily_closes=MemoryDailyCloseStore(rows),
    )
    hist = await get_historical_performance(
        HistoricalPerformanceInput(symbol="ETH", count=30), deps=deps
    )
    assert hist.status == EvidenceStatus.PARTIAL
    assert hist.evidence.data_mode == DataMode.VERIFIED_SNAPSHOT_FALLBACK
    expected_vol = annualized_volatility(
        log_returns(
            utc_daily_close(
                [
                    (
                        datetime(r.utc_date.year, r.utc_date.month, r.utc_date.day, tzinfo=UTC),
                        r.close_price,
                    )
                    for r in rows
                    if r.cmc_id == 1027
                ][-30:]
            )
        )
    )
    assert expected_vol is not None and math.isclose(
        hist.data.annualized_volatility or 0.0, expected_vol, abs_tol=1e-9
    )
