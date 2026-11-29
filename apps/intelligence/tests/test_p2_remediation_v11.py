"""Phase 3 (P2) verification & regression tests for CoinTrac Remediation V1.1."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import pytest
from tests.test_services import (
    BTC,
    ETH,
    NOW,
    STATUS,
    Book,
    Scripted,
    coin,
    common_handlers,
    envelope_deps,
)

from app.adapters.normalizer import parse_derivatives_pairs
from app.quant.metrics import (
    annualized_volatility,
    circulating_supply_pct,
    circulating_vs_total_supply_pct,
    compound_daily_rate_spread_7d_vs_30d,
    daily_rate_spread_7d_vs_30d,
    log_returns,
    utc_daily_close,
)
from app.quant.sectors import CAP_WEIGHT_OUTLIER_RULES, SECTOR_SIGNAL_RULES
from app.schemas.envelope import DataMode, EvidenceStatus
from app.schemas.tools import (
    AnalyzeAssetInput,
    AnalyzeMomentumInput,
    CompareAssetsInput,
    DerivativesAnalysisInput,
    HistoricalPerformanceInput,
    SectorRotationInput,
)
from app.services.daily_closes import DAILY_CLOSE_SOURCE, DailyCloseRow, MemoryDailyCloseStore
from app.services.evidence import MemoryEvidence
from app.services.intelligence import (
    CapabilityMap,
    SectorBook,
    ServiceDeps,
    analyze_asset,
    analyze_derivatives,
    analyze_momentum,
    analyze_sector_rotation,
    compare_assets,
    get_historical_performance,
)


def test_p2_1_daily_rate_spread_and_supply_math_units() -> None:
    # Linear spread vs compound geometric spread
    r7, r30 = 21.0, 30.0
    lin = daily_rate_spread_7d_vs_30d(r7, r30)
    comp = compound_daily_rate_spread_7d_vs_30d(r7, r30)
    assert lin is not None and math.isclose(lin, 2.0, abs_tol=1e-9)
    expected_comp = ((1.21 ** (1 / 7) - 1) * 100) - ((1.30 ** (1 / 30) - 1) * 100)
    assert comp is not None and math.isclose(comp, expected_comp, abs_tol=1e-9)

    # -100% or worse is non-positive gross factor -> compound returns None safely
    assert compound_daily_rate_spread_7d_vs_30d(-100.0, 10.0) is None
    assert compound_daily_rate_spread_7d_vs_30d(10.0, -100.0) is None
    assert compound_daily_rate_spread_7d_vs_30d(float("nan"), 10.0) is None

    # Supply ratio semantics: max_supply vs total_supply
    assert circulating_supply_pct(80.0, None) is None
    assert circulating_supply_pct(80.0, 0.0) is None
    assert math.isclose(circulating_vs_total_supply_pct(80.0, 100.0) or 0.0, 80.0, abs_tol=1e-9)
    assert circulating_vs_total_supply_pct(80.0, 0.0) is None


@pytest.mark.asyncio
async def test_p2_1_analyze_asset_compare_and_momentum_expose_methodology() -> None:
    eth_uncapped = dict(ETH)
    eth_uncapped["circulating_supply"] = 120_000_000.0
    eth_uncapped["total_supply"] = 120_000_000.0
    eth_uncapped["max_supply"] = None
    q_eth = dict(eth_uncapped["quote"]["USD"])  # type: ignore[index]
    q_eth["percent_change_7d"] = 14.0
    q_eth["percent_change_30d"] = 30.0
    eth_uncapped["quote"] = {"USD": q_eth}

    handlers = common_handlers()
    handlers["/v2/cryptocurrency/quotes/latest"] = {
        "data": {"1": BTC, "1027": eth_uncapped},
        "status": STATUS,
    }
    gateway = Scripted(handlers)
    deps, _ = envelope_deps(gateway)

    asset_res = await analyze_asset(AnalyzeAssetInput(symbol="ETH"), deps=deps)
    assert asset_res.data.circulating_supply_pct is None
    assert math.isclose(asset_res.data.circulating_vs_total_supply_pct or 0.0, 100.0, abs_tol=1e-6)
    assert any("max_supply" in lim for lim in asset_res.limitations)
    assert asset_res.methodology.parameters is not None
    assert "supply_metric_semantics" in asset_res.methodology.parameters

    cmp_res = await compare_assets(CompareAssetsInput(symbols=["ETH", "BTC"]), deps=deps)
    eth_cmp = next(a for a in cmp_res.data.assets if a.symbol == "ETH")
    assert eth_cmp.circulating_supply_pct is None
    assert math.isclose(eth_cmp.circulating_vs_total_supply_pct or 0.0, 100.0, abs_tol=1e-6)

    mom_res = await analyze_momentum(AnalyzeMomentumInput(symbols=["ETH"]), deps=deps)
    row = mom_res.data.assets[0]
    assert math.isclose(row.daily_rate_spread_7d_vs_30d_pct or 0.0, 1.0, abs_tol=1e-6)
    expected_comp = ((1.14 ** (1 / 7) - 1) * 100) - ((1.30 ** (1 / 30) - 1) * 100)
    assert math.isclose(
        row.compound_daily_rate_spread_7d_vs_30d_pct or 0.0, expected_comp, abs_tol=1e-6
    )
    assert mom_res.methodology.parameters is not None
    assert "daily_rate_spread_formulas" in mom_res.methodology.parameters


@pytest.mark.asyncio
async def test_p2_2_sector_volume_denominator_and_rotation_rules_disclosure() -> None:
    stable = coin(
        825, "USDT", 0.0, change_7d=0.0, change_30d=0.0, market_cap=1e11, volume=5.0e10,
        tags=["stablecoin"],
    )
    defi_coins = [
        coin(100 + i, f"DEFI{i}", 4.0 + i, change_7d=8.0, volume=1.0e8, tags=["defi"])
        for i in range(6)
    ]
    rwa_coins = [
        coin(200 + i, f"RWA{i}", 2.0, change_7d=4.0, volume=5.0e7, tags=["real-world-assets"])
        for i in range(2)
    ]
    handlers = common_handlers()
    handlers["/v1/cryptocurrency/listings/latest"] = {
        "data": [BTC, stable, *defi_coins, *rwa_coins],
        "status": STATUS,
    }
    gateway = Scripted(handlers)
    deps, _ = envelope_deps(gateway)

    res = await analyze_sector_rotation(SectorRotationInput(sectors=["defi", "rwa"]), deps=deps)
    assert res.methodology.parameters is not None
    assert (
        res.methodology.parameters["sector_volume_share_denominator"]
        == "top_200_listings_sum_including_stablecoins"
    )
    assert res.methodology.parameters["sector_signal_rules"] == SECTOR_SIGNAL_RULES
    assert res.methodology.parameters["cap_weight_outlier_rules"] == CAP_WEIGHT_OUTLIER_RULES
    assert any("including stablecoins" in lim for lim in res.limitations)

    by_slug = {s.sector_slug: s for s in res.data.sectors}
    assert by_slug["rwa"].constituent_count == 2
    assert by_slug["rwa"].rotation_signal == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_p2_3_derivatives_timestamp_spread_and_venues_skew() -> None:
    # Pair spread check: missing, malformed, mixed-tz (+00:00 vs +02:00 / Z), >10m spread
    payload = {
        "data": {
            "market_pairs": [
                {
                    "market_id": 1,
                    "market_pair_symbol": "ETH/USDT",
                    "category": "perpetual",
                    "outlier_detected": False,
                    "exclusions": [],
                    "exchange": {"exchange_id": 10, "exchange_name": "ExA", "exchange_slug": "exa"},
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 1650.0,
                            "volume_24h": 1e9,
                            "open_interest": 2e8,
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
                    "exchange": {"exchange_id": 20, "exchange_name": "ExB", "exchange_slug": "exb"},
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 1651.0,
                            "volume_24h": 9e8,
                            "open_interest": 1.5e8,
                            "last_updated": "2026-11-29T12:25:00+02:00",  # 10:25Z -> 25m spread!
                        }
                    ],
                },
                {
                    "market_id": 3,
                    "market_pair_symbol": "ETH/USDT",
                    "category": "perpetual",
                    "outlier_detected": False,
                    "exclusions": [],
                    "exchange": {"exchange_id": 30, "exchange_name": "ExC", "exchange_slug": "exc"},
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 1650.5,
                            "volume_24h": 8e8,
                            "open_interest": 1.2e8,
                            "last_updated": "not-a-timestamp",
                        }
                    ],
                },
            ]
        }
    }
    parsed = parse_derivatives_pairs(payload, "USD", expected_symbol="ETH")
    assert parsed.earliest_pair_timestamp == "2026-11-29T10:00:00+00:00"
    assert parsed.latest_pair_timestamp == "2026-11-29T10:25:00+00:00"
    assert parsed.pair_timestamp_spread_seconds == 1500.0
    assert any("DERIVATIVES_PAIR_TIMESTAMP_SPREAD" in w for w in parsed.warnings)
    assert any("malformed last_updated" in lim for lim in parsed.limitations)

    handlers = common_handlers()
    handlers["/v5/cryptocurrency/derivatives/market-pairs/list/latest"] = payload
    handlers["/v5/exchange/derivatives/list"] = {
        "data": {
            "total_count": 1,
            "exchanges": [
                {
                    "id": 10,
                    "name": "ExA",
                    "slug": "exa",
                    "num_market_pairs": 120,
                    "exchange_score": 8.5,
                    "liquidity_score": 0.9,
                    "volume_24h": 5e9,
                    "open_interest": 1e9,
                    "last_updated": "2026-11-29T10:40:00Z",  # 15m after 10:25Z
                }
            ],
        },
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))
    deriv = await analyze_derivatives(DerivativesAnalysisInput(symbol="ETH"), deps=deps)
    assert deriv.data.pair_timestamp_spread_seconds == 1500.0
    assert deriv.data.venues_vs_pairs_skew_minutes == 15.0
    assert deriv.data.timestamp_warning is not None
    assert any("DERIVATIVES_VENUES_PAIRS_TIMESTAMP_SKEW" in w for w in deriv.warnings)
    assert deriv.methodology.parameters is not None
    assert deriv.methodology.parameters["max_timestamp_skew_minutes"] == 10.0


@pytest.mark.asyncio
async def test_p2_4_daily_close_warehouse_coverage_tier_guard_and_sqrt365() -> None:
    class DeniedOhlcvCaps(CapabilityMap):
        def allows(self, endpoint: str) -> bool:
            return "ohlcv" not in endpoint

    start_day = date(2026, 10, 20)
    # Only 10 days (<30 MIN_WAREHOUSE_DAYS): must remain TIER_RESTRICTED (never flip to OK)
    partial_rows = [
        DailyCloseRow(
            cmc_id=1027,
            utc_date=start_day + timedelta(days=i),
            close_price=1600.0 + i * 5.0,
            market_cap=2e11,
            volume_24h=1e10,
            source=DAILY_CLOSE_SOURCE,
            observed_at=NOW,
        )
        for i in range(10)
    ]
    deps_small = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=DeniedOhlcvCaps(),
        now=lambda: NOW,
        daily_closes=MemoryDailyCloseStore(partial_rows),
    )
    res_small = await get_historical_performance(
        HistoricalPerformanceInput(symbol="ETH", count=30), deps=deps_small
    )
    assert res_small.status == EvidenceStatus.TIER_RESTRICTED
    assert res_small.data.annualized_volatility is None

    # >=30 days (including an invalid <=0 price that should be filtered cleanly):
    # status becomes PARTIAL (not OK) with VERIFIED_SNAPSHOT_FALLBACK & exact sqrt(365) vol
    full_rows: list[DailyCloseRow] = []
    for i in range(32):
        day = start_day + timedelta(days=i)
        price = 1600.0 * (1.01 ** i if i % 2 == 0 else 0.995 ** i)
        full_rows.append(
            DailyCloseRow(
                cmc_id=1027,
                utc_date=day,
                close_price=price,
                market_cap=2e11,
                volume_24h=1e10,
                source=DAILY_CLOSE_SOURCE,
                observed_at=NOW,
            )
        )
        full_rows.append(
            DailyCloseRow(
                cmc_id=1,
                utc_date=day,
                close_price=60_000.0 + i * 250.0,
                market_cap=1.2e12,
                volume_24h=3e10,
                source=DAILY_CLOSE_SOURCE,
                observed_at=NOW,
            )
        )
    # Inject a corrupted non-positive row to ensure exclusion
    full_rows.append(
        DailyCloseRow(
            cmc_id=1027,
            utc_date=start_day + timedelta(days=33),
            close_price=0.0,
            market_cap=2e11,
            volume_24h=1e10,
            source=DAILY_CLOSE_SOURCE,
            observed_at=NOW,
        )
    )
    deps_full = ServiceDeps(
        gateway=Scripted(common_handlers()),
        evidence=MemoryEvidence(),
        assets=Book(),
        sectors=SectorBook(),
        capabilities=DeniedOhlcvCaps(),
        now=lambda: NOW,
        daily_closes=MemoryDailyCloseStore(full_rows),
    )
    res_full = await get_historical_performance(
        HistoricalPerformanceInput(symbol="ETH", count=30), deps=deps_full
    )
    assert res_full.status == EvidenceStatus.PARTIAL
    assert res_full.evidence.data_mode == DataMode.VERIFIED_SNAPSHOT_FALLBACK
    assert res_full.data.overlap_days == 30
    assert res_full.data.annualized_volatility is not None
    expected_series = utc_daily_close(
        [
            (datetime(r.utc_date.year, r.utc_date.month, r.utc_date.day, tzinfo=UTC), r.close_price)
            for r in full_rows
            if r.cmc_id == 1027 and r.close_price > 0
        ][:30]
    )
    # MemoryDailyCloseStore returns most recent 30 rows descending->sorted
    latest_30 = [
        (datetime(r.utc_date.year, r.utc_date.month, r.utc_date.day, tzinfo=UTC), r.close_price)
        for r in full_rows
        if r.cmc_id == 1027 and r.close_price > 0
    ][-30:]
    expected_vol = annualized_volatility(log_returns(utc_daily_close(latest_30)))
    assert expected_vol is not None and not expected_series.empty
    assert math.isclose(res_full.data.annualized_volatility, expected_vol, abs_tol=1e-9)
    assert any("survivorship" in lim.lower() for lim in res_full.limitations)
