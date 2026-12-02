"""Phase 1 (P0) verification & regression tests for CoinTrac Remediation V1.1."""

from __future__ import annotations

import math
from datetime import UTC, datetime

import pytest
from tests.test_services import STATUS, Scripted, coin, common_handlers, envelope_deps

from app.adapters.normalizer import parse_derivatives_pairs
from app.mcp.server import mcp
from app.quant.hidden_gems import (
    HIDDEN_GEM_SCORE_VERSION,
    normalize_factor_weights,
    resolve_scoring_weights,
)
from app.quant.screening import classify_asset_universe
from app.schemas.tools import DerivativesAnalysisInput, DetectAnomaliesInput, ScanMoversInput
from app.services.budget import (
    BudgetController,
    MemoryBudgetStore,
    UsageEvent,
    install_budget_controller,
)
from app.services.intelligence import (
    analyze_derivatives,
    detect_market_anomalies,
    get_capabilities,
    scan_market_movers,
)


def _listing(
    cid: int,
    symbol: str,
    name: str,
    *,
    tags: list[str] | None,
    price: float = 10.0,
    mcap: float = 200_000_000.0,
    vol: float = 20_000_000.0,
    c24: float = 4.0,
    c7: float = 15.0,
    c30: float = 20.0,
    c60: float = 25.0,
) -> dict[str, object]:
    row = coin(
        cid,
        symbol,
        c24,
        change_7d=c7,
        change_30d=c30,
        market_cap=mcap,
        volume=vol,
        tags=tags,
    )
    row["name"] = name
    q = row["quote"]["USD"]  # type: ignore[index]
    q["price"] = price
    q["percent_change_60d"] = c60
    if tags is None:
        row.pop("tags", None)
    return row


def _perp_pair(
    market_id: int,
    exchange_id: int,
    exchange_name: str,
    *,
    pair_symbol: str = "ETH/USDT",
    category: str = "perpetual",
    price: float = 1644.50,
    vol: float = 2_000_000_000.0,
    oi: float = 500_000_000.0,
    funding: float = 0.00005,
    index_price: float = 1644.50,
    index_basis: float = 0.0,
    outlier: bool = False,
    exclusions: list[str] | None = None,
    last_updated: str = "2026-11-29T05:21:16.000Z",
) -> dict[str, object]:
    return {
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
                "volume_24h": vol,
                "open_interest": oi,
                "funding_rate": funding,
                "index_price": index_price,
                "index_basis": index_basis,
                "last_updated": last_updated,
            }
        ],
    }


# ---------------------------------------------------------------------------
# P0-1: Crypto Universe Contamination
# ---------------------------------------------------------------------------


def test_p0_1_universe_classification_avoids_suffix_false_positives() -> None:
    assert classify_asset_universe(["tokenized-stock"], symbol="NVDAB", name="NVIDIA") == (
        "tokenized_equity_rwa"
    )
    assert classify_asset_universe(
        ["rwa", "real-world-assets"], symbol="SPCXB", name="SPX500 Tokenized ETF"
    ) == ("tokenized_equity_rwa")
    assert classify_asset_universe([], symbol="AAPLX", name="Apple xStock") == (
        "tokenized_equity_rwa"
    )
    assert classify_asset_universe([], symbol="NVDAX", name="NVIDIA Tokenized Stock") == (
        "tokenized_equity_rwa"
    )
    assert classify_asset_universe(["rwa"], symbol="BackedNVDA", name="Backed NVIDIA") == (
        "tokenized_equity_rwa"
    )
    # Valid native crypto / exchange tokens ending in B or X MUST NOT trigger equity false positive
    assert classify_asset_universe(["layer-1", "smart-contracts"], symbol="BNB", name="BNB") == (
        "native_crypto"
    )
    assert classify_asset_universe(["centralized-exchange"], symbol="OKB", name="OKB") == (
        "exchange_token"
    )
    assert classify_asset_universe(["defi", "derivatives"], symbol="GMX", name="GMX") == (
        "native_crypto"
    )
    assert classify_asset_universe(["layer-1"], symbol="AVAX", name="Avalanche") == (
        "native_crypto"
    )
    # Unknown / missing tags must remain "unknown" (never silently upgraded to native_crypto)
    assert classify_asset_universe(None, symbol="OKB", name="OKB") == "unknown"
    assert classify_asset_universe([], symbol="MYSYM", name="Mystery Token") == "unknown"


async def test_p0_1_scan_movers_and_anomalies_exclude_tokenized_equities_by_default() -> None:
    sample_rows = [
        _listing(1, "BTC", "Bitcoin", tags=["pow"], price=60000.0, c24=-1.0, c7=0.5),
        _listing(1839, "BNB", "BNB", tags=["layer-1"], price=600.0, c24=2.0, c7=8.0),
        _listing(3897, "OKB", "OKB", tags=["centralized-exchange"], price=80.0, c24=1.1, c7=6.0),
        _listing(11857, "GMX", "GMX", tags=["defi"], price=20.0, c24=3.0, c7=18.0),
        _listing(99001, "NVDAB", "NVIDIA Backed Stock", tags=["tokenized-stock"], c24=5.0, c7=35.0),
        _listing(
            99002,
            "SOXLB",
            "Semiconductor Bull 3x ETF",
            tags=["tokenized-etf"],
            c24=9.0,
            c7=40.0,
        ),
        _listing(99003, "NVDAX", "NVIDIA xStock", tags=["rwa"], c24=4.5, c7=25.0),
        _listing(99004, "LEV3", "3X Long BTC Token", tags=["leveraged-tokens"], c24=7.0, c7=30.0),
        _listing(99005, "MYST", "Mystery Asset", tags=None, c24=2.5, c7=10.0),
        _listing(99006, "ETH", "Ethereum", tags=["layer-1"], price=1650.0, c24=-0.8, c7=1.0),
        _listing(99007, "SOL", "Solana", tags=["layer-1"], price=71.0, c24=-1.2, c7=2.0),
        _listing(99008, "LINK", "Chainlink", tags=["defi"], price=12.0, c24=1.5, c7=5.0),
        _listing(
            99009,
            "USDT",
            "Tether",
            tags=["stablecoin", "usd-stablecoin"],
            price=1.0,
            c24=0.0,
            c7=0.0,
        ),
    ]
    handlers = common_handlers()
    handlers["/v3/cryptocurrency/listings/latest"] = lambda _p: {
        "data": sample_rows,
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))

    default_res = await scan_market_movers(ScanMoversInput(universe_size=50), deps=deps)
    default_syms = {m.symbol for m in default_res.data.movers}
    assert {"BNB", "OKB", "GMX", "MYST"} <= default_syms
    assert not (default_syms & {"NVDAB", "SOXLB", "NVDAX", "LEV3", "USDT"})
    params_meta = default_res.methodology.parameters or {}
    assert params_meta["excluded_tokenized_equities"] == 3
    assert params_meta["excluded_leveraged_tokens"] == 1
    assert params_meta["unknown_classification_retained"] >= 1

    opt_in_res = await scan_market_movers(
        ScanMoversInput(universe_size=50, include_tokenized_equities=True),
        deps=deps,
    )
    opt_in_syms = {m.symbol for m in opt_in_res.data.movers}
    assert {"NVDAB", "SOXLB", "NVDAX"} <= opt_in_syms

    # Anomalies universe also excludes tokenized equities
    # Include extreme crash on NVDAB vs native crash on MYST
    sample_rows[4]["quote"]["USD"]["percent_change_24h"] = 40.0  # NVDAB
    anom_res = await detect_market_anomalies(DetectAnomaliesInput(universe_size=50), deps=deps)
    div_syms = {d.symbol for d in anom_res.data.btc_divergences}
    assert "NVDAB" not in div_syms
    assert (anom_res.methodology.parameters or {})["excluded_tokenized_equities"] == 3


# ---------------------------------------------------------------------------
# P0-2: Derivatives Quality, Dislocation, Comparability & Exclusions
# ---------------------------------------------------------------------------


def test_p0_2_derivatives_comparability_dislocation_and_decomposition() -> None:
    payload = {
        "data": {
            "id": 1027,
            "symbol": "ETH",
            "num_market_pairs": 177,
            "market_pairs": [
                # 4 comparable clean ETH/USDT perpetuals around $1,644.50
                _perp_pair(1, 270, "Binance", price=1644.58, oi=4_001_000_000.0),
                _perp_pair(2, 294, "OKX", price=1643.50, oi=1_149_000_000.0),
                _perp_pair(3, 521, "Bybit", price=1644.40, oi=663_000_000.0),
                _perp_pair(4, 544, "MEXC", price=1644.50, oi=300_000_000.0),
                # Pair with upstream CMC exclusions=["price", "volume"]:
                # included in sampled OI & decomposed separately.
                _perp_pair(
                    5,
                    901,
                    "BTCC",
                    price=1644.33,
                    oi=3_995_000_000.0,
                    exclusions=["price", "volume"],
                ),
                # ASTX-style 2x price dislocation vs peer median even if index_basis == 0
                _perp_pair(
                    6,
                    902,
                    "ASTX",
                    price=3201.80,
                    index_price=3201.75,
                    index_basis=0.0,
                    oi=39_000_000.0,
                ),
                # OmniX-style perpetual index basis dislocation (+0.0636)
                _perp_pair(
                    7,
                    903,
                    "OmniX",
                    price=1644.53,
                    index_price=1756.14,
                    index_basis=0.0636,
                    oi=50_000_000.0,
                ),
                # KTX zero OI with high volume
                _perp_pair(8, 904, "KTX", price=1643.82, vol=680_000_000.0, oi=0.0),
                # Incompatible dated futures contract (>5% term premium) MUST NOT be rejected.
                _perp_pair(
                    9,
                    905,
                    "Deribit Futures",
                    pair_symbol="ETH/USD",
                    category="futures",
                    price=1790.00,
                    index_price=1644.50,
                    index_basis=0.088,
                    oi=200_000_000.0,
                ),
                # Comparable perp missing timestamp MUST NOT be rejected on raw price deviation.
                _perp_pair(
                    10,
                    906,
                    "NoTimestampVenue",
                    price=1820.00,
                    oi=10_000_000.0,
                    last_updated="",
                ),
            ],
        },
        "status": STATUS,
    }
    parsed = parse_derivatives_pairs(
        payload,
        currency="USD",
        expected_symbol="ETH",
        expected_cmc_id=1027,
    )
    clean_sum = (
        4_001_000_000.0
        + 1_149_000_000.0
        + 663_000_000.0
        + 300_000_000.0
        + 200_000_000.0
        + 10_000_000.0
    )
    cmc_excl_sum = 3_995_000_000.0
    expected_total_oi = clean_sum + cmc_excl_sum
    assert parsed.open_interest == pytest.approx(expected_total_oi, rel=1e-9)
    assert parsed.clean_open_interest == pytest.approx(clean_sum, rel=1e-9)
    assert parsed.cmc_excluded_venue_open_interest == pytest.approx(cmc_excl_sum, rel=1e-9)
    assert parsed.clean_open_interest + parsed.cmc_excluded_venue_open_interest == pytest.approx(
        parsed.open_interest, rel=1e-9
    )
    assert parsed.locally_excluded_open_interest == pytest.approx(89_000_000.0, rel=1e-9)
    assert parsed.open_interest_pairs_included == 7
    assert parsed.clean_oi_pair_count == 6
    assert parsed.cmc_excluded_venue_pair_count == 1
    assert parsed.locally_excluded_pair_count == 3  # ASTX, OmniX, KTX

    by_name = {p["exchange_name"]: p for p in parsed.market_pairs}
    assert "price_dislocation_outlier" in by_name["ASTX"]["local_exclusions"]
    assert by_name["ASTX"]["included_in_open_interest"] is False
    assert "index_basis_outlier" in by_name["OmniX"]["local_exclusions"]
    assert by_name["OmniX"]["included_in_open_interest"] is False
    assert by_name["Deribit Futures"]["included_in_open_interest"] is True
    assert by_name["NoTimestampVenue"]["included_in_open_interest"] is True
    assert by_name["BTCC"]["cmc_source_exclusions"] == ["price", "volume"]
    assert by_name["BTCC"]["included_in_open_interest"] is True
    assert any("do not prove manipulation" in note for note in parsed.limitations)

    # Sensitivity test: raising threshold above 0.07 admits OmniX while keeping ASTX excluded
    relaxed = parse_derivatives_pairs(
        payload,
        currency="USD",
        expected_symbol="ETH",
        expected_cmc_id=1027,
        max_index_basis_abs=0.07,
    )
    assert relaxed.open_interest == pytest.approx(expected_total_oi + 50_000_000.0, rel=1e-9)


async def test_p0_2_analyze_derivatives_exposes_decomposition_and_sample_metadata() -> None:
    handlers = common_handlers()
    handlers["/v5/cryptocurrency/derivatives/market-pairs/list/latest"] = {
        "data": {
            "id": 1027,
            "symbol": "ETH",
            "num_market_pairs": 177,
            "market_pairs": [
                _perp_pair(1, 270, "Binance", oi=4_000_000_000.0),
                _perp_pair(2, 294, "OKX", oi=1_000_000_000.0),
                _perp_pair(3, 521, "Bybit", oi=1_000_000_000.0),
                _perp_pair(4, 901, "BTCC", oi=4_000_000_000.0, exclusions=["price", "volume"]),
            ],
        },
        "status": STATUS,
    }
    deps, _ = envelope_deps(Scripted(handlers))
    res = await analyze_derivatives(DerivativesAnalysisInput(symbol="ETH"), deps=deps)
    assert res.data.open_interest == pytest.approx(10_000_000_000.0)
    assert res.data.sampled_open_interest == pytest.approx(10_000_000_000.0)
    assert res.data.clean_open_interest == pytest.approx(6_000_000_000.0)
    assert res.data.cmc_excluded_venue_open_interest == pytest.approx(4_000_000_000.0)
    assert res.data.cmc_excluded_venue_oi_share_pct == pytest.approx(40.0)
    assert res.data.sample_limit == 25
    assert res.data.sample_selection_method == "cmc_v5_top_n_volume_ranked"
    assert any("HIGH_CMC_EXCLUSION_OI_SHARE" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# P0-3: Hidden Gems Weight Normalization
# ---------------------------------------------------------------------------


def test_p0_3_hidden_gems_weights_always_sum_to_100_and_reject_invalid() -> None:
    tracks = ("EARLY", "CONFIRMED")
    horizons = ("SHORT_TERM", "SWING")
    regimes = (
        "RISK_ON_ALTSEASON",
        "BTC_LED_EXPANSION",
        "RANGE_CONSOLIDATION",
        "RISK_OFF_STRESS",
        "UNKNOWN",
    )
    for track in tracks:
        for horizon in horizons:
            for regime in regimes:
                resolved = resolve_scoring_weights(track, horizon, regime)  # type: ignore[arg-type]
                assert math.isclose(sum(resolved.values()), 100.0, abs_tol=1e-6)
                assert all(v >= 0.0 and math.isfinite(v) for v in resolved.values())
    assert HIDDEN_GEM_SCORE_VERSION == "v1.3.1"

    for invalid in (
        {},
        {"a": -1.0, "b": 10.0},
        {"a": 0.0, "b": 0.0},
        {"a": float("nan"), "b": 10.0},
        {"a": float("inf"), "b": 10.0},
    ):
        with pytest.raises(ValueError):
            normalize_factor_weights(invalid)


# ---------------------------------------------------------------------------
# P0-4: MCP Capabilities Synchronized with All 14 Tools
# ---------------------------------------------------------------------------


async def test_p0_4_capabilities_matches_all_14_registered_mcp_tools() -> None:
    registered_names = {tool.name for tool in await mcp.list_tools()}
    deps, _ = envelope_deps(Scripted(common_handlers()))

    # Normal budget
    cap_normal = await get_capabilities(deps=deps)
    cap_map = {t.name: t for t in cap_normal.data.tools}
    assert set(cap_map) == registered_names
    assert len(cap_map) == 14
    for hg_tool in (
        "list_hidden_gem_candidates",
        "get_hidden_gem_detail",
        "get_hidden_gem_quality_stats",
    ):
        assert cap_map[hg_tool].execution_kind == "persisted_user_read_only"
        assert cap_map[hg_tool].requires_scoped_user is True
        assert cap_map[hg_tool].mode == "full"
        assert "persisted" in (cap_map[hg_tool].reason or "").lower()

    # Even under CUTOFF budget, persisted read-only Hidden Gems stay distinct from CMC fallback
    cutoff_store = MemoryBudgetStore(
        [
            UsageEvent(
                endpoint="/v3/cryptocurrency/listings/latest",
                credit_cost=100,
                created_at=datetime.now(UTC),
            )
        ]
    )
    cutoff_ctrl = BudgetController(
        quota_profile="basic",
        monthly_budget=100,
        store=cutoff_store,
    )
    install_budget_controller(cutoff_ctrl)
    try:
        cap_cutoff = await get_capabilities(deps=deps)
        cutoff_map = {t.name: t for t in cap_cutoff.data.tools}
        assert cutoff_map["scan_market_movers"].mode == "fallback"
        assert cutoff_map["list_hidden_gem_candidates"].mode == "full"
        assert (
            cutoff_map["list_hidden_gem_candidates"].execution_kind
            == "persisted_user_read_only"
        )
    finally:
        install_budget_controller(None)
