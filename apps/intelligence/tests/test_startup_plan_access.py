"""Basic may call documented k-line and v5 OHLCV; Startup-only stays closed."""

from datetime import UTC, datetime

from app.adapters.normalizer import ohlcv_points, parse_ohlcv_bars
from app.core.config import get_settings
from app.services.intelligence import OHLCV, PERFORMANCE, CapabilityMap

KLINE = "/v1/k-line/candles"
POINTS = "/v1/k-line/points"
TRENDING = "/v1/cryptocurrency/trending/latest"
LISTINGS_NEW = "/v1/cryptocurrency/listings/new"
DEX_SECURITY = "/v1/dex/security/detail"
DEX_TRENDING = "/v1/dex/tokens/trending/list"
SPOT_PAIRS = "/v4/dex/spot-pairs/latest"
AIRDROPS = "/v1/cryptocurrency/airdrops"
HOLDERS_TREND = "/v1/dex/holders/trend/list"


def _stale_matrix(monkeypatch) -> None:
    def _entry(_self: CapabilityMap, endpoint: str):
        if endpoint in {KLINE, POINTS, OHLCV, PERFORMANCE, TRENDING, LISTINGS_NEW}:
            return (
                "2026-11-22T16:30:18Z",
                {"status": "TIER_RESTRICTED", "http_status": 403, "cmc_error_code": 1006},
            )
        return None, None

    monkeypatch.setattr(CapabilityMap, "_matrix_entry", _entry)


def test_basic_allows_kline_despite_stale_matrix(monkeypatch) -> None:
    monkeypatch.setenv("CMC_QUOTA_PROFILE", "basic")
    monkeypatch.setenv("FORCE_SIMULATE_BASIC_TIER", "false")
    get_settings.cache_clear()
    _stale_matrix(monkeypatch)
    try:
        cap = CapabilityMap()
        assert cap.allows(KLINE, None) is True
        assert cap.allows(POINTS, None) is True
        assert cap.allows(OHLCV, None) is True
        assert cap.allows(PERFORMANCE, None) is True
        assert cap.allows(TRENDING, None) is False
        assert cap.allows(LISTINGS_NEW, None) is False
        assert cap.allows(DEX_SECURITY, None) is True
        assert cap.allows(SPOT_PAIRS, None) is True
        assert cap.allows(DEX_TRENDING, None) is False
        assert cap.allows(AIRDROPS, None) is False
        assert cap.allows(HOLDERS_TREND, None) is False
    finally:
        get_settings.cache_clear()


def test_startup_allows_trending_unless_basic_is_simulated(monkeypatch) -> None:
    monkeypatch.setenv("CMC_QUOTA_PROFILE", "startup")
    monkeypatch.setenv("FORCE_SIMULATE_BASIC_TIER", "false")
    get_settings.cache_clear()
    _stale_matrix(monkeypatch)
    try:
        cap = CapabilityMap()
        assert cap.allows(TRENDING, None) is True
        assert cap.allows(LISTINGS_NEW, None) is True
        assert cap.allows(AIRDROPS, None) is True
        assert cap.allows(HOLDERS_TREND, None) is True
        monkeypatch.setenv("FORCE_SIMULATE_BASIC_TIER", "true")
        get_settings.cache_clear()
        assert cap.allows(TRENDING, None) is False
        assert cap.allows(KLINE, None) is True
        assert cap.allows(OHLCV, None) is True
        assert cap.allows(DEX_SECURITY, None) is True
        assert cap.allows(DEX_TRENDING, None) is False
        assert cap.allows(AIRDROPS, None) is False
        assert cap.allows(HOLDERS_TREND, None) is False
    finally:
        get_settings.cache_clear()


def test_startup_list_ranks_and_asset_signals_parse() -> None:
    from app.services.intelligence import _cmc_id_ranks, parse_airdrop, parse_holder_trend

    ranks = _cmc_id_ranks({"data": [{"id": 1}, {"id": "nope"}, {"id": 5426}]})
    assert ranks == {1: 1, 5426: 2}
    drop = parse_airdrop(
        {
            "data": [
                {
                    "status": "ONGOING",
                    "project_name": "Example",
                    "end_date": "2026-12-20T00:00:00.000Z",
                }
            ]
        }
    )
    assert drop is not None
    assert drop.status == "ONGOING"
    trend = parse_holder_trend(
        {
            "data": [
                {"holders": "100", "holdingRatioOfTop10": "0.2", "holdingRatioOfTop100": "0.4"},
                {"holders": "120", "holdingRatioOfTop10": "0.18", "holdingRatioOfTop100": "0.41"},
            ]
        }
    )
    assert trend is not None
    assert trend.holders == 120
    assert trend.top10_holding_ratio == 0.18


def test_kline_and_v5_arrays_parse_to_closes() -> None:
    stamp = 1_705_363_200
    candles = {"data": [[1.23, 1.45, 1.20, 1.40, 50_000, stamp, 128]]}
    parsed = ohlcv_points(candles, "USD")
    assert parsed == [(datetime.fromtimestamp(stamp, tz=UTC), 1.40)]
    bars = parse_ohlcv_bars(candles, "USD", cmc_id=42)
    assert bars[42][0]["open"] == 1.23
    assert bars[42][0]["close"] == 1.40

    points = {"data": [[1.40, 50_000, stamp]]}
    assert ohlcv_points(points, "USD") == [(datetime.fromtimestamp(stamp, tz=UTC), 1.40)]

    v5 = {
        "data": [
            [
                10,
                12,
                9,
                11,
                100,
                1000,
                "2026-01-01T00:00:00.000Z",
                "2026-01-01T12:00:00.000Z",
                "2026-01-01T06:00:00.000Z",
                "2026-01-01T23:59:59.999Z",
            ]
        ]
    }
    v5_points = ohlcv_points(v5, "USD")
    assert len(v5_points) == 1
    assert v5_points[0][1] == 11.0
    assert v5_points[0][0] == datetime(2026, 1, 1, 23, 59, 59, 999000, tzinfo=UTC)

    legacy = {
        "data": {
            "id": 1,
            "quotes": [
                {
                    "time_close": "2026-01-02T00:00:00.000Z",
                    "quote": {"USD": {"close": 20, "open": 19, "high": 21, "low": 18, "volume": 5}},
                }
            ],
        }
    }
    assert ohlcv_points(legacy, "USD")[0][1] == 20.0
    assert parse_ohlcv_bars(legacy, "USD")[1][0]["close"] == 20.0
