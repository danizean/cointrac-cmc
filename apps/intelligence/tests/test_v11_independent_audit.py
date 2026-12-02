"""Independent quantitative & contract verification tests for CoinTrac V1.1."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import pytest
from tests.test_services import STATUS, Scripted, coin, common_handlers, envelope_deps

from app.adapters.normalizer import parse_derivatives_pairs
from app.mcp.server import mcp
from app.quant.hidden_gems import (
    BenchmarkDistribution,
    HistoricalIndicators,
    SnapshotInput,
    derive_dimension_scores,
    normalize_factor_weights,
    score_candidate,
)
from app.quant.metrics import (
    MOMENTUM_SIGMOID_SCALE_PCT,
    MOMENTUM_WEIGHTS,
    evaluate_momentum_with_coverage,
    geometric_relative_strength,
    log_returns,
    maximum_drawdown,
    relative_strength,
    sigmoid_momentum_score,
    utc_daily_close,
)
from app.quant.screening import classify_asset_universe
from app.schemas.envelope import DataMode, EvidenceStatus
from app.schemas.hidden_gems import HiddenGemQualityStatsInput
from app.schemas.tools import (
    AnalyzeAssetInput,
    AnalyzeMomentumInput,
    DerivativesAnalysisInput,
    DetectAnomaliesInput,
    HistoricalPerformanceInput,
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
    detect_market_anomalies,
    get_capabilities,
    get_historical_performance,
)


def _deriv_pair(
    market_id: int,
    exchange_id: int,
    exchange_name: str,
    *,
    pair_symbol: str = "ETH/USDT",
    category: str = "perpetual",
    price: float = 1650.0,
    vol: float = 1_000_000_000.0,
    oi: float = 200_000_000.0,
    index_price: float | None = 1650.0,
    index_basis: float | None = 0.0,
    funding_rate: float | None = 0.0001,
    outlier: bool = False,
    exclusions: list[str] | None = None,
    last_updated: str | None = "2026-11-29T10:00:00Z",
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    row: dict[str, object] = {
        "market_id": market_id,
        "market_pair_symbol": pair_symbol,
        "category": category,
        "outlier_detected": outlier,
        "exclusions": exclusions or [],
        "exchange": {
            "exchange_id": exchange_id,
            "exchange_name": exchange_name,
            "exchange_slug": exchange_name.lower().replace(" ", "-"),
        },
        "quotes": [
            {
                "convert_symbol": "USD",
                "price": price,
                "volume_24h": vol,
                "open_interest": oi,
                "last_updated": last_updated,
            }
        ],
        "exchange_reported_quotes": [
            {
                "convert_symbol": "USD",
                "price": price,
                "index_price": index_price,
                "index_basis": index_basis,
                "funding_rate": funding_rate,
                "last_updated": last_updated,
            }
        ],
    }
    if extra:
        row.update(extra)
    return row


@pytest.mark.asyncio
async def test_phase1_derivatives_oi_accounting_reconciliation() -> None:
    pairs = [
        _deriv_pair(1, 10, "ExClean1", oi=400_000_000.0),
        _deriv_pair(2, 11, "ExClean2", oi=300_000_000.0),
        _deriv_pair(3, 12, "ExClean3", oi=200_000_000.0),
        _deriv_pair(4, 13, "ExCmcExcl", oi=500_000_000.0, exclusions=["price", "volume"]),
        _deriv_pair(5, 14, "ExLocalDisloc", price=165.0, oi=1_000_000_000.0),
        _deriv_pair(6, 15, "ExCmcOutlier", oi=750_000_000.0, outlier=True),
        _deriv_pair(7, 16, "SpotLeak", category="spot", oi=120_000_000.0),
    ]
    payload = {"data": {"num_market_pairs": 100, "market_pairs": pairs}, "status": STATUS}
    parsed = parse_derivatives_pairs(payload, "USD", expected_symbol="ETH", expected_cmc_id=1027)

    # Exact accounting partition without double counting:
    assert parsed.clean_open_interest == pytest.approx(900_000_000.0)
    assert parsed.cmc_excluded_venue_open_interest == pytest.approx(500_000_000.0)
    assert parsed.open_interest == pytest.approx(1_400_000_000.0)
    assert parsed.clean_open_interest + parsed.cmc_excluded_venue_open_interest == pytest.approx(
        parsed.open_interest
    )
    assert parsed.cmc_excluded_venue_oi_share_pct == pytest.approx(500.0 / 1400.0 * 100.0, abs=1e-3)
    assert parsed.locally_excluded_open_interest == pytest.approx(1_120_000_000.0)
    assert parsed.cmc_outlier_excluded_open_interest == pytest.approx(750_000_000.0)
    assert parsed.raw_source_open_interest == pytest.approx(
        parsed.open_interest
        + parsed.locally_excluded_open_interest
        + parsed.cmc_outlier_excluded_open_interest
    )
    assert any("do not prove manipulation" in lim.lower() for lim in parsed.limitations)
    assert not any("wash trading" in lim.lower() for lim in parsed.limitations)

    handlers = common_handlers()
    handlers["/v5/cryptocurrency/derivatives/market-pairs/list/latest"] = payload
    res = await analyze_derivatives(
        DerivativesAnalysisInput(symbol="ETH"), deps=envelope_deps(Scripted(handlers))[0]
    )
    assert res.data.raw_source_open_interest == pytest.approx(parsed.raw_source_open_interest)
    assert res.data.cmc_outlier_excluded_open_interest == pytest.approx(750_000_000.0)


def test_phase1_derivatives_comparability_edge_cases() -> None:
    # Mixed underlying + different settlement/multipliers + duplicate venue + stale ts + invalid <=0
    pairs = [
        _deriv_pair(101, 10, "Binance", price=1650.0, oi=300e6),
        _deriv_pair(102, 11, "OKX", price=1651.0, oi=200e6),
        _deriv_pair(103, 12, "Bybit", price=1649.0, oi=100e6),
        # Duplicate exchange+contract under a different market_id: MUST deduplicate
        _deriv_pair(999, 10, "Binance", price=1650.0, oi=300e6),
        # Different settlement currency (coin-margined ETH settled): must NOT trigger dislocation
        _deriv_pair(
            104,
            13,
            "DeribitCoinM",
            pair_symbol="ETH/USD",
            price=1820.0,
            index_price=None,
            index_basis=None,
            oi=50e6,
            extra={"settlement_currency": "ETH"},
        ),
        # Different contract multiplier (e.g. 10x contract): separate peer group, not poisoned
        _deriv_pair(
            105,
            14,
            "Mult10Venue",
            price=16500.0,
            index_price=None,
            index_basis=None,
            oi=40e6,
            extra={"contract_multiplier": 10},
        ),
        # Mixed base asset (BTC/USDT or base_currency_symbol='BTC'): excluded as quote/mixed
        _deriv_pair(106, 15, "MixedBase", pair_symbol="BTC/USDT", price=60000.0, oi=900e6),
        _deriv_pair(
            107,
            16,
            "MixedBaseId",
            price=60000.0,
            oi=900e6,
            extra={"base_currency_id": 1},
        ),
        # Missing index price cleanly falls back without zero division and includes valid pair
        _deriv_pair(108, 17, "NoIndex", price=1650.5, index_price=None, index_basis=None, oi=30e6),
        # Stale timestamp pair (>600s behind median): skipped from median filter,
        # triggers spread warning
        _deriv_pair(
            109,
            18,
            "StaleVenue",
            price=1850.0,
            index_price=None,
            index_basis=None,
            oi=20e6,
            last_updated="2026-11-29T08:00:00Z",
        ),
        # Negative/zero invalid price, vol, oi, index_price
        _deriv_pair(110, 19, "InvalidInputs", price=-10.0, vol=-5.0, oi=-100.0, index_price=0.0),
    ]
    parsed = parse_derivatives_pairs(
        {"data": {"num_market_pairs": 11, "market_pairs": pairs}},
        "USD",
        expected_symbol="ETH",
        expected_cmc_id=1027,
    )
    # 106 & 107 mixed underlying excluded, duplicate 999 Binance deduplicated -> 8 parsed rows
    assert parsed.sampled_pair_count == 8
    # Binance 300 + OKX 200 + Bybit 100 + DeribitCoinM 50 + Mult10 40 + NoIndex 30 + Stale 20 = 740
    assert parsed.open_interest == pytest.approx(740e6)
    assert any("duplicate" in lim.lower() for lim in parsed.limitations)
    assert any("DERIVATIVES_PAIR_TIMESTAMP_SPREAD" in w for w in parsed.warnings)
    invalid_obs = next(p for p in parsed.market_pairs if p["exchange_name"] == "InvalidInputs")
    assert invalid_obs["price"] is None
    assert invalid_obs["volume_24h"] is None
    assert invalid_obs["open_interest"] is None
    assert invalid_obs["index_price"] is None


def test_phase1_extreme_simultaneous_legitimate_move_across_peers_not_excluded() -> None:
    # Legitimate +40% flash rally across all peer exchanges simultaneously within comparable window
    pairs = [
        _deriv_pair(
            201, 10, "Binance", price=2310.0, index_price=2309.0, index_basis=0.0004, oi=400e6
        ),
        _deriv_pair(202, 11, "OKX", price=2312.0, index_price=2309.0, index_basis=0.0013, oi=300e6),
        _deriv_pair(
            203, 12, "Bybit", price=2308.0, index_price=2309.0, index_basis=-0.0004, oi=200e6
        ),
        _deriv_pair(
            204, 13, "Bitget", price=2311.0, index_price=2309.0, index_basis=0.0009, oi=100e6
        ),
    ]
    parsed = parse_derivatives_pairs(
        {"data": {"num_market_pairs": 4, "market_pairs": pairs}}, "USD", expected_symbol="ETH"
    )
    assert parsed.locally_excluded_open_interest == pytest.approx(0.0)
    assert parsed.open_interest == pytest.approx(1_000e6)


@pytest.mark.asyncio
async def test_phase2_momentum_reconstruction_coverage_bounds_and_stability() -> None:
    def _hand_sigmoid(x: float) -> float:
        return 100.0 / (1.0 + math.exp(-x / MOMENTUM_SIGMOID_SCALE_PCT))

    # 1. Equal scores hiding radically different coverage: 4 timeframes vs 1 timeframe (24h only)
    full_eval = evaluate_momentum_with_coverage({"24h": 10.0, "7d": 10.0, "30d": 10.0, "60d": 10.0})
    one_tf = evaluate_momentum_with_coverage({"24h": 10.0, "7d": None, "30d": None, "60d": None})
    assert math.isclose(full_eval.score or 0.0, one_tf.score or 0.0, abs_tol=1e-9)
    assert full_eval.weight_coverage == pytest.approx(1.0)
    assert full_eval.missing_timeframes == ()
    assert one_tf.weight_coverage == pytest.approx(0.15)
    assert one_tf.missing_timeframes == ("7d", "30d", "60d")
    assert one_tf.effective_weights == {"24h": 1.0}

    # 2. Missing 24h vs missing 60d renormalization
    no_24 = evaluate_momentum_with_coverage({"24h": None, "7d": 15.0, "30d": -5.0, "60d": 20.0})
    w_no24 = MOMENTUM_WEIGHTS["7d"] + MOMENTUM_WEIGHTS["30d"] + MOMENTUM_WEIGHTS["60d"]
    exp_no24 = (
        MOMENTUM_WEIGHTS["7d"] * _hand_sigmoid(15.0)
        + MOMENTUM_WEIGHTS["30d"] * _hand_sigmoid(-5.0)
        + MOMENTUM_WEIGHTS["60d"] * _hand_sigmoid(20.0)
    ) / w_no24
    assert no_24.score == pytest.approx(exp_no24, abs=1e-9)
    assert no_24.weight_coverage == pytest.approx(0.85)
    assert no_24.effective_weights["7d"] == pytest.approx(0.35 / 0.85, abs=1e-6)

    no_60 = evaluate_momentum_with_coverage({"24h": -12.0, "7d": 25.0, "30d": 40.0, "60d": None})
    assert no_60.weight_coverage == pytest.approx(0.80)
    assert no_60.missing_timeframes == ("60d",)

    # 3. Numerical stability on extreme positive/negative returns & NaN/Inf
    extreme_pos = sigmoid_momentum_score({"24h": 1e9, "7d": 1e9, "30d": 1e9, "60d": 1e9})
    extreme_neg = sigmoid_momentum_score({"24h": -1e9, "7d": -1e9, "30d": -1e9, "60d": -1e9})
    assert extreme_pos is not None and 99.9 <= extreme_pos <= 100.0
    assert extreme_neg is not None and 0.0 <= extreme_neg <= 0.1
    assert sigmoid_momentum_score({"24h": float("nan"), "7d": float("inf")}) is None

    # 4. Conflicting short (+25% 24h) vs long (-30% 30d/60d): long weights dominate below 50
    conflict = evaluate_momentum_with_coverage({"24h": 25.0, "7d": 5.0, "30d": -30.0, "60d": -30.0})
    assert conflict.score is not None and 20.0 < conflict.score < 50.0

    # 5. Hand-calculated arithmetic & geometric RS + service propagation of coverage metadata
    assert relative_strength(15.5, 5.0) == pytest.approx(10.5)
    assert geometric_relative_strength(15.5, 5.0) == pytest.approx(10.0)
    assert geometric_relative_strength(-100.0, 5.0) is None
    assert geometric_relative_strength(10.0, -100.0) is None

    btc_row = coin(1, "BTC", 1.0, change_7d=5.0, change_30d=10.0)
    partial_row = coin(5426, "SOL", 10.0, change_7d=15.5, change_30d=8.0)
    partial_row["quote"]["USD"]["percent_change_7d"] = None  # type: ignore[index]
    partial_row["quote"]["USD"]["percent_change_60d"] = None  # type: ignore[index]
    handlers = common_handlers()
    handlers["/v3/cryptocurrency/quotes/latest"] = {
        "data": {"1": btc_row, "5426": partial_row},
        "status": STATUS,
    }
    mom = await analyze_momentum(
        AnalyzeMomentumInput(symbols=["SOL"]), deps=envelope_deps(Scripted(handlers))[0]
    )
    row = mom.data.assets[0]
    assert row.momentum_weight_coverage == pytest.approx(0.45)
    assert row.momentum_missing_timeframes == ["7d", "60d"]
    assert row.momentum_effective_weights["24h"] == pytest.approx(0.15 / 0.45, abs=1e-5)


@pytest.mark.asyncio
async def test_phase3_anomalies_market_quality_mad_universe_and_missing_benchmark() -> None:
    btc = coin(1, "BTC", 1.0, market_cap=1.8e12, volume=3e10, tags=["pow"])
    peers = [
        coin(
            100 + i,
            f"NORM{i}",
            1.0 + (i % 3) * 0.4,
            market_cap=5e8,
            volume=1e7 + i * 1e6,
            tags=["defi"],
        )
        for i in range(12)
    ]
    # Low-liquidity spike: $15k 24h volume +220% move -> statistical outlier + thin book
    thin_pump = coin(
        9001, "THINPUMP", 220.0, market_cap=50_000_000.0, volume=15_000.0, tags=["memes"]
    )
    # Liquid crash opposite BTC -> statistical + TRUSTED_LIQUIDITY + UNDERPERFORM_OPPOSITE
    liq_crash = coin(
        9002, "LIQCRASH", -35.0, market_cap=600_000_000.0, volume=80_000_000.0, tags=["defi"]
    )
    # Extreme liquid +240% move inflates std dev while MAD stays sharp
    ext_tail = coin(
        9003, "TAILCOIN", 240.0, market_cap=300_000_000.0, volume=40_000_000.0, tags=["memes"]
    )
    all_rows = [btc, *peers, thin_pump, liq_crash, ext_tail]
    handlers = common_handlers()
    handlers["/v3/cryptocurrency/listings/latest"] = {"data": all_rows, "status": STATUS}
    res = await detect_market_anomalies(
        DetectAnomaliesInput(universe_size=50), deps=envelope_deps(Scripted(handlers))[0]
    )
    price_map = {hit.symbol: hit for hit in res.data.price_change_outliers}
    assert "THINPUMP" in price_map
    assert price_map["THINPUMP"].statistical_classification == "STATISTICAL_EXTREME_POSITIVE_RETURN"
    assert price_map["THINPUMP"].market_quality == "LOW_LIQUIDITY_THIN_BOOK"
    assert price_map["THINPUMP"].liquidity_flagged is True
    assert price_map["TAILCOIN"].market_quality == "TRUSTED_LIQUIDITY"
    assert price_map["TAILCOIN"].liquidity_flagged is False
    assert abs(price_map["TAILCOIN"].modified_z_score or 0.0) > abs(
        price_map["TAILCOIN"].z_score or 0.0
    )

    div_map = {div.symbol: div for div in res.data.btc_divergences}
    assert div_map["THINPUMP"].liquidity_flagged is True
    assert div_map["THINPUMP"].market_quality == "LOW_LIQUIDITY_THIN_BOOK"
    assert div_map["LIQCRASH"].market_quality == "TRUSTED_LIQUIDITY"
    assert div_map["LIQCRASH"].divergence_type == "UNDERPERFORM_OPPOSITE"
    assert any("thin-book" in w.lower() for w in res.warnings)
    assert any("not imply tradable" in lim.lower() for lim in res.limitations)

    # Missing BTC benchmark skips btc_divergences cleanly without fabricating zero
    no_btc_handlers = common_handlers()
    no_btc_handlers["/v3/cryptocurrency/listings/latest"] = {
        "data": [*peers, liq_crash],
        "status": STATUS,
    }
    res_no_btc = await detect_market_anomalies(
        DetectAnomaliesInput(universe_size=50), deps=envelope_deps(Scripted(no_btc_handlers))[0]
    )
    assert res_no_btc.data.btc_divergences == []
    assert any("btc 24h benchmark" in lim.lower() for lim in res_no_btc.limitations)

    # Sample below MIN_ANOMALY_SAMPLE (too small universe): INSUFFICIENT_DATA cleanly
    small_handlers = common_handlers()
    small_handlers["/v3/cryptocurrency/listings/latest"] = {
        "data": [btc, peers[0]],
        "status": STATUS,
    }
    res_small = await detect_market_anomalies(
        DetectAnomaliesInput(universe_size=10), deps=envelope_deps(Scripted(small_handlers))[0]
    )
    assert res_small.data.volume_mcap_outliers == []
    assert res_small.data.price_change_outliers == []


@pytest.mark.asyncio
async def test_phase4_universe_classification_weights_and_outcome_survivorship() -> None:
    # 1. Never infer tokenized equity solely from 'X'/'B' suffix when tags/name are native crypto
    assert (
        classify_asset_universe(["layer-1"], symbol="SPACEX", name="SpaceX Chain")
        == "native_crypto"
    )
    assert classify_asset_universe(["rwa"], symbol="PAXG", name="PAX Gold") == "native_crypto"
    assert (
        classify_asset_universe(["defi"], symbol="BTC3L", name="3X Long Bitcoin Token")
        == "leveraged_token"
    )
    assert (
        classify_asset_universe(["rwa"], symbol="NVDAX", name="NVIDIA xStock")
        == "tokenized_equity_rwa"
    )

    # 2. Hidden gems weight normalization & invalid rejection
    weights = normalize_factor_weights({"a": 3.0, "b": 1.0})
    assert math.isclose(sum(weights.values()), 100.0, abs_tol=1e-9)
    assert math.isclose(weights["a"], 75.0, abs_tol=1e-9)
    for bad in [{"a": -0.1, "b": 1.0}, {"a": float("nan"), "b": 1.0}, {"a": 0.0, "b": 0.0}]:
        with pytest.raises(ValueError):
            normalize_factor_weights(bad)

    # 3. Outcome evaluation denominator, zero-return preservation (0.0%), & survivorship caveat
    store = MemoryHiddenGemStore()
    now_ts = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    svc = HiddenGemService(
        store=store,
        deps=ServiceDeps(
            gateway=Scripted(common_handlers()),
            evidence=MemoryEvidence(),
            assets=envelope_deps(Scripted(common_handlers()))[0].assets,
            sectors=SectorBook(),
            capabilities=CapabilityMap(),
            now=lambda: now_ts,
        ),
    )
    uid = "user_phase4_audit"
    assets = await store.upsert_assets(
        [
            {"canonical_provider_id": f"cmc:{9100 + i}", "symbol": f"G{i}", "name": f"Gem {i}"}
            for i in range(4)
        ]
    )
    snaps = await store.insert_snapshots(
        [
            {
                "asset_id": assets[f"cmc:{9100 + i}"],
                "price": 1.0,
                "market_cap": 10e6,
                "volume_24h": 1e6,
                "source_timestamp": (now_ts - timedelta(days=10)).isoformat(),
            }
            for i in range(4)
        ]
    )
    run = await store.create_scan_run(
        {
            "user_id": uid,
            "status": "COMPLETED",
            "discovery_track": "EARLY",
            "trading_horizon": "SWING",
        }
    )
    await store.persist_scan_outputs(
        user_id=uid,
        scan_run_id=str(run["id"]),
        candidates=[
            {
                "scan_run_id": run["id"],
                "asset_id": assets[f"cmc:{9100 + i}"],
                "market_snapshot_id": snaps[assets[f"cmc:{9100 + i}"]],
                "canonical_provider_id": f"cmc:{9100 + i}",
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "adjusted_score": 80.0 - i,
                "valid_weight_coverage": 1.0,
            }
            for i in range(4)
        ],
        evidence_by_key={},
        rejections=[],
        history_rows=[],
        checkpoints=[
            # 0: positive matured (+12%)
            {
                "user_id": uid,
                "asset_id": assets["cmc:9100"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "ret_7d": 0.12,
                "rel_btc_7d": 0.05,
                "mae_30d": 0.0,
                "entry_observed_at": (now_ts - timedelta(days=10)).isoformat(),
            },
            # 1: exact 0.0% flat matured (must NOT be dropped by `or` falsiness!)
            {
                "user_id": uid,
                "asset_id": assets["cmc:9101"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "ret_7d": 0.0,
                "rel_btc_7d": 0.0,
                "mae_30d": 0.0,
                "entry_observed_at": (now_ts - timedelta(days=10)).isoformat(),
            },
            # 2: still pending T+7d maturity
            {
                "user_id": uid,
                "asset_id": assets["cmc:9102"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "entry_observed_at": (now_ts - timedelta(days=2)).isoformat(),
            },
            # 3: invalidated / delisted before maturity
            {
                "user_id": uid,
                "asset_id": assets["cmc:9103"],
                "discovery_track": "EARLY",
                "trading_horizon": "SWING",
                "score_version": "v1.3.0",
                "effective_tier": "BASIC",
                "invalidated_at": (now_ts - timedelta(days=5)).isoformat(),
                "entry_observed_at": (now_ts - timedelta(days=10)).isoformat(),
            },
        ],
        alerts=[],
        explanation_builder=lambda _c, _e: {},
        explain_keys=set(),
    )

    q = await svc.get_quality_stats_envelope(
        uid, HiddenGemQualityStatsInput(), evidence_writer=MemoryEvidence()
    )
    assert q.status == EvidenceStatus.PARTIAL
    assert q.data.total_tracked == 4
    assert q.data.matured_evaluated_7d_count == 2  # +0.12 AND 0.0 both included!
    assert q.data.pending_7d_count == 1
    assert q.data.invalidated_count == 1
    assert q.data.rows[0].positive_7d_rate == pytest.approx(0.5)
    assert q.data.rows[0].mean_mae_30d is None
    assert q.data.rows[0].matured_30d_count == 0
    assert q.data.matured_30d_count == 0
    assert any("SURVIVORSHIP_AND_INCOMPLETE_WINDOW_CAVEAT" in w for w in q.warnings)
    assert (q.methodology.parameters or {})["outcome_denominator"] == (
        "matured_non_invalidated_evaluated_7d"
    )


@pytest.mark.asyncio
async def test_phase5_historical_warehouse_gaps_lookahead_and_series_distinction() -> None:
    class DeniedOhlcvCaps(CapabilityMap):
        def allows(self, endpoint: str) -> bool:
            return "ohlcv" not in endpoint

    as_of_now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    # 1. Duplicate UTC timestamps + non-positive prices + irregular gaps (every 2nd day):
    #    30 spaced dates have ZERO consecutive 1-day pairs -> vol MUST stay None!
    sparse_rows: list[DailyCloseRow] = []
    for idx in range(30):
        day = date(2026, 9, 1) + timedelta(days=idx * 2)  # 2-day spacing -> gap_days == 2
        sparse_rows.append(
            DailyCloseRow(
                cmc_id=1027,
                utc_date=day,
                close_price=1600.0 + idx * 10.0,
                market_cap=2e11,
                volume_24h=1e10,
                source=DAILY_CLOSE_SOURCE,
                observed_at=as_of_now,
            )
        )
    # Future-dated look-ahead row (> as_of_now.date() = 2026-11-29) MUST be excluded!
    sparse_rows.append(
        DailyCloseRow(
            cmc_id=1027,
            utc_date=date(2026, 12, 5),
            close_price=9999.0,
            market_cap=9e11,
            volume_24h=9e10,
            source=DAILY_CLOSE_SOURCE,
            observed_at=as_of_now + timedelta(days=6),
        )
    )
    # Direct causal drawdown & duplicate-day unit checks
    dedup_series = utc_daily_close(
        [
            (datetime(2026, 11, 1, 1, 0, tzinfo=UTC), 100.0),
            (datetime(2026, 11, 1, 23, 0, tzinfo=UTC), 120.0),  # later intraday wins
            (datetime(2026, 11, 2, 12, 0, tzinfo=UTC), 0.0),  # invalid non-positive dropped
            (datetime(2026, 11, 2, 13, 0, tzinfo=UTC), -5.0),  # invalid negative dropped
            (datetime(2026, 11, 3, 23, 0, tzinfo=UTC), 90.0),  # gap=2 from Nov 1 -> no return!
        ]
    )
    assert len(dedup_series) == 2
    assert float(dedup_series.iloc[0]) == pytest.approx(120.0)
    assert log_returns(dedup_series).empty
    assert maximum_drawdown(dedup_series) == pytest.approx(-0.25)

    deps_sparse = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=envelope_deps(Scripted(common_handlers()))[0].assets,
        sectors=SectorBook(),
        capabilities=DeniedOhlcvCaps(),
        now=lambda: as_of_now,
        daily_closes=MemoryDailyCloseStore(sparse_rows),
    )
    res_sparse = await get_historical_performance(
        HistoricalPerformanceInput(symbol="ETH", count=30), deps=deps_sparse
    )
    assert res_sparse.status == EvidenceStatus.PARTIAL
    assert res_sparse.evidence.data_mode == DataMode.VERIFIED_SNAPSHOT_FALLBACK
    assert res_sparse.data.annualized_volatility is None
    assert (res_sparse.methodology.parameters or {})["consecutive_return_observations"] == 0
    assert (res_sparse.methodology.parameters or {})["look_ahead_bias_guarded"] is True
    assert any("look-ahead guard" in lim.lower() for lim in res_sparse.limitations)
    assert any(
        "non-consecutive calendar transition" in lim.lower() for lim in res_sparse.limitations
    )
    assert any("not official coinmarketcap ohlcv" in lim.lower() for lim in res_sparse.limitations)


@pytest.mark.asyncio
async def test_phase7_mcp_contract_14_tools_schemas_and_error_safety() -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    tools = await mcp.list_tools()
    assert len(tools) == 14
    registered_names = {t.name for t in tools}
    for t in tools:
        assert t.description and len(t.description) > 20
        assert t.output_schema is not None
        assert "properties" in t.input_schema

    install_budget_controller(
        BudgetController(
            quota_profile="basic",
            monthly_budget=10_000,
            store=MemoryBudgetStore(),
            now=lambda: datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
        )
    )
    caps = await get_capabilities(deps=envelope_deps(Scripted(common_handlers()))[0])
    cap_names = {item.name for item in caps.data.tools}
    assert cap_names == registered_names

    # Unscoped call to user-scoped hidden gem tool fails safely with ToolError (not traceback leak)
    with pytest.raises(ToolError):
        await mcp.call_tool("list_hidden_gem_candidates", {})

    # Invalid input parameter rejects via ToolError cleanly
    with pytest.raises(ToolError):
        await mcp.call_tool("compare_assets", {"symbols": ["BTC"]})


@pytest.mark.asyncio
async def test_v12_canonical_resolver_distinguishes_map_fallback_from_symbol_not_found() -> None:
    handlers = common_handlers()

    def map_handler(params):
        sym = str((params or {}).get("symbol") or "").upper()
        if "OPG" in sym:
            return {
                "status": STATUS,
                "data": [{"id": 99123, "symbol": "OPG", "rank": 420}],
            }
        return {"status": STATUS, "data": []}

    def quotes_handler(params):
        ids_param = str((params or {}).get("id") or "")
        data: dict[str, object] = {}
        if "99123" in ids_param:
            data["99123"] = coin(
                99123, "OPG", 12.0, market_cap=80_000_000.0, volume=4_000_000.0, tags=["ai"]
            )
        if "1" in ids_param.split(","):
            data["1"] = coin(1, "BTC", 2.0, market_cap=1.8e12, volume=3e10, tags=["layer-1"])
        return {"status": STATUS, "data": data}

    handlers["/v1/cryptocurrency/map"] = map_handler
    handlers["/v3/cryptocurrency/quotes/latest"] = quotes_handler
    deps, _ = envelope_deps(Scripted(handlers))

    opg_res = await analyze_asset(AnalyzeAssetInput(symbol="OPG"), deps=deps)
    assert opg_res.data.cmc_id == 99123
    assert opg_res.data.price is not None
    assert any("ASSET_NOT_IN_INTERNAL_UNIVERSE" in lim for lim in opg_res.limitations)
    assert "OPG was not found in market_assets" not in opg_res.limitations

    missing_res = await analyze_asset(AnalyzeAssetInput(symbol="NOPECOIN"), deps=deps)
    assert missing_res.data.cmc_id is None
    assert missing_res.status == EvidenceStatus.INSUFFICIENT_DATA
    assert any("SYMBOL_NOT_FOUND" in lim for lim in missing_res.limitations)


def test_v12_hidden_gems_separated_dimensions_and_liquidity_gating() -> None:
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    bench = BenchmarkDistribution(
        sample_size=50,
        rs_btc_7d=(0.0,),
        rs_btc_30d=(0.0,),
        rs_eth_7d=(0.0,),
        return_24h=(0.0,),
        return_7d=(0.0,),
        return_30d=(0.0,),
        momentum_accel=(0.0,),
    )
    liquid_winner = SnapshotInput(
        canonical_provider_id="2001",
        symbol="LIQWIN",
        name="Liquid Winner",
        identity_status="VERIFIED",
        tags=("ai-big-data",),
        source_timestamp=now,
        price=2.5,
        market_cap=120_000_000.0,
        volume_24h=18_000_000.0,
        return_24h=4.5,
        return_7d=18.0,
        return_30d=35.0,
        rs_btc_7d=15.0,
        rs_btc_30d=25.0,
        rs_eth_7d=14.0,
        date_added=now - timedelta(days=240),
        num_market_pairs=25,
    )
    hist_ok = HistoricalIndicators(
        daily_bar_count=30,
        bars_4h_count=0,
        has_ohlcv_candles=True,
        has_4h_candles=False,
        ema_20_daily=2.1,
        ema_50_daily=1.9,
        ema_200_daily=1.6,
        rsi_14_daily=62.0,
        daily_sigma_30d=0.04,
        annualized_vol_30d=0.76,
        volume_median_30d=8_000_000.0,
        atr_14_daily=0.15,
        adx_14_daily=28.0,
        ext_atr_daily=1.1,
        higher_high_higher_low=True,
    )
    scored_ok = score_candidate(
        liquid_winner,
        bench,
        now=now,
        track="EARLY",
        horizon="SWING",
        profile="BASIC_CAPABILITY_PROFILE",
        regime="RANGE_CONSOLIDATION",
        historical=hist_ok,
    )
    assert scored_ok.momentum_score is not None and scored_ok.momentum_score >= 65.0
    assert scored_ok.tradeability_score is not None and scored_ok.tradeability_score >= 55.0
    assert scored_ok.risk_score is not None and 0.0 <= scored_ok.risk_score <= 100.0
    assert scored_ok.decision_band == "QUALIFIED_CANDIDATE"

    # Without historical coverage, missing risk remains None -> INSUFFICIENT_DATA
    scored_no_hist = score_candidate(
        liquid_winner,
        bench,
        now=now,
        track="EARLY",
        horizon="SWING",
        profile="BASIC_CAPABILITY_PROFILE",
        regime="RANGE_CONSOLIDATION",
    )
    assert scored_no_hist.risk_score is None
    assert scored_no_hist.decision_band == "INSUFFICIENT_DATA"

    thin_pump = SnapshotInput(
        canonical_provider_id="2002",
        symbol="THINPUMP",
        name="Thin Pump",
        identity_status="VERIFIED",
        tags=("memes",),
        source_timestamp=now,
        price=1.2,
        market_cap=40_000_000.0,
        volume_24h=10_000.0,
        return_24h=40.0,
        return_7d=85.0,
        return_30d=120.0,
        rs_btc_7d=80.0,
        rs_btc_30d=110.0,
        rs_eth_7d=75.0,
        date_added=now - timedelta(days=120),
        num_market_pairs=2,
    )
    scored_thin = score_candidate(
        thin_pump,
        bench,
        now=now,
        track="EARLY",
        horizon="SWING",
        profile="BASIC_CAPABILITY_PROFILE",
        regime="RANGE_CONSOLIDATION",
        historical=hist_ok,
    )
    assert scored_thin.decision_band == "LIQUIDITY_RESTRICTED"

    # Retroactive helper derives dimensions identically from persisted dict JSON
    comp_dict = {
        k: {
            "score": v.score,
            "base_weight": v.base_weight,
            "effective_weight": v.effective_weight,
            "quality_status": v.quality_status,
        }
        for k, v in scored_ok.components.items()
    }
    m_s, t_s, r_s, d_b = derive_dimension_scores(
        comp_dict,
        penalties=[{"code": p.code, "points": p.points} for p in scored_ok.penalties],
        eligibility_status=scored_ok.eligibility_status,
        valid_weight_coverage=scored_ok.valid_weight_coverage,
    )
    assert m_s == scored_ok.momentum_score
    assert t_s == scored_ok.tradeability_score
    assert r_s == scored_ok.risk_score
    assert d_b == scored_ok.decision_band


def test_v12_derivatives_venue_concentration_and_funding_counts() -> None:
    pairs = [
        _deriv_pair(201, 10, "Binance", oi=600e6, funding_rate=0.0001),
        _deriv_pair(202, 11, "OKX", oi=250e6, funding_rate=0.0002),
        _deriv_pair(203, 12, "Bybit", oi=100e6, funding_rate=None),
        _deriv_pair(204, 13, "Deribit", oi=50e6, funding_rate=0.00015),
    ]
    parsed = parse_derivatives_pairs(
        {"data": {"num_market_pairs": 4, "market_pairs": pairs}},
        "USD",
        expected_symbol="ETH",
    )
    # 600*0.0001 + 250*0.0002 + 50*0.00015, weighted by included OI. Not an 8h rate.
    assert parsed.funding_rate == pytest.approx(0.00013055555555555555)
    assert any("not normalized" in note.lower() for note in parsed.limitations)
    assert parsed.venue_count == 4
    assert parsed.top1_venue_oi_share_pct == pytest.approx(60.0)
    assert parsed.top3_venue_oi_share_pct == pytest.approx(95.0)
    # 60^2 + 25^2 + 10^2 + 5^2 = 3600 + 625 + 100 + 25 = 4350.0
    assert parsed.venue_hhi == pytest.approx(4350.0)
    assert parsed.funding_observations_count == 3
    assert parsed.funding_missing_count == 1
