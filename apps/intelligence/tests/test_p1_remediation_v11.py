"""Phase 2 (P1) verification & regression tests for CoinTrac Remediation V1.1."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest
from tests.test_services import STATUS, Book, Scripted, coin, common_handlers, envelope_deps

from app.adapters.cmc_client import FetchMeta
from app.quant.anomalies import btc_divergence, classify_btc_divergence
from app.quant.metrics import (
    METRICS_METHODOLOGY_VERSION,
    MOMENTUM_FORMULA_SPEC,
    MOMENTUM_SIGMOID_SCALE_PCT,
    MOMENTUM_WEIGHTS,
    geometric_relative_strength,
    relative_strength,
    sigmoid_momentum_score,
)
from app.quant.regime import REGIME_RULES_VERSION, classify_regime
from app.quant.screening import MOMENTUM_METHODOLOGY_VERSION
from app.schemas.envelope import EvidenceStatus, Freshness
from app.schemas.hidden_gems import HiddenGemCandidatesInput, HiddenGemQualityStatsInput
from app.schemas.tools import (
    AnalyzeAssetInput,
    AnalyzeMomentumInput,
    CompareAssetsInput,
    DetectAnomaliesInput,
    ScanMoversInput,
)
from app.services.evidence import MemoryEvidence
from app.services.hidden_gem_store import MemoryHiddenGemStore
from app.services.hidden_gems import HiddenGemService
from app.services.intelligence import (
    CapabilityMap,
    SectorBook,
    ServiceDeps,
    analyze_asset,
    analyze_market_regime,
    analyze_momentum,
    compare_assets,
    detect_market_anomalies,
    get_market_overview,
    scan_market_movers,
)


def _coin_with_quotes(
    cid: int,
    symbol: str,
    *,
    c24: float,
    c7: float,
    c30: float,
    mcap: float,
    vol: float,
    tags: list[str] | None = None,
) -> dict[str, object]:
    return coin(
        cid,
        symbol,
        c24,
        change_7d=c7,
        change_30d=c30,
        market_cap=mcap,
        volume=vol,
        tags=tags,
    )


def _independent_momentum_score(c24: float, c7: float, c30: float, c60: float) -> float:
    def _sigmoid(pct: float) -> float:
        return 100.0 / (1.0 + math.exp(-pct / MOMENTUM_SIGMOID_SCALE_PCT))

    return (
        MOMENTUM_WEIGHTS["24h"] * _sigmoid(c24)
        + MOMENTUM_WEIGHTS["7d"] * _sigmoid(c7)
        + MOMENTUM_WEIGHTS["30d"] * _sigmoid(c30)
        + MOMENTUM_WEIGHTS["60d"] * _sigmoid(c60)
    )


def test_p1_1_momentum_formula_spec_and_independent_reconstruction() -> None:
    c24, c7, c30, c60 = 8.0, 22.0, -5.0, 14.0
    expected = _independent_momentum_score(c24, c7, c30, c60)
    actual = sigmoid_momentum_score({"24h": c24, "7d": c7, "30d": c30, "60d": c60})
    assert actual is not None
    assert math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-9)
    assert METRICS_METHODOLOGY_VERSION == "cointrac_metrics_v1.2"
    assert MOMENTUM_FORMULA_SPEC["sigmoid_scale_pct"] == 10.0
    assert MOMENTUM_FORMULA_SPEC["scale_range"] == [0.0, 100.0]


@pytest.mark.asyncio
async def test_p1_1_scan_movers_liquidity_flags_and_exclusion_tradeoff() -> None:
    btc = _coin_with_quotes(1, "BTC", c24=1.0, c7=2.0, c30=4.0, mcap=1.8e12, vol=3.5e10)
    yzy = _coin_with_quotes(
        8801,
        "YZY",
        c24=17.0,
        c7=24.0,
        c30=12.0,
        mcap=135_000_000.0,
        vol=19_500.0,
        tags=["memes"],
    )
    solid = _coin_with_quotes(
        5426,
        "SOL",
        c24=6.0,
        c7=18.0,
        c30=12.0,
        mcap=9.0e10,
        vol=4.5e9,
        tags=["layer-1"],
    )
    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {"data": [btc, solid, yzy], "status": STATUS}
    gateway = Scripted(handlers)
    deps, _ = envelope_deps(gateway)

    res_flagged = await scan_market_movers(ScanMoversInput(limit=20, universe_size=50), deps=deps)
    assert res_flagged.methodology.version == MOMENTUM_METHODOLOGY_VERSION
    assert res_flagged.methodology.parameters is not None
    assert "momentum_formula" in res_flagged.methodology.parameters
    by_sym = {item.symbol: item for item in res_flagged.data.movers}
    assert by_sym["YZY"].low_liquidity_flagged is True
    assert by_sym["YZY"].liquidity_warning is not None
    assert by_sym["SOL"].low_liquidity_flagged is False
    assert any("LOW_LIQUIDITY_MOVER_WARNING" in w for w in res_flagged.warnings)

    res_excluded = await scan_market_movers(
        ScanMoversInput(limit=20, universe_size=50, exclude_low_liquidity=True),
        deps=deps,
    )
    excl_syms = [item.symbol for item in res_excluded.data.movers]
    assert "YZY" not in excl_syms
    assert "SOL" in excl_syms


@pytest.mark.asyncio
async def test_p1_2_relative_strength_formulas_consistent_across_tools() -> None:
    assert math.isclose(relative_strength(15.5, 5.0) or 0.0, 10.5, abs_tol=1e-9)
    assert math.isclose(geometric_relative_strength(15.5, 5.0) or 0.0, 10.0, abs_tol=1e-9)
    # Negative BTC period: arithmetic +16.0 pp vs geometric ((0.96/0.80)-1)*100 = +20.0%
    assert math.isclose(relative_strength(-4.0, -20.0) or 0.0, 16.0, abs_tol=1e-9)
    assert math.isclose(geometric_relative_strength(-4.0, -20.0) or 0.0, 20.0, abs_tol=1e-9)

    btc = _coin_with_quotes(1, "BTC", c24=1.0, c7=5.0, c30=4.0, mcap=1.8e12, vol=3.5e10)
    eth = _coin_with_quotes(1027, "ETH", c24=3.0, c7=15.5, c30=8.0, mcap=4.0e11, vol=1.5e10)

    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {"data": [btc, eth], "status": STATUS}
    handlers["/v2/cryptocurrency/quotes/latest"] = {
        "data": {"1": btc, "1027": eth},
        "status": STATUS,
    }
    gateway = Scripted(handlers)
    deps, _ = envelope_deps(gateway)

    movers = await scan_market_movers(ScanMoversInput(limit=10, universe_size=50), deps=deps)
    eth_mover = next(m for m in movers.data.movers if m.symbol == "ETH")
    assert math.isclose(eth_mover.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(eth_mover.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)
    assert movers.data.benchmark_btc_change_7d_pct == 5.0
    assert movers.data.benchmark_timestamp is not None

    compared = await compare_assets(CompareAssetsInput(symbols=["ETH", "BTC"]), deps=deps)
    eth_cmp = next(a for a in compared.data.assets if a.symbol == "ETH")
    assert math.isclose(eth_cmp.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(eth_cmp.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)
    assert compared.data.benchmark_btc_change_7d_pct == 5.0

    single = await analyze_asset(AnalyzeAssetInput(symbol="ETH"), deps=deps)
    assert math.isclose(single.data.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(single.data.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)

    momentum = await analyze_momentum(
        AnalyzeMomentumInput(symbols=["ETH"]), deps=deps
    )
    eth_mom = momentum.data.assets[0]
    assert math.isclose(eth_mom.rs_vs_btc_7d_arithmetic_pp or 0.0, 10.5, abs_tol=1e-6)
    assert math.isclose(eth_mom.rs_vs_btc_7d_geometric_pct or 0.0, 10.0, abs_tol=1e-6)


@pytest.mark.asyncio
async def test_p1_3_btc_divergence_two_sided_and_zero_safe() -> None:
    # WLFI crash case vs Night upside case vs tails vs zero BTC change
    wlfi = classify_btc_divergence(-45.0, 2.0)
    assert wlfi is not None
    assert wlfi.divergence_type == "UNDERPERFORM_OPPOSITE"
    assert math.isclose(wlfi.divergence_pct, -47.0, abs_tol=1e-9)

    night = classify_btc_divergence(15.0, -2.0)
    assert night is not None
    assert night.divergence_type == "OUTPERFORM_OPPOSITE"

    same_up = classify_btc_divergence(35.0, 2.5)
    assert same_up is not None
    assert same_up.divergence_type == "TAIL_OUTPERFORM"

    same_down = classify_btc_divergence(-30.0, -2.5)
    assert same_down is not None
    assert same_down.divergence_type == "TAIL_UNDERPERFORM"

    # Backward compatibility guard: legacy helper keeps default=False for same-direction
    assert btc_divergence(10.0, 1.0) is False
    assert btc_divergence(35.0, 2.5, include_same_direction_tail=True) is True
    assert classify_btc_divergence(-12.0, 0.0) is None
    assert classify_btc_divergence(-25.0, 0.0) is not None

    btc = _coin_with_quotes(1, "BTC", c24=2.0, c7=4.0, c30=6.0, mcap=1.8e12, vol=3.5e10)
    wlfi_coin = _coin_with_quotes(
        8802, "WLFI", c24=-45.0, c7=-40.0, c30=-30.0, mcap=4.0e8, vol=4.0e7, tags=["defi"]
    )
    tail_coin = _coin_with_quotes(
        8803, "PIPPIN", c24=240.0, c7=300.0, c30=400.0, mcap=2.0e8, vol=5.0e7, tags=["memes"]
    )
    eth = _coin_with_quotes(1027, "ETH", c24=2.1, c7=4.0, c30=6.0, mcap=4.0e11, vol=1.5e10)
    sol = _coin_with_quotes(5426, "SOL", c24=2.2, c7=4.1, c30=6.1, mcap=9.0e10, vol=4.5e9)

    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {
        "data": [btc, eth, sol, wlfi_coin, tail_coin],
        "status": STATUS,
    }
    gateway = Scripted(handlers)
    deps, _ = envelope_deps(gateway)

    anomalies = await detect_market_anomalies(
        DetectAnomaliesInput(universe_size=50), deps=deps
    )
    by_sym = {a.symbol: a for a in anomalies.data.btc_divergences}
    assert "WLFI" in by_sym
    assert by_sym["WLFI"].divergence_type == "UNDERPERFORM_OPPOSITE"
    assert "PIPPIN" in by_sym
    assert by_sym["PIPPIN"].divergence_type == "TAIL_OUTPERFORM"
    assert any("modified_z_score" in lim for lim in anomalies.limitations)


@pytest.mark.asyncio
async def test_p1_4_hidden_gems_latest_run_dedup_staleness_and_pending_outcomes() -> None:
    store = MemoryHiddenGemStore()
    stale_ts = datetime(2026, 11, 29, 2, 0, tzinfo=UTC)
    now_ts = stale_ts + timedelta(hours=10)
    custom_deps = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=CapabilityMap(),
        now=lambda: now_ts,
    )
    svc = HiddenGemService(store=store, deps=custom_deps)

    user_id = "user_p1_test"
    asset_ids = await store.upsert_assets(
        [
            {"canonical_provider_id": "cmc:9001", "symbol": "ALPHA", "name": "Alpha Protocol"},
            {"canonical_provider_id": "cmc:9002", "symbol": "BETA", "name": "Beta Network"},
            {"canonical_provider_id": "cmc:9003", "symbol": "GAMMA", "name": "Gamma Chain"},
        ]
    )
    snap_ids = await store.insert_snapshots(
        [
            {
                "asset_id": asset_ids["cmc:9001"],
                "price": 1.0,
                "market_cap": 20_000_000.0,
                "volume_24h": 1_000_000.0,
                "return_24h": 5.0,
                "return_7d": 15.0,
                "rs_btc_7d": 12.0,
                "source_timestamp": stale_ts.isoformat(),
            },
            {
                "asset_id": asset_ids["cmc:9002"],
                "price": 2.0,
                "market_cap": 30_000_000.0,
                "volume_24h": 2_000_000.0,
                "return_24h": 6.0,
                "return_7d": 18.0,
                "rs_btc_7d": 14.0,
                "source_timestamp": stale_ts.isoformat(),
            },
            {
                "asset_id": asset_ids["cmc:9003"],
                "price": 3.0,
                "market_cap": 25_000_000.0,
                "volume_24h": 1_500_000.0,
                "return_24h": 4.0,
                "return_7d": 12.0,
                "rs_btc_7d": 9.0,
                "source_timestamp": stale_ts.isoformat(),
            },
        ]
    )
    old_scan = await store.create_scan_run(
        {
            "user_id": user_id,
            "status": "COMPLETED",
            "discovery_track": "BOTH",
            "trading_horizon": "BOTH",
        }
    )
    await store.persist_scan_outputs(
        user_id=user_id,
        scan_run_id=str(old_scan["id"]),
        candidates=[
            {
                "scan_run_id": old_scan["id"],
                "asset_id": asset_ids["cmc:9001"],
                "market_snapshot_id": snap_ids[asset_ids["cmc:9001"]],
                "canonical_provider_id": "cmc:9001",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 65.0,
                "raw_score": 65.0,
                "valid_weight_coverage": 0.9,
                "confidence_level": "MEDIUM",
                "eligibility_status": "ELIGIBLE",
                "classification": "HIGH_QUALITY_CANDIDATE",
                "score_version": "v1.3.0",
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
    new_scan = await store.create_scan_run(
        {
            "user_id": user_id,
            "status": "COMPLETED",
            "discovery_track": "BOTH",
            "trading_horizon": "BOTH",
        }
    )
    await store.persist_scan_outputs(
        user_id=user_id,
        scan_run_id=str(new_scan["id"]),
        candidates=[
            {
                "scan_run_id": new_scan["id"],
                "asset_id": asset_ids["cmc:9002"],
                "market_snapshot_id": snap_ids[asset_ids["cmc:9002"]],
                "canonical_provider_id": "cmc:9002",
                "discovery_track": "CONFIRMED",
                "trading_horizon": "SHORT_TERM",
                "adjusted_score": 74.0,
                "raw_score": 74.0,
                "valid_weight_coverage": 0.9,
                "confidence_level": "MEDIUM",
                "eligibility_status": "ELIGIBLE",
                "classification": "HIGH_QUALITY_CANDIDATE",
                "score_version": "v1.3.0",
                "source_timestamp": stale_ts.isoformat(),
            },
            {
                "scan_run_id": new_scan["id"],
                "asset_id": asset_ids["cmc:9002"],
                "market_snapshot_id": snap_ids[asset_ids["cmc:9002"]],
                "canonical_provider_id": "cmc:9002",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 82.0,
                "raw_score": 82.0,
                "valid_weight_coverage": 0.9,
                "confidence_level": "HIGH",
                "eligibility_status": "ELIGIBLE",
                "classification": "HIGH_QUALITY_CANDIDATE",
                "score_version": "v1.3.0",
                "source_timestamp": stale_ts.isoformat(),
            },
            {
                "scan_run_id": new_scan["id"],
                "asset_id": asset_ids["cmc:9003"],
                "market_snapshot_id": snap_ids[asset_ids["cmc:9003"]],
                "canonical_provider_id": "cmc:9003",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 70.0,
                "raw_score": 70.0,
                "valid_weight_coverage": 0.9,
                "confidence_level": "MEDIUM",
                "eligibility_status": "ELIGIBLE",
                "classification": "HIGH_QUALITY_CANDIDATE",
                "score_version": "v1.3.0",
                "source_timestamp": stale_ts.isoformat(),
            },
        ],
        evidence_by_key={},
        rejections=[],
        history_rows=[],
        checkpoints=[
            {
                "user_id": user_id,
                "asset_id": asset_ids["cmc:9002"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "entry_observed_at": stale_ts.isoformat(),
            },
            {
                "user_id": user_id,
                "asset_id": asset_ids["cmc:9002"],
                "discovery_track": "CONFIRMED",
                "trading_horizon": "SHORT_TERM",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "entry_observed_at": stale_ts.isoformat(),
            },
            {
                "user_id": user_id,
                "asset_id": asset_ids["cmc:9003"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "entry_observed_at": stale_ts.isoformat(),
            },
        ],
        alerts=[],
        explanation_builder=lambda _c, _e: {},
        explain_keys=set(),
    )

    ev = MemoryEvidence()
    env = await svc.list_candidates_envelope(
        user_id, HiddenGemCandidatesInput(), evidence_writer=ev
    )
    assert env.data.latest_run_id == str(new_scan["id"])
    assert env.data.latest_run_only is True
    assert env.data.deduplicated is True
    assert env.data.unique_asset_count == 2
    assert [(c.symbol, c.adjusted_score) for c in env.data.candidates] == [
        ("BETA", 82.0),
        ("GAMMA", 70.0),
    ]
    assert env.data.candidates[0].rs_btc_7d_geometric_pct == 14.0
    assert env.data.snapshot_age_hours == 10.0
    assert env.evidence.freshness == Freshness.STALE
    assert "STALE_PERSISTED_SNAPSHOT" in env.warnings
    assert env.status == EvidenceStatus.PARTIAL
    assert env.methodology.parameters is not None
    assert env.methodology.parameters["liquidity_mode"] == "PROXY"
    assert env.methodology.parameters["rs_btc_7d_formula"] == "geometric_excess_pct"

    raw_env = await svc.list_candidates_envelope(
        user_id,
        HiddenGemCandidatesInput(latest_run_only=False, deduplicate_by_asset=False),
        evidence_writer=ev,
    )
    assert raw_env.data.count == 4

    q_env = await svc.get_quality_stats_envelope(
        user_id, HiddenGemQualityStatsInput(), evidence_writer=ev
    )
    assert q_env.status == EvidenceStatus.PARTIAL
    assert q_env.data.total_tracked == 3
    assert q_env.data.pending_7d_count == 3
    assert q_env.data.matured_evaluated_7d_count == 0
    assert q_env.data.rows[0].positive_7d_rate is None
    assert q_env.data.outcome_status_note is not None
    assert "pending" in q_env.data.outcome_status_note.lower()


@pytest.mark.asyncio
async def test_p1_5_historical_macro_skew_and_regime_conflict() -> None:
    live_now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    hist_stale = live_now - timedelta(hours=12)

    class SkewedGateway:
        async def fetch(
            self,
            endpoint: str,
            params: dict[str, object],
            _ttl: int | None = None,
            _override: str | None = None,
        ) -> tuple[dict[str, object], FetchMeta]:
            handlers = common_handlers()
            btc = _coin_with_quotes(1, "BTC", c24=-3.5, c7=2.5, c30=5.0, mcap=1.8e12, vol=3.5e10)
            eth = _coin_with_quotes(
                1027, "ETH", c24=-4.0, c7=3.2, c30=4.0, mcap=4.0e11, vol=1.5e10
            )
            majors = [
                btc,
                eth,
                *[
                    _coin_with_quotes(
                        6000 + i,
                        f"MAJ{i}",
                        c24=-3.0,
                        c7=2.0 + i * 0.3,
                        c30=4.0,
                        mcap=5.0e10 - i * 1e9,
                        vol=1.0e9,
                    )
                    for i in range(6)
                ],
            ]
            handlers["/v1/cryptocurrency/listings/latest"] = {"data": majors, "status": STATUS}
            handlers["/v1/global-metrics/quotes/historical"] = {
                "data": {
                    "quotes": [
                        {
                            "timestamp": (hist_stale - timedelta(days=30 - idx)).isoformat(),
                            "quote": {
                                "USD": {
                                    "total_market_cap": 2_200_000_000_000 + idx * 8_000_000_000,
                                    "btc_dominance": 55.0,
                                }
                            },
                        }
                        for idx in range(31)
                    ]
                },
                "status": STATUS,
            }
            handlers["/v3/fear-and-greed/historical"] = {
                "data": [{"timestamp": str(int(live_now.timestamp())), "value": "18"}],
                "status": STATUS,
            }
            if endpoint == "/v1/global-metrics/quotes/historical":
                return handlers[endpoint], FetchMeta(
                    data_mode="CACHED",
                    freshness="AGING",
                    cache_hit=True,
                    credit_cost=0,
                    source_timestamp=hist_stale,
                    retrieved_at=live_now,
                )
            return handlers[endpoint], FetchMeta(
                data_mode="LIVE",
                freshness="FRESH",
                cache_hit=False,
                credit_cost=1,
                source_timestamp=live_now,
                retrieved_at=live_now,
            )

    class AllowAllCaps(CapabilityMap):
        def allows(self, endpoint: str) -> bool:
            return True

    deps = ServiceDeps(
        gateway=SkewedGateway(),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=AllowAllCaps(),
        now=lambda: live_now,
    )
    overview = await get_market_overview("USD", deps=deps)
    assert overview.data.historical_context_skew_hours == 12.0
    assert any("HISTORICAL_MACRO_CACHE_SKEW" in w for w in overview.warnings)
    assert overview.field_provenance is not None
    assert overview.field_provenance["historical_trends_7d_30d"].freshness == Freshness.STALE

    regime = await analyze_market_regime(quote_currency="USD", deps=deps)
    assert regime.methodology.version == REGIME_RULES_VERSION
    assert regime.data.historical_context_skew_hours == 12.0
    assert regime.data.confidence in {"LOW", "MEDIUM"}
    assert any("HISTORICAL_MACRO_CACHE_SKEW" in w for w in regime.warnings)
    assert any("stabilization" in c.lower() for c in regime.data.conflicting_signals)

    skew_only = classify_regime(
        total_mcap_change_24h_pct=2.0,
        btc_dominance_change_24h=-0.5,
        top50_breadth_positive_pct=70.0,
        fear_greed_value=62,
        btc_outperforming_median_alt=False,
        breadth_sample_size=20,
        historical_context_skew_hours=12.0,
    )
    assert skew_only.confidence == "MEDIUM"

    conflict_case = classify_regime(
        total_mcap_change_24h_pct=-3.5,
        btc_dominance_change_24h=-0.2,
        top50_breadth_positive_pct=25.0,
        fear_greed_value=18,
        btc_outperforming_median_alt=True,
        breadth_sample_size=20,
        total_mcap_change_7d_pct=1.8,
        stabilizing_7d_majors_count=4,
        majors_sample_count=5,
        historical_context_skew_hours=12.0,
    )
    assert conflict_case.confidence == "LOW"
    assert any("stabilization" in c.lower() for c in conflict_case.conflicting_signals)
