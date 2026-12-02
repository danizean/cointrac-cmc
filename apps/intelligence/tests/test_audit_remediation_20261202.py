"""Regressions for the 2026-12-02 CoinTrac audit: labels must match the numbers."""

from datetime import UTC, datetime

import pytest

from app.adapters.normalizer import keyed_assets, quote_of, tag_labels
from app.quant.hidden_gems import (
    FilterPreset,
    SnapshotInput,
    candidate_list_sort_key,
    derive_dimension_scores,
    evaluate_hard_gates,
    normalize_score_version,
)
from app.quant.metrics import (
    arithmetic_rs_from_geometric,
    geometric_relative_strength,
    relative_strength,
)
from app.quant.sectors import classify_rotation_signal
from app.schemas.tools import AnalyzeAssetInput, CompareAssetsInput
from app.services.evidence import CallRecord, summarize_calls


def test_rotation_labels_follow_excess_not_absolute_medians() -> None:
    assert (
        classify_rotation_signal(
            -0.317, 4.2, 40.0, excess_24h=0.286, excess_7d=0.75, sample_sufficient=True
        )
        == "LEADING"
    )
    assert (
        classify_rotation_signal(
            0.1, -2.0, 55.0, excess_24h=0.09, excess_7d=-2.35, sample_sufficient=True
        )
        == "GAINING_MOMENTUM"
    )
    assert (
        classify_rotation_signal(
            -1.0, -2.0, 30.0, excess_24h=-0.4, excess_7d=-1.2, sample_sufficient=True
        )
        == "LAGGING"
    )


def test_blocked_endpoint_is_skipped_and_cache_is_not_a_call() -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    summary = summarize_calls(
        [
            CallRecord(
                "/v2/cryptocurrency/ohlcv/historical",
                error="blocked",
                error_category="tier_restricted",
                network_dispatched=False,
            )
        ],
        now,
    )
    assert summary.endpoints == []
    assert summary.endpoints_skipped == ["/v2/cryptocurrency/ohlcv/historical"]
    assert any("no request was sent" in note.lower() for note in summary.limitations)


def test_v3_quote_array_and_tag_objects_are_readable() -> None:
    asset = {
        "tags": [{"slug": "stablecoin", "name": "Stablecoin"}, "mineable"],
        "quote": [
            {
                "id": 2781,
                "symbol": "USD",
                "price": 63120.95,
                "percent_change_24h": -1.19,
            }
        ],
    }
    assert quote_of(asset, "USD")["price"] == 63120.95
    assert tag_labels(asset["tags"]) == ["stablecoin", "mineable"]
    assert quote_of({"quote": {"USD": {"price": 1.0}}}, "usd")["price"] == 1.0


def test_v3_quote_map_keeps_symbol_collisions() -> None:
    payload = {
        "data": {
            "BTC": [{"id": 1, "symbol": "BTC"}],
            "2": {"id": 1027, "symbol": "ETH"},
        }
    }
    ids = [row["id"] for row in keyed_assets(payload)]
    assert ids == [1, 1027]


def test_sent_plan_denial_is_not_described_as_unsent() -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    summary = summarize_calls(
        [
            CallRecord(
                "/v5/cryptocurrency/ohlcv/historical",
                error="HTTP 403 CMC 1006 API_KEY_PLAN_NOT_AUTHORIZED",
                error_category="tier_restricted",
                network_dispatched=True,
            )
        ],
        now,
    )
    assert summary.endpoints == ["/v5/cryptocurrency/ohlcv/historical"]
    assert not any("no request was sent" in note.lower() for note in summary.limitations)


def test_unicode_symbol_is_accepted_and_ascii_is_still_normalized() -> None:
    assert AnalyzeAssetInput(symbol="哈基米").symbol == "哈基米"
    assert AnalyzeAssetInput(symbol="btc").symbol == "BTC"
    compared = CompareAssetsInput(symbols=["eth", "sol"])
    assert compared.symbols == ["ETH", "SOL"]


def test_rest_paths_accept_the_same_unicode_symbols_as_the_schema(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from app.api.deps import AuthContext, require_api_key
    from app.main import app
    from app.mcp.server import _sanitize_prompt_ticker_list
    from app.services import intelligence as workflows

    async def allow() -> AuthContext:
        return AuthContext(key_id="test", byok=None, surface="rest")

    async def stop(params, override_cmc_key=None):
        raise RuntimeError(params.symbol)

    monkeypatch.setattr(workflows, "analyze_asset", stop)
    monkeypatch.setattr(workflows, "get_historical_performance", stop)
    monkeypatch.setattr(workflows, "analyze_derivatives", stop)
    app.dependency_overrides[require_api_key] = allow
    try:
        client = TestClient(app, raise_server_exceptions=False)
        for path in (
            "/v1/intelligence/assets/哈基米",
            "/v1/intelligence/assets/哈基米/historical",
            "/v1/intelligence/assets/哈基米/derivatives",
        ):
            assert client.get(path).status_code == 500
        assert client.get("/v1/intelligence/assets/BTC_ETH").status_code == 422
    finally:
        app.dependency_overrides.pop(require_api_key, None)
    assert _sanitize_prompt_ticker_list("哈基米", "symbol", multiple=False) == "哈基米"
    assert _sanitize_prompt_ticker_list("btc,eth", "symbols", multiple=True) == "BTC, ETH"


def test_tokenized_etf_name_is_excluded_from_hidden_gems() -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    asset = SnapshotInput(
        canonical_provider_id="1",
        symbol="SOXLB",
        name="Semicon Bull 3X ETF Tokenized bStocks",
        identity_status="VERIFIED",
        tags=("rwa",),
        source_timestamp=now,
        price=10.0,
        market_cap=50_000_000.0,
        volume_24h=2_000_000.0,
    )
    reasons, _partial = evaluate_hard_gates(
        asset,
        now=now,
        track="EARLY",
        preset=FilterPreset(),
    )
    assert any(reason.code == "EXCLUDED_UNIVERSE" for reason in reasons)


def test_anti_chase_is_not_labeled_as_a_liquidity_restriction() -> None:
    _momentum, tradeability, _risk, band = derive_dimension_scores(
        {
            "relative_strength": {"score": 80, "quality_status": "OK"},
            "market_quality": {"score": 90, "quality_status": "OK"},
            "volume_activity": {"score": 88, "quality_status": "OK"},
        },
        eligibility_status="REJECTED",
        rejection_codes=("EARLY_7D_CEILING",),
    )
    assert tradeability is not None and tradeability >= 50
    assert band == "EXTENDED_REJECTED"


def test_candidate_order_keeps_rejected_behind_eligible() -> None:
    rows = [
        {"id": "a", "eligibility_status": "REJECTED", "adjusted_score": 90},
        {"id": "b", "eligibility_status": "ELIGIBLE", "adjusted_score": 40},
        {"id": "c", "eligibility_status": "WATCH", "adjusted_score": 70},
    ]
    ordered = sorted(rows, key=candidate_list_sort_key)
    assert [row["id"] for row in ordered] == ["b", "c", "a"]


def test_score_version_prefix_is_stripped() -> None:
    assert normalize_score_version("hg-v1.2.0") == "v1.2.0"
    assert normalize_score_version("v1.3.1") == "v1.3.1"


def test_arithmetic_rs_matches_the_mover_definition() -> None:
    asset_return = 43.350322907166
    btc_return = 1.228202694102
    geometric = geometric_relative_strength(asset_return, btc_return)
    assert geometric is not None
    arithmetic = arithmetic_rs_from_geometric(asset_return, geometric)
    assert arithmetic == pytest.approx(relative_strength(asset_return, btc_return))


@pytest.mark.asyncio
async def test_hidden_gems_list_candidates_handles_partial_runs_and_large_dedupe() -> None:
    from app.services.hidden_gem_store import MemoryHiddenGemStore
    from app.services.hidden_gems import HiddenGemService

    store = MemoryHiddenGemStore()
    user_id = "u-test-dedupe"
    run_row = await store.create_scan_run(
        {
            "user_id": user_id,
            "status": "PARTIAL",
            "discovery_track": "BOTH",
            "trading_horizon": "BOTH",
            "effective_tier": "BASIC",
            "evaluation_profile": "BASIC_CAPABILITY_PROFILE",
            "baseline_mode": "LIVE_SNAPSHOTS",
            "market_regime": "RISK_OFF_STRESS",
            "universe_requested": 400,
            "universe_scanned": 400,
            "candidates_discovered": 240,
            "candidates_eligible": 60,
            "candidates_rejected": 0,
            "cmc_credits_consumed": 1,
        }
    )
    run_id = str(run_row["id"])
    # Create 60 assets x 4 track/horizon combos = 240 rows (>200 raw rows)
    asset_ids = await store.upsert_assets(
        [
            {
                "canonical_provider": "coinmarketcap",
                "canonical_provider_id": str(1000 + idx),
                "symbol": f"TKN{idx}",
                "name": f"Token {idx}",
                "identity_status": "VERIFIED",
            }
            for idx in range(60)
        ]
    )
    snap_ids = await store.insert_snapshots(
        [
            {
                "asset_id": asset_ids[str(1000 + idx)],
                "ingest_batch_id": "batch-1",
                "price": 1.0,
                "market_cap": 50_000_000.0,
                "volume_24h": 5_000_000.0,
                "return_24h": 5.0,
                "return_7d": 10.0,
                "rs_btc_7d": 8.0,
                "source_timestamp": datetime(2026, 12, 2, tzinfo=UTC).isoformat(),
            }
            for idx in range(60)
        ]
    )
    for idx in range(60):
        asset_id = asset_ids[str(1000 + idx)]
        snap_id = snap_ids[asset_id]
        for track in ("EARLY", "CONFIRMED"):
            for horizon in ("SHORT_TERM", "SWING"):
                cand_id = f"cand-{idx:03d}-{track}-{horizon}"
                store.candidates[cand_id] = {
                    "id": cand_id,
                    "user_id": user_id,
                    "scan_run_id": run_id,
                    "asset_id": asset_id,
                    "market_snapshot_id": snap_id,
                    "discovery_track": track,
                    "trading_horizon": horizon,
                    "adjusted_score": 80.0 - (idx * 0.1),
                    "eligibility_status": "ELIGIBLE",
                    "confidence_level": "MEDIUM",
                    "classification": "EMERGING_CANDIDATE",
                    "valid_weight_coverage": 0.95,
                    "data_confidence": 80.0,
                    "signal_confidence": 80.0,
                    "liquidity_confidence": 75.0,
                    "liquidity_mode": "PROXY",
                    "score_version": "v1.3.1",
                }

    svc = HiddenGemService(store=store)
    deduped = await svc.list_candidates(user_id, deduplicate_by_asset=True, limit=60)
    assert len(deduped) == 60
    all_rows = await svc.list_candidates(user_id, deduplicate_by_asset=False, limit=240)
    assert len(all_rows) == 240

    # Rejected track with higher score must not overwrite an eligible track for the same asset
    picked = svc._deduplicate_candidate_rows(
        [
            {
                "id": "rej-early",
                "asset_id": "a1",
                "canonical_provider_id": "9999",
                "eligibility_status": "REJECTED",
                "adjusted_score": 92.0,
            },
            {
                "id": "elig-confirmed",
                "asset_id": "a1",
                "canonical_provider_id": "9999",
                "eligibility_status": "ELIGIBLE",
                "adjusted_score": 70.8,
            },
        ]
    )
    assert [row["id"] for row in picked] == ["elig-confirmed"]


@pytest.mark.asyncio
async def test_anomalies_non_usd_quote_converts_liquidity_floor() -> None:
    from tests.test_services import STATUS, Scripted, envelope_deps

    from app.schemas.tools import DetectAnomaliesInput
    from app.services.intelligence import detect_market_anomalies

    def btc_row(
        cid: int, sym: str, price_btc: float, vol_btc: float, mcap_btc: float, chg_24h: float
    ) -> dict[str, object]:
        return {
            "id": cid,
            "symbol": sym,
            "name": sym,
            "tags": ["layer-1"],
            "quote": {
                "BTC": {
                    "price": price_btc,
                    "volume_24h": vol_btc,
                    "market_cap": mcap_btc,
                    "percent_change_24h": chg_24h,
                }
            },
        }

    # Liquid coins in BTC: vol_btc = 1500 BTC (~$90M USD at $60k/BTC), vol/mcap = 0.15
    # One extreme high-turnover outlier (vol/mcap = 2.5, vol = 2500 BTC = $150M USD)
    # One genuinely illiquid outlier (vol = 0.5 BTC = $30k USD, vol/mcap = 0.00005)
    listings_btc = [
        btc_row(1, "BTC", 1.0, 500_000.0, 19_000_000.0, 0.0),
        btc_row(2, "ETH", 0.05, 100_000.0, 4_000_000.0, 1.0),
        btc_row(3, "SOL", 0.0025, 20_000.0, 1_000_000.0, 1.2),
        btc_row(4, "ADA", 0.00001, 5_000.0, 300_000.0, -0.5),
        btc_row(5, "AVAX", 0.0005, 4_000.0, 200_000.0, 0.4),
        btc_row(6, "LINK", 0.0003, 3_000.0, 180_000.0, 0.2),
        btc_row(7, "DOT", 0.0001, 2_500.0, 150_000.0, -0.3),
        btc_row(8, "SPIKE", 0.0002, 2_500.0, 1_000.0, 25.0),
        btc_row(9, "THIN", 0.0001, 0.5, 10_000.0, -1.0),
    ]
    handlers = {
        "/v3/cryptocurrency/listings/latest": lambda _p: {"data": listings_btc, "status": STATUS},
        "/v3/cryptocurrency/quotes/latest": lambda _p: {
            "data": {"1": {"id": 1, "symbol": "BTC", "quote": {"USD": {"price": 60_000.0}}}},
            "status": STATUS,
        },
    }
    deps, _ = envelope_deps(Scripted(handlers))
    env = await detect_market_anomalies(
        DetectAnomaliesInput(quote_currency="BTC", universe_size=50), deps=deps
    )
    vol_map = {h.symbol: h for h in env.data.volume_mcap_outliers}
    assert vol_map["SPIKE"].market_quality == "TRUSTED_LIQUIDITY"
    assert vol_map["SPIKE"].liquidity_flagged is False
    assert vol_map["THIN"].market_quality == "LOW_LIQUIDITY_THIN_BOOK"
    assert vol_map["THIN"].liquidity_flagged is True


def test_sector_cap_weight_scales_usd_thresholds_for_btc_quote() -> None:
    from app.quant.sectors import Constituent, aggregate_sector

    # At $60k/BTC, $120B cap = 2,000,000 BTC (>= 1M),
    # and $15M vol = 250 BTC (would fail <1000 if unscaled!)
    items = [
        Constituent(
            market_cap=2_000_000.0,
            volume_24h=250.0,
            percent_change_24h=4.0,
            percent_change_7d=8.0,
        ),
        *[
            Constituent(
                market_cap=10_000.0,
                volume_24h=500.0,
                percent_change_24h=1.0,
                percent_change_7d=2.0,
            )
            for _ in range(4)
        ],
    ]
    agg = aggregate_sector(
        items,
        market_volume_24h=100_000.0,
        min_constituents=5,
        usd_per_quote=60_000.0,
    )
    assert agg.outlier_excluded == 0
    assert agg.cap_weighted_change_24h_pct is not None and agg.cap_weighted_change_24h_pct > 3.5


@pytest.mark.asyncio
async def test_derivatives_non_usd_conversion_and_no_contradictory_funding_note() -> None:
    from tests.test_services import STATUS, Scripted, envelope_deps

    from app.adapters.normalizer import (
        parse_derivatives_exchanges,
        parse_derivatives_pairs,
        parse_market_wide_liquidations,
    )
    from app.schemas.tools import DerivativesAnalysisInput
    from app.services.intelligence import analyze_derivatives

    liq_payload = {
        "data": {
            "total_liquidations_usd": 240_000_000.0,
            "long_liquidations_usd": 160_000_000.0,
            "short_liquidations_usd": 80_000_000.0,
            "last_updated": "2026-12-02T16:00:00.000Z",
        },
        "status": STATUS,
    }
    # Standalone call without usd_per_quote must preserve USD label rather than stamping EUR
    unconverted_liq = parse_market_wide_liquidations(liq_payload, "EUR")
    assert unconverted_liq.quote_currency == "USD"
    assert unconverted_liq.total_24h == pytest.approx(240_000_000.0)

    pairs_payload = {
        "data": {
            "symbol": "SOL",
            "crypto_id": 5426,
            "num_market_pairs": 10,
            "market_pairs": [
                {
                    "market_id": 1001,
                    "category": "perpetual",
                    "market_pair_symbol": "SOL/USDT",
                    "outlier_detected": False,
                    "exclusions": [],
                    "exchange": {
                        "exchange_id": 270,
                        "exchange_name": "Binance",
                        "exchange_slug": "binance",
                    },
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 120.0,
                            "volume_24h": 1_200_000_000.0,
                            "open_interest": 600_000_000.0,
                            "last_updated": "2026-12-02T16:00:00.000Z",
                        }
                    ],
                    "exchange_reported_quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 120.0,
                            "funding_rate": 0.0001,
                            "open_interest": 600_000_000.0,
                            "last_updated": "2026-12-02T16:00:00.000Z",
                        }
                    ],
                },
                {
                    "market_id": 1002,
                    "category": "perpetual",
                    "market_pair_symbol": "SOL/USDT",
                    "outlier_detected": False,
                    "exclusions": [],
                    "exchange": {
                        "exchange_id": 521,
                        "exchange_name": "MSX",
                        "exchange_slug": "msx",
                    },
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 120.0,
                            "volume_24h": 60_000_000.0,
                            "open_interest": 0.0,
                            "last_updated": "2026-12-02T16:00:00.000Z",
                        }
                    ],
                    "exchange_reported_quotes": [],
                },
            ],
        },
        "status": STATUS,
    }
    venues_payload = {
        "data": {
            "total_count": 2,
            "exchanges": [
                {
                    "rank": 1,
                    "exchange_id": 270,
                    "exchange_name": "Binance",
                    "exchange_slug": "binance",
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "open_interest_usd": 12_000_000_000.0,
                            "derivative_volume_usd": 48_000_000_000.0,
                            "last_updated": "2026-12-02T16:00:00.000Z",
                        }
                    ],
                }
            ],
        },
        "status": STATUS,
    }

    parsed_pairs = parse_derivatives_pairs(
        pairs_payload, "EUR", expected_symbol="SOL", usd_per_quote=1.2
    )
    assert parsed_pairs.quote_currency == "EUR"
    assert parsed_pairs.open_interest == pytest.approx(500_000_000.0)
    assert parsed_pairs.funding_rate == pytest.approx(0.0001)
    assert not any("not aggregated (left null)" in lim for lim in parsed_pairs.limitations)

    parsed_venues = parse_derivatives_exchanges(venues_payload, "EUR", usd_per_quote=1.2)
    assert parsed_venues.quote_currency == "EUR"
    assert parsed_venues.total_open_interest == pytest.approx(10_000_000_000.0)

    def _quotes_handler(params: dict[str, object]) -> dict[str, object]:
        convert = str(params.get("convert", "USD")).upper()
        if convert == "EUR":
            return {
                "data": {"1": {"id": 1, "symbol": "BTC", "quote": {"EUR": {"price": 75_000.0}}}},
                "status": STATUS,
            }
        return {
            "data": {"1": {"id": 1, "symbol": "BTC", "quote": {"USD": {"price": 90_000.0}}}},
            "status": STATUS,
        }

    handlers = {
        "/v3/cryptocurrency/listings/latest": lambda _p: {
            "data": [
                {"id": 1, "symbol": "BTC", "quote": {"USD": {"price": 90_000.0}}},
                {"id": 5426, "symbol": "SOL", "quote": {"USD": {"price": 120.0}}},
            ],
            "status": STATUS,
        },
        "/v3/cryptocurrency/quotes/latest": _quotes_handler,
        "/v5/cryptocurrency/derivatives/market-pairs/list/latest": lambda _p: pairs_payload,
        "/v5/derivatives/liquidations/quotes/latest": lambda _p: liq_payload,
        "/v5/exchange/derivatives/list": lambda _p: venues_payload,
    }
    deps, _ = envelope_deps(Scripted(handlers))
    env = await analyze_derivatives(
        DerivativesAnalysisInput(symbol="SOL", quote_currency="EUR"), deps=deps
    )
    assert env.data.quote_currency == "EUR"
    assert env.data.open_interest == pytest.approx(500_000_000.0)
    assert env.data.funding_rate == pytest.approx(0.0001)
    assert env.data.excluded_pair_count == 1
    assert env.data.market_wide_liquidations is not None
    assert env.data.market_wide_liquidations.quote_currency == "EUR"
    assert env.data.market_wide_liquidations.total_24h == pytest.approx(200_000_000.0)
    assert env.data.derivatives_venues is not None
    assert env.data.derivatives_venues.quote_currency == "EUR"
    assert env.data.derivatives_venues.total_open_interest == pytest.approx(10_000_000_000.0)
    assert not any("not aggregated (left null)" in lim for lim in env.limitations)


@pytest.mark.asyncio
async def test_historical_non_usd_quote_currency_btc_cross_rate_and_eur_usd_fallback() -> None:
    from datetime import UTC, datetime, timedelta

    from tests.test_services import STATUS, Scripted, envelope_deps

    from app.schemas.tools import HistoricalPerformanceInput
    from app.services.intelligence import get_historical_performance

    base_day = datetime(2026, 11, 20, 23, 59, 59, tzinfo=UTC)
    sol_closes = [100.0, 110.0, 120.0, 130.0, 125.0, 140.0, 150.0]
    btc_closes = [50_000.0, 50_000.0, 50_000.0, 52_000.0, 50_000.0, 50_000.0, 50_000.0]

    def _candles(series: list[float]) -> list[list[object]]:
        return [
            [
                price * 0.99,
                price * 1.01,
                price * 0.98,
                price,
                1_000_000.0,
                10_000_000.0,
                (base_day + timedelta(days=i)).isoformat(),
                (base_day + timedelta(days=i)).isoformat(),
                (base_day + timedelta(days=i)).isoformat(),
                (base_day + timedelta(days=i)).isoformat(),
            ]
            for i, price in enumerate(series)
        ]

    seen_converts: list[object] = []

    def _ohlcv_handler(params: dict[str, object]) -> dict[str, object]:
        seen_converts.append(params.get("convert_id"))
        cid = str(params.get("id"))
        series = btc_closes if cid == "1" else sol_closes
        return {"data": _candles(series), "status": STATUS}

    handlers = {
        "/v3/cryptocurrency/listings/latest": lambda _p: {
            "data": [
                {"id": 1, "symbol": "BTC", "quote": {"USD": {"price": 50_000.0}}},
                {"id": 5426, "symbol": "SOL", "quote": {"USD": {"price": 150.0}}},
            ],
            "status": STATUS,
        },
        "/v5/cryptocurrency/ohlcv/historical": _ohlcv_handler,
    }
    deps, _ = envelope_deps(Scripted(handlers))

    # 1. BTC quote_currency computes real SOL/BTC cross-rate (0.002 -> 0.003 = +50%)
    sol_btc = await get_historical_performance(
        HistoricalPerformanceInput(symbol="SOL", quote_currency="BTC", count=7),
        deps=deps,
    )
    assert sol_btc.data.quote_currency == "BTC"
    assert sol_btc.data.simple_return == pytest.approx(0.50)
    assert any("asset_usd_close / btc_usd_close" in lim for lim in sol_btc.limitations)
    assert seen_converts and all(cid == "2781" for cid in seen_converts)

    # 2. BTC in BTC yields zero return/volatility/drawdown rather than BTC/USD loss
    btc_btc = await get_historical_performance(
        HistoricalPerformanceInput(symbol="BTC", quote_currency="BTC", count=7),
        deps=deps,
    )
    assert btc_btc.data.quote_currency == "BTC"
    assert btc_btc.data.simple_return == pytest.approx(0.0)
    assert btc_btc.data.annualized_volatility == pytest.approx(0.0)
    assert btc_btc.data.max_drawdown == pytest.approx(0.0)

    # 3. EUR quote_currency honestly reports USD because historical daily FX closes are unavailable
    sol_eur = await get_historical_performance(
        HistoricalPerformanceInput(symbol="SOL", quote_currency="EUR", count=7),
        deps=deps,
    )
    assert sol_eur.data.quote_currency == "USD"
    assert sol_eur.data.simple_return == pytest.approx(0.50)
    assert any("USD closes only" in lim for lim in sol_eur.limitations)


@pytest.mark.asyncio
async def test_desks_2_to_5_rest_mcp_and_stream_parity() -> None:
    import asyncio
    import json as json_lib
    from datetime import UTC, datetime

    import httpx
    from mcp.client.streamable_http import streamable_http_client
    from tests.test_mcp import research_deps

    from app.api.deps import ApiKeyRecord, MemoryKeyDirectory, install_keys, key_hash
    from app.main import create_app
    from app.mcp.server import set_evidence_writer, set_service_deps
    from app.services.evidence import MemoryEvidence
    from app.services.intelligence import install_deps
    from app.services.market_events import MarketSnapshotEvent, get_market_event_bus
    from mcp import ClientSession

    sandbox = "ct_live_audit_parity_test_key"
    deps, _evidence = research_deps()
    logs = MemoryEvidence()
    install_keys(
        MemoryKeyDirectory(
            [
                ApiKeyRecord(
                    key_id="audit_parity",
                    key_hash=key_hash(sandbox),
                    rate_limit_per_min=60,
                    is_active=True,
                )
            ]
        )
    )
    install_deps(deps)
    set_service_deps(deps)
    set_evidence_writer(logs)
    test_app = create_app()
    try:
        async with test_app.router.lifespan_context(test_app):
            transport = httpx.ASGITransport(app=test_app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://127.0.0.1:8000",
                headers={"x-cointrac-key": sandbox},
            ) as http_client:
                async with streamable_http_client(
                    "http://127.0.0.1:8000/mcp/",
                    http_client=http_client,
                ) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        listed_tools = [t.name for t in (await session.list_tools()).tools]
                        assert len(listed_tools) == 14

                        # Desk 2: anomalies
                        rest_anom = (
                            await http_client.post(
                                "/v1/intelligence/anomalies",
                                json={"quote_currency": "USD", "universe_size": 50},
                            )
                        ).json()
                        mcp_anom = json_lib.loads(
                            (
                                await session.call_tool(
                                    "detect_market_anomalies",
                                    {"quote_currency": "USD", "universe_size": 50},
                                )
                            ).content[0].text  # type: ignore[union-attr]
                        )
                        assert rest_anom["data"] == mcp_anom["data"]

                        # Desk 3: sectors
                        rest_sec = (
                            await http_client.post(
                                "/v1/intelligence/sector-rotation",
                                json={"quote_currency": "USD"},
                            )
                        ).json()
                        mcp_sec = json_lib.loads(
                            (
                                await session.call_tool(
                                    "analyze_sector_rotation",
                                    {"quote_currency": "USD"},
                                )
                            ).content[0].text  # type: ignore[union-attr]
                        )
                        assert rest_sec["data"] == mcp_sec["data"]

                        # Desk 4: derivatives (EUR -> converted or honest USD)
                        rest_der = (
                            await http_client.get(
                                "/v1/intelligence/assets/SOL/derivatives?quote_currency=EUR"
                            )
                        ).json()
                        mcp_der = json_lib.loads(
                            (
                                await session.call_tool(
                                    "analyze_derivatives",
                                    {"symbol": "SOL", "quote_currency": "EUR"},
                                )
                            ).content[0].text  # type: ignore[union-attr]
                        )
                        assert rest_der["data"] == mcp_der["data"]

                        # Desk 5: historical (EUR honest USD disclosure + SOL)
                        rest_hist = (
                            await http_client.get(
                                "/v1/intelligence/assets/SOL/historical?quote_currency=EUR&count=30"
                            )
                        ).json()
                        mcp_hist = json_lib.loads(
                            (
                                await session.call_tool(
                                    "get_historical_performance",
                                    {"symbol": "SOL", "quote_currency": "EUR", "count": 30},
                                )
                            ).content[0].text  # type: ignore[union-attr]
                        )
                        assert rest_hist["data"] == mcp_hist["data"]

                # Verify /v1/intelligence/stream requires auth and streams 200 text/event-stream
                unauth_stream = await http_client.get(
                    "/v1/intelligence/stream",
                    headers={"x-cointrac-key": "ct_invalid_key"},
                )
                assert unauth_stream.status_code == 401

                from app.api.deps import AuthContext
                from app.api.v1.router import snapshot_stream

                sse_resp = await snapshot_stream(
                    auth=AuthContext(
                        key_id="audit_parity",
                        rate_limit_per_min=60,
                        byok=None,
                        surface="rest",
                    )
                )
                assert sse_resp.status_code == 200
                assert sse_resp.media_type == "text/event-stream"
                stream_iter = sse_resp.body_iterator
                first_chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=2.0)  # type: ignore[attr-defined]
                assert "retry: 5000" in str(first_chunk)
                get_market_event_bus().publish(
                    MarketSnapshotEvent(
                        endpoint="/v3/cryptocurrency/quotes/latest",
                        retrieved_at_utc=datetime(2026, 12, 2, 17, 25, tzinfo=UTC),
                        cadence_seconds=120,
                        effective_tier="startup",
                    )
                )
                second_chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=2.0)  # type: ignore[attr-defined]
                assert "event: snapshot" in str(second_chunk)
                await stream_iter.aclose()  # type: ignore[attr-defined]
    finally:
        install_deps(None)
        install_keys(None)
        set_service_deps(None)
        set_evidence_writer(None)
