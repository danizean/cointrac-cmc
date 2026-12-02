from datetime import UTC, datetime

import pytest

from app.adapters.cmc_client import FetchMeta
from app.quant.altseason import AltcoinQuote, compute_altcoin_season
from app.schemas.envelope import EvidenceStatus
from app.services.evidence import MemoryEvidence
from app.services.intelligence import (
    AssetBook,
    CapabilityMap,
    SectorBook,
    ServiceDeps,
    get_altcoin_season_index,
)

NOW = datetime(2026, 12, 2, 3, 0, tzinfo=UTC)


def _quote(
    cmc_id: int,
    symbol: str,
    market_cap: float,
    return_90d: float | None,
    *,
    return_7d: float | None = 1.0,
    return_30d: float | None = 4.0,
) -> AltcoinQuote:
    return AltcoinQuote(
        cmc_id=cmc_id,
        symbol=symbol,
        name=symbol,
        market_cap=market_cap,
        return_7d=return_7d,
        return_30d=return_30d,
        return_90d=return_90d,
    )


def _cohort(winners: int, losers: int, ties: int = 0) -> list[AltcoinQuote]:
    quotes: list[AltcoinQuote] = []
    cursor = 1_000
    for index in range(winners):
        quotes.append(_quote(1000 + index, f"W{index}", cursor, 20.0))
        cursor -= 1
    for index in range(losers):
        quotes.append(_quote(2000 + index, f"L{index}", cursor, 0.0))
        cursor -= 1
    for index in range(ties):
        quotes.append(_quote(3000 + index, f"T{index}", cursor, 10.0))
        cursor -= 1
    return quotes


def test_index_uses_strict_90d_outperformance_against_bitcoin() -> None:
    scored = compute_altcoin_season(
        _cohort(37, 12, ties=1),
        btc_return_7d=1.0,
        btc_return_30d=4.0,
        btc_return_90d=10.0,
    )
    assert scored.sample_size == 50
    assert scored.outperforming_count == 37
    assert scored.index == 74.0
    assert scored.season == "NEUTRAL"
    assert scored.leaders[0].symbol == "W0"
    assert scored.laggards[0].return_90d_pct == 0.0


def test_thresholds_are_75_and_25() -> None:
    alt = compute_altcoin_season(
        _cohort(38, 12),
        btc_return_7d=0.0,
        btc_return_30d=0.0,
        btc_return_90d=10.0,
    )
    btc = compute_altcoin_season(
        _cohort(12, 38),
        btc_return_7d=0.0,
        btc_return_30d=0.0,
        btc_return_90d=10.0,
    )
    assert alt.index == 76.0
    assert alt.season == "ALTCOIN_SEASON"
    assert btc.index == 24.0
    assert btc.season == "BITCOIN_SEASON"


def test_short_cohort_keeps_the_index_and_withholds_the_season_label() -> None:
    scored = compute_altcoin_season(
        _cohort(10, 10),
        btc_return_7d=1.0,
        btc_return_30d=1.0,
        btc_return_90d=10.0,
    )
    assert scored.sample_size == 20
    assert scored.index == 50.0
    assert scored.season is None
    assert scored.sample_sufficient is False


def test_missing_90d_prints_do_not_fill_the_cohort() -> None:
    quotes = _cohort(49, 0)
    quotes.append(_quote(9, "GAP", 10_000, None))
    quotes.append(_quote(8, "TAIL", 1, 80.0))
    scored = compute_altcoin_season(
        quotes,
        btc_return_7d=1.0,
        btc_return_30d=1.0,
        btc_return_90d=10.0,
    )
    assert scored.sample_size == 50
    assert scored.missing_90d_skipped == 1
    assert scored.leaders[0].symbol == "TAIL"
    assert all(coin.symbol != "GAP" for coin in scored.leaders)


def test_same_cohort_7d_breadth_is_not_the_headline_index() -> None:
    quotes = [
        _quote(index, f"A{index}", 1_000 - index, 30.0, return_7d=-5.0)
        for index in range(50)
    ]
    scored = compute_altcoin_season(
        quotes,
        btc_return_7d=0.0,
        btc_return_30d=0.0,
        btc_return_90d=10.0,
    )
    by_horizon = {item.horizon: item for item in scored.horizons}
    assert scored.index == 100.0
    assert by_horizon["7d"].index == 0.0
    assert by_horizon["7d"].sample_size == 50


def _listing(
    cmc_id: int,
    symbol: str,
    market_cap: float,
    change_90d: float | None,
    tags: list[str],
) -> dict[str, object]:
    quote: dict[str, object] = {
        "price": 1.0,
        "market_cap": market_cap,
        "volume_24h": 1_000_000.0,
        "percent_change_7d": 1.0,
        "percent_change_30d": 4.0,
    }
    if change_90d is not None:
        quote["percent_change_90d"] = change_90d
    return {
        "id": cmc_id,
        "symbol": symbol,
        "name": symbol,
        "tags": tags,
        "quote": {"USD": quote},
    }


class _AllowAll(CapabilityMap):
    def allows(self, endpoint: str, credential: str | None = None) -> bool:
        return True


class _Gateway:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    async def fetch(
        self,
        endpoint: str,
        params: dict[str, object],
        _ttl: int | None = None,
        _override: str | None = None,
    ) -> tuple[dict[str, object], FetchMeta]:
        assert endpoint == "/v1/cryptocurrency/listings/latest"
        assert params["limit"] == 200
        return {"data": self.rows, "status": {"error_code": 0}}, FetchMeta(
            data_mode="LIVE",
            freshness="FRESH",
            cache_hit=False,
            credit_cost=1,
            source_timestamp=NOW,
            retrieved_at=NOW,
        )


@pytest.mark.asyncio
async def test_service_excludes_stables_wrappers_and_labels_altcoin_season() -> None:
    rows = [
        _listing(1, "BTC", 2_000_000_000_000, 10.0, ["layer-1"]),
        _listing(825, "USDT", 1_500_000_000_000, 0.1, ["stablecoin"]),
        _listing(3717, "WBTC", 900_000_000_000, 10.2, ["wrapped-tokens"]),
    ]
    for index in range(40):
        rows.append(_listing(5000 + index, f"W{index}", 800_000_000_000 - index, 25.0, ["defi"]))
    for index in range(10):
        rows.append(_listing(6000 + index, f"L{index}", 100_000_000 - index, 1.0, ["defi"]))
    deps = ServiceDeps(
        gateway=_Gateway(rows),
        evidence=MemoryEvidence(),
        assets=AssetBook(),
        sectors=SectorBook(),
        capabilities=_AllowAll(),
        now=lambda: NOW,
    )
    result = await get_altcoin_season_index(deps=deps, quote_currency="USD")
    assert result.status == EvidenceStatus.OK
    assert result.tool == "get_altcoin_season_index"
    assert result.data.index == 80.0
    assert result.data.season == "ALTCOIN_SEASON"
    assert result.data.sample_size == 50
    assert result.data.outperforming_count == 40
    assert result.data.btc_return_90d_pct == 10.0
    assert result.data.exclusions.verified_stablecoin == 1
    assert result.data.exclusions.wrapped_asset == 1
    assert result.methodology.version == "altseason_v1"
    assert result.evidence.cmc_endpoints_called == ["/v1/cryptocurrency/listings/latest"]
