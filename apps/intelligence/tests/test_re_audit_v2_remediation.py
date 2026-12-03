from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from tests.test_services import STATUS, Scripted, common_handlers, envelope_deps

from app.adapters.cmc_client import CMCEndpointUnavailableError, FetchMeta
from app.adapters.normalizer import parse_derivatives_exchanges, resolve_symbols_to_ids
from app.quant.dex_profile import (
    PLATFORM_LIST,
    POOLS,
    SECURITY,
    is_native_placeholder_contract,
)
from app.quant.sectors import SECTOR_SIGNAL_RULES, classify_rotation_signal
from app.schemas.envelope import DataMode, EvidenceStatus, Freshness
from app.schemas.hidden_gems import HiddenGemCandidatesInput, HiddenGemDetailInput
from app.schemas.tools import AnalyzeAssetInput, CompareAssetsInput, DerivativesAnalysisInput
from app.services.evidence import CallRecord, summarize_calls
from app.services.hidden_gem_store import MemoryHiddenGemStore, SupabaseHiddenGemStore
from app.services.hidden_gems import HiddenGemService
from app.services.intelligence import (
    DERIVATIVES,
    DERIVATIVES_EXCHANGES,
    HOLDERS_TREND,
    INFO,
    LIQUIDATIONS,
    MAP,
    analyze_asset,
    analyze_derivatives,
    compare_assets,
)

NOW = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_reg01_supabase_store_paginates_past_1000_before_sort_and_dedupe() -> None:
    # Build 1,250 raw rows (>1,000 PostgREST single-page limit) where the highest-scored
    # CONFIRMED/SWING row sits at index 1,180 in DB storage order.
    total_assets = 625
    db_rows: list[dict[str, object]] = []
    for idx in range(total_assets):
        for horizon in ("SHORT_TERM", "SWING"):
            score = 50.0 + (idx * 0.02) + (5.0 if horizon == "SWING" else 0.0)
            if idx == 590 and horizon == "SWING":
                score = 92.5
            db_rows.append(
                {
                    "id": f"row-{len(db_rows):04d}",
                    "user_id": "u-1",
                    "scan_run_id": "run-1",
                    "asset_id": f"asset-{idx:04d}",
                    "discovery_track": "CONFIRMED",
                    "trading_horizon": horizon,
                    "adjusted_score": score,
                    "eligibility_status": "ELIGIBLE",
                    "confidence_level": "HIGH",
                    "classification": "TOP_CANDIDATE",
                    "valid_weight_coverage": 1.0,
                    "data_confidence": 90.0,
                    "signal_confidence": 90.0,
                    "liquidity_confidence": 90.0,
                    "liquidity_mode": "PROXY",
                    "score_version": "v1.3.1",
                    "hg_assets": {
                        "canonical_provider_id": str(10_000 + idx),
                        "symbol": f"T{idx}",
                        "name": f"Token {idx}",
                    },
                    "hg_market_snapshots": {
                        "price": 1.0,
                        "market_cap": 10_000_000.0,
                        "volume_24h": 1_000_000.0,
                        "return_24h": 2.0,
                        "return_7d": 5.0,
                        "rs_btc_7d": 3.0,
                        "source_timestamp": NOW.isoformat(),
                    },
                }
            )

    class PaginatedQuery:
        def __init__(self, table_name: str) -> None:
            self.table_name = table_name
            self.start = 0
            self.end = 999

        def select(self, *_args: object) -> PaginatedQuery:
            return self

        def eq(self, *_args: object) -> PaginatedQuery:
            return self

        def gte(self, *_args: object) -> PaginatedQuery:
            return self

        def order(self, *_args: object, **_kwargs: object) -> PaginatedQuery:
            return self

        def limit(self, *_args: object) -> PaginatedQuery:
            return self

        def range(self, start: int, end: int) -> PaginatedQuery:
            # Mirror PostgREST 1,000-row cap per request.
            self.start = start
            self.end = min(end, start + 999)
            return self

        def execute(self) -> SimpleNamespace:
            if self.table_name == "hg_scan_runs":
                return SimpleNamespace(data=[{"id": "run-1"}])
            return SimpleNamespace(data=db_rows[self.start : self.end + 1])

    class FakeClient:
        def table(self, name: str) -> PaginatedQuery:
            return PaginatedQuery(name)

    store = SupabaseHiddenGemStore(client=FakeClient())
    svc = HiddenGemService(store=store)
    env = await svc.list_candidates_envelope(
        "u-1",
        HiddenGemCandidatesInput(limit=5, offset=0, deduplicate_by_asset=True),
    )
    assert env.data.unique_asset_count == total_assets
    assert env.data.candidates[0].symbol == "T590"
    assert env.data.candidates[0].adjusted_score == pytest.approx(92.5)
    raw_env = await svc.list_candidates_envelope(
        "u-1",
        HiddenGemCandidatesInput(limit=5, offset=0, deduplicate_by_asset=False),
    )
    assert raw_env.data.candidates[0].symbol == "T590"
    assert raw_env.data.candidates[0].adjusted_score == pytest.approx(92.5)


@pytest.mark.asyncio
async def test_rem02_detail_heals_stale_explanation_and_exposes_methodology() -> None:
    store = MemoryHiddenGemStore()
    user_id = "u-detail"
    asset_ids = await store.upsert_assets(
        [
            {
                "canonical_provider": "coinmarketcap",
                "canonical_provider_id": "38864",
                "symbol": "KNTQ",
                "name": "Kinetiq",
                "identity_status": "VERIFIED",
            }
        ]
    )
    asset_id = asset_ids["38864"]
    cand_id = "11111111-1111-1111-1111-111111111111"
    store.candidates[cand_id] = {
        "id": cand_id,
        "user_id": user_id,
        "scan_run_id": "run-1",
        "asset_id": asset_id,
        "discovery_track": "EARLY",
        "trading_horizon": "SWING",
        "adjusted_score": 45.0,
        "eligibility_status": "REJECTED",
        "confidence_level": "MEDIUM",
        "classification": "EXTENDED_REJECTED",
        "valid_weight_coverage": 0.9,
        "data_confidence": 80.0,
        "signal_confidence": 80.0,
        "liquidity_confidence": 75.0,
        "liquidity_mode": "PROXY",
        "score_version": "v1.3.1",
        "rejection_reasons": [
            {
                "stage": "ELIGIBILITY",
                "code": "HARD_GATE_EXTENDED",
                "reason": "Rejected due to extreme 7d extension.",
            }
        ],
        "explanation": {
            "summary": "old cached explanation",
            "why_discovered": [{"claim": "Healthy EMA20", "evidence_id": "ev-pos-1"}],
            "positive_evidence": [{"claim": "Healthy EMA20", "evidence_id": "ev-pos-1"}],
            "negative_evidence": [],
            "missing_data": [],
            "key_risks": [{"risk": "Healthy EMA20", "evidence_id": "ev-pos-1"}],
            "what_to_monitor": [],
            "invalidation_conditions": [],
        },
    }
    store.evidence.append(
        {
            "id": "ev-pos-1",
            "user_id": user_id,
            "candidate_result_id": cand_id,
            "evidence_type": "RISK",
            "metric_name": "atr_extension_ema20",
            "interpretation": "Healthy EMA20 extension",
            "direction": "POSITIVE",
            "source_timestamp": NOW.isoformat(),
            "fetched_at": NOW.isoformat(),
        }
    )

    svc = HiddenGemService(store=store)
    env = await svc.get_candidate_detail_envelope(
        user_id,
        HiddenGemDetailInput(candidate_id=cand_id),
    )
    assert env.methodology.version == "v1.3.1"
    assert env.methodology.parameters is not None
    assert env.methodology.parameters["classification"] == "EXTENDED_REJECTED"
    detail = env.data.detail
    assert detail is not None and detail.explanation is not None
    assert detail.explanation["key_risks"] == []
    assert any(
        item["evidence_id"] == "rejection:HARD_GATE_EXTENDED"
        for item in detail.explanation["negative_evidence"]
    )


@pytest.mark.asyncio
async def test_new01_native_placeholder_skipped_and_dex_errors_recorded() -> None:
    assert is_native_placeholder_contract("0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee")
    assert is_native_placeholder_contract("0x0000000000000000000000000000000000000000")
    assert not is_native_placeholder_contract("So11111111111111111111111111111111111111112")

    # 1) Native placeholder 0xeeee... skips DEX calls entirely (status stays OK).
    native_handlers = common_handlers()
    native_handlers[INFO] = {
        "data": {
            "1027": {
                "id": 1027,
                "symbol": "ETH",
                "tags": ["layer-1"],
                "contract_address": [
                    {
                        "contract_address": "0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                        "platform": {"name": "Ethereum"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    gw_native = Scripted(native_handlers)
    deps_native, _ = envelope_deps(gw_native)
    eth_res = await analyze_asset(AnalyzeAssetInput(symbol="ETH"), deps=deps_native)
    assert eth_res.status == EvidenceStatus.OK
    assert SECURITY not in gw_native.calls
    assert POOLS not in gw_native.calls
    assert HOLDERS_TREND not in gw_native.calls
    assert any("native placeholder" in n.lower() for n in eth_res.limitations)

    # 2) Token with pools uses size=50 and logs HTTP 500 to called + warnings + PARTIAL.
    seen_pool_sizes: list[object] = []

    class DexFailGateway(Scripted):
        async def fetch(
            self,
            endpoint: str,
            params: dict[str, object],
            _ttl: int | None = None,
            _override: str | None = None,
        ) -> tuple[dict[str, object], FetchMeta]:
            if endpoint == POOLS:
                seen_pool_sizes.append(params.get("size"))
                raise CMCEndpointUnavailableError(
                    endpoint,
                    "HTTP 500 code 500",
                    category="transient_error",
                    http_status=500,
                )
            return await super().fetch(endpoint, params, _ttl, _override)

    sol_handlers = common_handlers()
    sol_handlers[INFO] = {
        "data": {
            "5426": {
                "id": 5426,
                "symbol": "SOL",
                "tags": ["layer-1"],
                "contract_address": [
                    {
                        "contract_address": "So11111111111111111111111111111111111111112",
                        "platform": {"name": "solana"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    sol_handlers[PLATFORM_LIST] = {"data": [{"id": 16, "n": "Solana"}], "status": STATUS}
    sol_handlers[SECURITY] = {"data": [], "status": STATUS}
    sol_handlers[POOLS] = {"data": [], "status": STATUS}
    gw_fail = DexFailGateway(sol_handlers)
    deps_fail, _ = envelope_deps(gw_fail)
    sol_res = await analyze_asset(AnalyzeAssetInput(symbol="SOL"), deps=deps_fail)
    assert seen_pool_sizes == [50]
    assert sol_res.status == EvidenceStatus.PARTIAL
    assert POOLS in sol_res.evidence.cmc_endpoints_called
    assert any("ENDPOINT_ERROR" in w and POOLS in w for w in sol_res.warnings)

    # 3) include_dex=False skips all DEX calls.
    gw_nodex = Scripted(sol_handlers)
    deps_nodex, _ = envelope_deps(gw_nodex)
    nodex_res = await analyze_asset(
        AnalyzeAssetInput(symbol="SOL", include_dex=False), deps=deps_nodex
    )
    assert PLATFORM_LIST not in gw_nodex.calls
    assert POOLS not in gw_nodex.calls
    assert SECURITY not in gw_nodex.calls
    assert any("include_dex=false" in n for n in nodex_res.limitations)


@pytest.mark.asyncio
async def test_new02_symbol_not_found_sets_invalid_symbol_provenance() -> None:
    handlers = common_handlers()
    handlers[MAP] = {"data": [], "status": STATUS}
    deps, _ = envelope_deps(Scripted(handlers))

    single = await analyze_asset(AnalyzeAssetInput(symbol="ZZZZZZ"), deps=deps)
    assert single.field_provenance is not None
    assert single.field_provenance["price_performance"].availability == "INVALID_SYMBOL"
    assert single.field_provenance["price_performance"].reason_code == "SYMBOL_NOT_FOUND"
    assert single.field_provenance["historical_risk_365d"].availability == "INVALID_SYMBOL"
    assert single.field_provenance["historical_risk_365d"].reason_code == "SYMBOL_NOT_FOUND"

    comp = await compare_assets(CompareAssetsInput(symbols=["ZZZZZZ", "YYYYYY"]), deps=deps)
    assert comp.field_provenance is not None
    assert comp.field_provenance["historical_risk_365d"].availability == "INVALID_SYMBOL"
    assert comp.field_provenance["historical_risk_365d"].reason_code == "SYMBOL_NOT_FOUND"


@pytest.mark.asyncio
async def test_new03_funding_provenance_populated_and_mixed_note_clear() -> None:
    live_meta = FetchMeta("LIVE", "FRESH", False, 1, NOW, NOW)
    cached_meta = FetchMeta("CACHED", "FRESH", True, 0, NOW, NOW)
    mixed = summarize_calls(
        [CallRecord("/a", {}, live_meta), CallRecord("/b", {}, cached_meta)],
        NOW,
    )
    assert mixed.data_mode == "LIVE"
    assert any("data_mode=LIVE" in lim and "Mixed data sources" in lim for lim in mixed.limitations)

    handlers = common_handlers()
    handlers[DERIVATIVES] = {
        "data": {
            "id": 5426,
            "symbol": "SOL",
            "num_market_pairs": 1,
            "market_pairs": [
                {
                    "market_id": 101,
                    "market_pair_symbol": "SOL/USDT",
                    "exchange": {
                        "exchange_id": 270,
                        "exchange_name": "Binance",
                        "exchange_slug": "binance",
                    },
                    "quotes": [
                        {
                            "convert_symbol": "USD",
                            "price": 150.0,
                            "volume_24h": 500_000_000.0,
                            "open_interest": 100_000_000.0,
                            "funding_rate": 0.0001,
                            "last_updated": NOW.isoformat(),
                        }
                    ],
                }
            ],
        },
        "status": STATUS,
    }
    handlers[LIQUIDATIONS] = {"data": [], "status": STATUS}
    handlers[DERIVATIVES_EXCHANGES] = {"data": {"exchanges": []}, "status": STATUS}
    deps, _ = envelope_deps(Scripted(handlers))
    deriv = await analyze_derivatives(DerivativesAnalysisInput(symbol="SOL"), deps=deps)
    assert deriv.field_provenance is not None
    prov = deriv.field_provenance["funding_rate_aggregate"]
    assert prov.availability == "AVAILABLE"
    assert prov.reason_code == "OI_WEIGHTED_REPORTED_INTERVAL_NOT_NORMALIZED"
    assert prov.source_timestamp is not None
    assert prov.retrieved_at is not None
    assert prov.data_mode == DataMode.LIVE
    assert prov.freshness == Freshness.FRESH


def test_rem03_derivatives_venues_selected_by_cmc_rank() -> None:
    exchanges = [
        {
            "id": 2,
            "name": "Bybit",
            "slug": "bybit",
            "rank": 2,
            "exchange_score": 8.9,
            "quote": {
                "USD": {
                    "derivative_volume_usd": 20_000_000_000.0,
                    "open_interest_usd": 5_000_000_000.0,
                }
            },
        },
        *[
            {
                "id": 10 + i,
                "name": f"Top{i}",
                "slug": f"top{i}",
                "rank": 3 + i,
                "exchange_score": 7.5 - i * 0.1,
                "quote": {
                    "USD": {
                        "derivative_volume_usd": 5_000_000_000.0,
                        "open_interest_usd": 1_000_000_000.0,
                    }
                },
            }
            for i in range(9)
        ],
        {
            "id": 999,
            "name": "KTX",
            "slug": "ktx",
            "rank": 86,
            "exchange_score": 1.39,
            "quote": {
                "USD": {
                    "derivative_volume_usd": 99_000_000_000.0,
                    "open_interest_usd": 215_000.0,
                }
            },
        },
    ]
    parsed = parse_derivatives_exchanges({"data": {"exchanges": exchanges}}, "USD")
    names = [str(v["name"]) for v in parsed.venues]
    assert len(names) == 10
    assert "Bybit" in names
    assert "KTX" not in names


@pytest.mark.asyncio
async def test_rem04_unicode_symbol_resolves_and_sector_fallback_normalizes_7d() -> None:
    # _load_market_assets regex should allow Unicode tickers like 哈基米
    res = await resolve_symbols_to_ids(
        ["哈基米", "BTC"],
        rows=[
            {"symbol": "哈基米", "cmc_id": 38679, "rank": 500},
            {"symbol": "BTC", "cmc_id": 1, "rank": 1},
        ],
    )
    assert res.ids == {"哈基米": 38679, "BTC": 1}

    from app.adapters import normalizer

    assert normalizer._SYMBOL.fullmatch("哈基米") is not None
    assert normalizer._SYMBOL.fullmatch("BAD,SQL") is None

    # Fallback compares 24h vs (median_7d / 7) rather than cumulative 7d
    assert classify_rotation_signal(0.5, 2.8, 40.0, sample_sufficient=True) == "GAINING_MOMENTUM"
    assert classify_rotation_signal(0.3, 2.8, 40.0, sample_sufficient=True) == "NEUTRAL"
    assert "median_24h > (median_7d / 7)" in " ".join(
        str(item) for item in SECTOR_SIGNAL_RULES["absolute_fallback_rules"]  # type: ignore[arg-type]
    )


def test_rest_blocks_query_credentials_and_mcp_status_lists_all_auth() -> None:
    from fastapi.testclient import TestClient

    from app.api.deps import ApiKeyRecord, MemoryKeyDirectory, install_keys, key_hash
    from app.main import OPENAPI_DESCRIPTION, create_app

    raw_key = "ct_live_rest_query_guard_test_1234"
    install_keys(
        MemoryKeyDirectory(
            [
                ApiKeyRecord(
                    "k-guard",
                    key_hash(raw_key),
                    30,
                    True,
                    user_id="11111111-1111-4111-8111-111111111111",
                )
            ]
        )
    )
    app = create_app()
    with TestClient(app) as client:
        res_qs = client.get(
            f"/v1/intelligence/market-overview?api_key={raw_key}",
            headers={"x-cointrac-key": raw_key},
        )
        assert res_qs.status_code == 400
        assert "query parameters" in res_qs.json()["detail"].lower()

        status_res = client.get("/v1/mcp/status", headers={"x-cointrac-key": raw_key})
        assert status_res.status_code == 200
        auth_methods = status_res.json()["auth_methods"]
        assert any("OAuth 2.1" in m for m in auth_methods)
        assert any("/mcp/u/<token>" in m for m in auth_methods)
        assert "14 Tools, 6 Resources" in OPENAPI_DESCRIPTION


@pytest.mark.asyncio
async def test_telemetry_summary_populates_active_data_mode() -> None:
    from app.api.deps import AuthContext
    from app.api.v1 import telemetry as telemetry_api

    class ModeReader:
        async def read_user_logs(self, owner_id: str, limit: int = 1000):
            del owner_id, limit
            return []

        async def read_user_plan(self, owner_id: str) -> str:
            del owner_id
            return "free"

        async def read_active_data_mode(self, owner_id: str) -> str | None:
            del owner_id
            return "CACHED"

    telemetry_api.install_usage_reader(ModeReader())
    try:
        out = await telemetry_api.summary(
            AuthContext(
                key_id="k1",
                byok=None,
                surface="rest",
                user_id="11111111-1111-4111-8111-111111111111",
                scoped=True,
                rate_limit_per_min=60,
            )
        )
        assert out["active_data_mode"] == "CACHED"
    finally:
        telemetry_api.reset_usage_reader()


@pytest.mark.asyncio
async def test_live_cmc_fixes_eth_platform_sol_wsol_deriv_limit_and_penalties() -> None:
    # 1) ETH has native 0xeeee... at top-level platform.token_address and BSC at [0]
    eth_handlers = common_handlers()
    eth_handlers[INFO] = {
        "data": {
            "1027": {
                "id": 1027,
                "symbol": "ETH",
                "category": "coin",
                "platform": {
                    "id": "1027",
                    "name": "Ethereum",
                    "token_address": "0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                },
                "contract_address": [
                    {
                        "contract_address": "0x2170ed0880ac9a755fd29b2688956bd959f933f8",
                        "platform": {"name": "BNB Smart Chain (BEP20)"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    gw_eth = Scripted(eth_handlers)
    deps_eth, _ = envelope_deps(gw_eth)
    eth_res = await analyze_asset(AnalyzeAssetInput(symbol="ETH"), deps=deps_eth)
    assert eth_res.status == EvidenceStatus.OK
    assert SECURITY not in gw_eth.calls
    assert POOLS not in gw_eth.calls
    assert HOLDERS_TREND not in gw_eth.calls

    # 2) SOL native mint ...11111 maps to canonical Wrapped SOL ...11112 on Solana DEX calls
    seen_pool_addrs: list[object] = []

    class SolCaptureGateway(Scripted):
        async def fetch(
            self,
            endpoint: str,
            params: dict[str, object],
            _ttl: int | None = None,
            _override: str | None = None,
        ) -> tuple[dict[str, object], FetchMeta]:
            if endpoint == POOLS:
                seen_pool_addrs.append(params.get("address"))
            return await super().fetch(endpoint, params, _ttl, _override)

    sol_handlers = common_handlers()
    sol_handlers[INFO] = {
        "data": {
            "5426": {
                "id": 5426,
                "symbol": "SOL",
                "category": "coin",
                "platform": {
                    "id": "5426",
                    "name": "Solana",
                    "token_address": "So11111111111111111111111111111111111111111",
                },
                "contract_address": [
                    {
                        "contract_address": "So11111111111111111111111111111111111111111",
                        "platform": {"name": "Solana"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    sol_handlers[PLATFORM_LIST] = {"data": [{"id": 16, "n": "Solana"}], "status": STATUS}
    sol_handlers[SECURITY] = {"data": [], "status": STATUS}
    sol_handlers[POOLS] = {
        "data": [{"addr": "ray-1", "exn": "Orca", "liqUsd": "41000000"}],
        "status": STATUS,
    }
    deps_sol, _ = envelope_deps(SolCaptureGateway(sol_handlers))
    sol_res = await analyze_asset(AnalyzeAssetInput(symbol="SOL"), deps=deps_sol)
    assert seen_pool_addrs == ["So11111111111111111111111111111111111111112"]
    assert sol_res.data.dex is not None and sol_res.data.dex.top_pool is not None
    assert sol_res.data.dex.top_pool.exchange_name == "Orca"

    # 3) Derivatives venues requests limit=100 from CMC
    seen_deriv_limits: list[object] = []

    class DerivLimitGateway(Scripted):
        async def fetch(
            self,
            endpoint: str,
            params: dict[str, object],
            _ttl: int | None = None,
            _override: str | None = None,
        ) -> tuple[dict[str, object], FetchMeta]:
            if endpoint == DERIVATIVES_EXCHANGES:
                seen_deriv_limits.append(params.get("limit"))
            return await super().fetch(endpoint, params, _ttl, _override)

    d_handlers = common_handlers()
    d_handlers[DERIVATIVES] = {
        "data": {"id": 1, "symbol": "BTC", "market_pairs": []},
        "status": STATUS,
    }
    d_handlers[LIQUIDATIONS] = {"data": [], "status": STATUS}
    d_handlers[DERIVATIVES_EXCHANGES] = {"data": {"exchanges": []}, "status": STATUS}
    deps_d, _ = envelope_deps(DerivLimitGateway(d_handlers))
    await analyze_derivatives(DerivativesAnalysisInput(symbol="BTC"), deps=deps_d)
    assert seen_deriv_limits == [100]

    # 4) Hidden gem penalties surface into explanation.key_risks on self-heal
    store = MemoryHiddenGemStore()
    uid = "u-pen"
    aids = await store.upsert_assets(
        [
            {
                "canonical_provider": "coinmarketcap",
                "canonical_provider_id": "999",
                "symbol": "FIGHT",
                "name": "Fight",
                "identity_status": "VERIFIED",
            }
        ]
    )
    cid = "22222222-2222-2222-2222-222222222222"
    store.candidates[cid] = {
        "id": cid,
        "user_id": uid,
        "scan_run_id": "r-1",
        "asset_id": aids["999"],
        "discovery_track": "EARLY",
        "trading_horizon": "SWING",
        "adjusted_score": 61.1,
        "eligibility_status": "REJECTED",
        "confidence_level": "MEDIUM",
        "classification": "EXTENDED_REJECTED",
        "valid_weight_coverage": 0.9,
        "data_confidence": 80.0,
        "signal_confidence": 80.0,
        "liquidity_confidence": 75.0,
        "liquidity_mode": "PROXY",
        "score_version": "v1.3.1",
        "penalties": [
            {
                "code": "EXCESSIVE_TURNOVER_ANOMALY",
                "points": 6.0,
                "reason": "vol_to_mcap ratio 2.23 exceeds 0.70 wash-trading threshold.",
            }
        ],
        "rejection_reasons": [],
        "explanation": {
            "summary": "old",
            "why_discovered": [],
            "positive_evidence": [],
            "negative_evidence": [],
            "missing_data": [],
            "key_risks": [],
            "what_to_monitor": [],
            "invalidation_conditions": [],
        },
    }
    svc = HiddenGemService(store=store)
    detail = await svc.get_candidate_detail(uid, cid)
    assert detail is not None and detail.explanation is not None
    assert any(
        r["evidence_id"] == "penalty:EXCESSIVE_TURNOVER_ANOMALY"
        for r in detail.explanation["key_risks"]
    )


@pytest.mark.asyncio
async def test_wrapped_sol_dex_proxy_note_recorded() -> None:
    seen_addresses: list[object] = []

    class SolGateway(Scripted):
        async def fetch(
            self,
            endpoint: str,
            params: dict[str, object],
            _ttl: int | None = None,
            _override: str | None = None,
        ) -> tuple[dict[str, object], FetchMeta]:
            if endpoint in {SECURITY, POOLS}:
                seen_addresses.append(params.get("address"))
            return await super().fetch(endpoint, params, _ttl, _override)

    handlers = common_handlers()
    handlers[INFO] = {
        "data": {
            "5426": {
                "id": 5426,
                "symbol": "SOL",
                "tags": ["layer-1"],
                "contract_address": [
                    {
                        "contract_address": "So11111111111111111111111111111111111111111",
                        "platform": {"name": "Solana"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    handlers[PLATFORM_LIST] = {"data": [{"id": 16, "n": "Solana"}], "status": STATUS}
    handlers[SECURITY] = {"data": [], "status": STATUS}
    handlers[POOLS] = {"data": [], "status": STATUS}
    deps, _ = envelope_deps(SolGateway(handlers))

    env = await analyze_asset(AnalyzeAssetInput(symbol="SOL"), deps=deps)
    assert seen_addresses == [
        "So11111111111111111111111111111111111111112",
        "So11111111111111111111111111111111111111112",
    ]
    assert any(
        "Wrapped Solana (So11111111111111111111111111111111111111112)" in note
        for note in env.limitations
    )


@pytest.mark.asyncio
async def test_playground_surface_header_requires_verified_jwt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.api.deps as deps_mod
    from app.api.deps import ApiKeyRecord, require_api_key

    record = ApiKeyRecord(
        key_id="00000000-0000-0000-0000-000000000001",
        key_hash="h1",
        rate_limit_per_min=60,
        is_active=True,
        user_id="user-1",
    )

    async def fake_lookup(raw: str) -> ApiKeyRecord | None:
        return record if raw == "ct_live_test_key" else None

    async def fake_resolve_jwt(token: str) -> str:
        assert token == "header.payload.sig"
        return "user-1"

    async def fake_tenant_limit(_uid: str | None) -> int:
        return 60

    async def fake_consume(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(deps_mod, "_lookup_key", fake_lookup)
    monkeypatch.setattr(deps_mod, "_resolve_jwt", fake_resolve_jwt)
    monkeypatch.setattr(deps_mod._directory, "tenant_limit", fake_tenant_limit)
    monkeypatch.setattr(deps_mod, "_consume", fake_consume)

    ctx_key = await require_api_key(
        authorization=None,
        x_cointrac_key="ct_live_test_key",
        x_retired_key=None,
        x_cmc_api_key=None,
        x_cointrac_surface="playground",
    )
    assert ctx_key.surface == "rest"

    ctx_jwt = await require_api_key(
        authorization="Bearer header.payload.sig",
        x_cointrac_key=None,
        x_retired_key=None,
        x_cmc_api_key=None,
        x_cointrac_surface="playground",
    )
    assert ctx_jwt.surface == "playground"


@pytest.mark.asyncio
async def test_regime_skewed_history_not_double_downgraded_and_overview_not_forced_stale() -> None:
    from datetime import timedelta

    from tests.test_services import Book, MemoryEvidence, SectorBook

    from app.services.intelligence import (
        FEAR,
        GLOBAL,
        GLOBAL_HISTORICAL,
        CapabilityMap,
        ServiceDeps,
        analyze_market_regime,
        get_market_overview,
    )

    live_now = datetime(2026, 12, 3, 5, 0, tzinfo=UTC)
    hist_lag = live_now - timedelta(hours=14.8)

    class SkewGateway:
        async def fetch(self, endpoint: str, params: dict[str, object], _ttl=None, _ov=None):
            h = common_handlers()
            from tests.test_services import coin as make_coin
            from tests.test_services import listings as make_listings

            from app.services.intelligence import LISTINGS

            bearish = [
                make_coin(
                    i + 1,
                    f"C{i + 1}" if i > 0 else "BTC",
                    -3.0,
                    change_7d=-8.0,
                )
                for i in range(12)
            ]
            h[LISTINGS] = make_listings(*bearish)
            h[GLOBAL] = {
                "data": {
                    "quote": {
                        "USD": {
                            "total_market_cap": 2.4e12,
                            "total_volume_24h": 9.0e10,
                            "total_market_cap_yesterday_percentage_change": -2.5,
                        }
                    },
                    "btc_dominance": 56.0,
                    "eth_dominance": 12.0,
                    "btc_dominance_24h_percentage_change": 0.4,
                },
                "status": STATUS,
            }
            h[FEAR] = {
                "data": {"value": 15, "value_classification": "Extreme Fear"},
                "status": STATUS,
            }
            h[GLOBAL_HISTORICAL] = {
                "data": {
                    "quotes": [
                        {
                            "timestamp": (hist_lag - timedelta(days=30 - i)).isoformat(),
                            "quote": {
                                "USD": {
                                    "total_market_cap": 2.5e12 - i * 1e9,
                                    "btc_dominance": 55.5,
                                }
                            },
                        }
                        for i in range(31)
                    ]
                },
                "status": STATUS,
            }
            if endpoint == GLOBAL_HISTORICAL:
                return h[endpoint], FetchMeta(
                    data_mode="CACHED",
                    freshness="AGING",
                    cache_hit=True,
                    credit_cost=0,
                    source_timestamp=hist_lag,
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
    assert ov.evidence.freshness == Freshness.AGING
    assert ov.field_provenance is not None
    assert ov.field_provenance["historical_trends_7d_30d"].freshness == Freshness.STALE
    assert any("HISTORICAL_MACRO_CACHE_SKEW" in w for w in ov.warnings)

    reg = await analyze_market_regime("USD", deps=deps)
    assert reg.data.regime == "RISK_OFF_STRESS"
    assert reg.data.signal_conflict is False
    assert reg.data.confidence == "MEDIUM"
    assert reg.evidence.freshness == Freshness.AGING
    assert reg.methodology.parameters is not None
    assert reg.methodology.parameters["stale_inputs"] is False


@pytest.mark.asyncio
async def test_native_eth_and_include_dex_false_populate_skipped_and_platform_ids() -> None:
    handlers = common_handlers()
    handlers[INFO] = {
        "data": {
            "1027": {
                "id": 1027,
                "symbol": "ETH",
                "tags": ["layer-1"],
                "contract_address": [
                    {
                        "contract_address": "0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                        "platform": {"name": "Ethereum"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    handlers[PLATFORM_LIST] = {"data": [{"id": 1, "n": "Ethereum"}], "status": STATUS}
    deps, _ = envelope_deps(Scripted(handlers))
    eth_res = await analyze_asset(AnalyzeAssetInput(symbol="ETH"), deps=deps)
    assert eth_res.status == EvidenceStatus.OK
    assert eth_res.data.dex is not None
    assert eth_res.data.dex.contracts[0].platform_id == 1
    assert SECURITY in eth_res.evidence.cmc_endpoints_skipped
    assert POOLS in eth_res.evidence.cmc_endpoints_skipped
    assert HOLDERS_TREND in eth_res.evidence.cmc_endpoints_skipped

    sol_handlers = common_handlers()
    sol_handlers[INFO] = {
        "data": {
            "5426": {
                "id": 5426,
                "symbol": "SOL",
                "tags": ["layer-1"],
                "contract_address": [
                    {
                        "contract_address": "So11111111111111111111111111111111111111112",
                        "platform": {"name": "Solana"},
                    }
                ],
            }
        },
        "status": STATUS,
    }
    deps_nodex, _ = envelope_deps(Scripted(sol_handlers))
    nodex_res = await analyze_asset(
        AnalyzeAssetInput(symbol="SOL", include_dex=False), deps=deps_nodex
    )
    assert SECURITY in nodex_res.evidence.cmc_endpoints_skipped
    assert POOLS in nodex_res.evidence.cmc_endpoints_skipped
    assert HOLDERS_TREND in nodex_res.evidence.cmc_endpoints_skipped


def test_load_market_assets_falls_back_to_hg_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.adapters.normalizer as norm_mod
    import app.core.db as db_mod

    class _FakeTable:
        def __init__(self, name: str) -> None:
            self._name = name
            self._or_filter = ""

        def select(self, *_args: object) -> _FakeTable:
            return self

        def eq(self, *_args: object) -> _FakeTable:
            return self

        def or_(self, expr: str) -> _FakeTable:
            self._or_filter = expr
            return self

        def execute(self) -> SimpleNamespace:
            if self._name == "market_assets":
                return SimpleNamespace(data=[{"cmc_id": 1, "symbol": "BTC", "rank": 1}])
            if self._name == "hg_assets":
                assert "FOLKS" in self._or_filter and "哈基米" in self._or_filter
                return SimpleNamespace(
                    data=[
                        {"canonical_provider_id": "38864", "symbol": "FOLKS"},
                        {"canonical_provider_id": "38679", "symbol": "哈基米"},
                    ]
                )
            return SimpleNamespace(data=[])

    class _FakeDB:
        def table(self, name: str) -> _FakeTable:
            return _FakeTable(name)

    monkeypatch.setattr(db_mod, "supabase_client", lambda: _FakeDB())
    rows = norm_mod._load_market_assets(["BTC", "FOLKS", "哈基米"])
    assert {"cmc_id": 1, "symbol": "BTC", "rank": 1} in rows
    assert {"cmc_id": 38864, "symbol": "FOLKS", "rank": None} in rows
    assert {"cmc_id": 38679, "symbol": "哈基米", "rank": None} in rows


@pytest.mark.asyncio
async def test_get_capabilities_omits_fallback_action_when_all_tools_full() -> None:
    from app.services.intelligence import get_capabilities

    deps, _ = envelope_deps(Scripted(common_handlers()))
    cap = await get_capabilities(deps=deps)
    assert all(tool.mode == "full" for tool in cap.data.tools)
    assert cap.agent_actions == []




