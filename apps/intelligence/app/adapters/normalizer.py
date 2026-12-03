import asyncio
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

# Allow Unicode alphanumeric tickers matching SYMBOL_PATH_PATTERN without punctuation.
_SYMBOL = re.compile(r"^[^\W_]{1,20}$")


@dataclass(frozen=True)
class SymbolResolution:
    ids: dict[str, int]
    limitations: list[str]
    ambiguous_symbols: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    unresolved_symbols: list[str] = field(default_factory=list)


def choose_ids(
    symbols: Sequence[str],
    rows: Sequence[Mapping[str, object]],
) -> SymbolResolution:
    requested: list[str] = []
    seen: set[str] = set()
    for symbol in symbols:
        normalized = str(symbol).strip().upper()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        requested.append(normalized)

    grouped: dict[str, dict[int, int | None]] = {}
    for row in rows:
        symbol = str(row.get("symbol", "")).strip().upper()
        cmc_id = row.get("cmc_id")
        if symbol not in seen or not isinstance(cmc_id, int):
            continue
        rank = row.get("rank")
        rank_value = rank if isinstance(rank, int) else None
        current = grouped.setdefault(symbol, {})
        previous = current.get(cmc_id)
        if previous is None or _rank_sort(rank_value) < _rank_sort(previous):
            current[cmc_id] = rank_value

    ids: dict[str, int] = {}
    limitations: list[str] = []
    ambiguous_symbols: dict[str, list[dict[str, object]]] = {}
    unresolved_symbols: list[str] = []
    for symbol in requested:
        candidates = grouped.get(symbol, {})
        if not candidates:
            limitations.append(f"{symbol} was not found in market_assets")
            unresolved_symbols.append(symbol)
            continue
        best_id = min(candidates, key=lambda cmc_id: _rank_sort(candidates[cmc_id]) + (cmc_id,))
        ids[symbol] = best_id
        if len(candidates) > 1:
            rank = candidates[best_id]
            ordered = sorted(
                candidates.items(),
                key=lambda item: _rank_sort(item[1]) + (item[0],),
            )
            ambiguous_symbols[symbol] = [
                {"cmc_id": cid, "rank": r} for cid, r in ordered[:5]
            ]
            note = (
                f"{symbol} matched {len(candidates)} assets; "
                f"resolved to cmc_id {best_id} at rank {rank} (AMBIGUOUS_SYMBOL_RANK_SELECTED)"
            )
            limitations.append(note)
    return SymbolResolution(
        ids=ids,
        limitations=limitations,
        ambiguous_symbols=ambiguous_symbols,
        unresolved_symbols=unresolved_symbols,
    )


async def resolve_symbols_to_ids(
    symbols: list[str],
    rows: Sequence[Mapping[str, object]] | None = None,
) -> SymbolResolution:
    source = rows if rows is not None else await asyncio.to_thread(_load_market_assets, symbols)
    return choose_ids(symbols, source)


def _rank_sort(rank: int | None) -> tuple[int, int]:
    if rank is None:
        return (1, 10**9)
    return (0, rank)


def _load_market_assets(symbols: Sequence[str]) -> list[dict[str, object]]:
    from app.core.db import supabase_client

    safe = []
    seen: set[str] = set()
    for symbol in symbols:
        normalized = str(symbol).strip().upper()
        if normalized in seen or _SYMBOL.fullmatch(normalized) is None:
            continue
        seen.add(normalized)
        safe.append(normalized)
    if not safe:
        return []
    client = supabase_client()
    filters = ",".join(f"symbol.ilike.{symbol}" for symbol in safe)
    response = client.table("market_assets").select("cmc_id,symbol,rank").or_(filters).execute()
    data = response.data or []
    rows = [row for row in data if isinstance(row, dict)]
    found_syms = {
        str(row.get("symbol") or "").strip().upper()
        for row in rows
        if isinstance(row.get("cmc_id"), int)
    }
    missing = [symbol for symbol in safe if symbol not in found_syms]
    if missing:
        try:
            hg_filters = ",".join(f"symbol.ilike.{symbol}" for symbol in missing)
            hg_resp = (
                client.table("hg_assets")
                .select("canonical_provider_id,symbol")
                .eq("canonical_provider", "coinmarketcap")
                .or_(hg_filters)
                .execute()
            )
            for row in hg_resp.data or []:
                if not isinstance(row, dict):
                    continue
                raw_id = str(row.get("canonical_provider_id") or "").strip()
                raw_sym = str(row.get("symbol") or "").strip()
                if raw_id.isdigit() and raw_sym:
                    cmc_id = int(raw_id)
                    if cmc_id > 0:
                        rows.append({"cmc_id": cmc_id, "symbol": raw_sym, "rank": None})
        except Exception:
            pass
    return rows


def as_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    return None


def quote_of(asset: Mapping[str, object], currency: str) -> dict[str, object]:
    """Read one conversion from a v2 quote map or a v3 quote array."""
    quote = asset.get("quote")
    target = currency.strip().upper() or "USD"
    if isinstance(quote, dict):
        block = quote.get(currency) or quote.get(target)
        return block if isinstance(block, dict) else {}
    if isinstance(quote, list):
        for block in quote:
            if not isinstance(block, dict):
                continue
            symbol = str(block.get("symbol") or "").strip().upper()
            if symbol == target or (target == "USD" and block.get("id") == 2781):
                return block
    return {}


def tag_labels(tags: object) -> list[str]:
    """Normalize CMC tags whether they are strings or v3 tag objects."""
    if not isinstance(tags, list):
        return []
    labels: list[str] = []
    for item in tags:
        if isinstance(item, str) and item.strip():
            labels.append(item.strip())
        elif isinstance(item, dict):
            slug = item.get("slug") or item.get("name")
            if isinstance(slug, str) and slug.strip():
                labels.append(slug.strip())
    return list(dict.fromkeys(labels))


def listing_rows(payload: Mapping[str, object]) -> list[dict[str, object]]:
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def keyed_assets(payload: Mapping[str, object]) -> list[dict[str, object]]:
    data = payload.get("data")
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        if "quotes" in data or "symbol" in data:
            return [data]
        rows: list[dict[str, object]] = []
        for value in data.values():
            if isinstance(value, dict):
                rows.append(value)
            elif isinstance(value, list):
                rows.extend(item for item in value if isinstance(item, dict))
        return rows
    return []


def map_rows(payload: Mapping[str, object]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for row in listing_rows(payload) or keyed_assets(payload):
        cmc_id = row.get("id")
        if not isinstance(cmc_id, int):
            continue
        rank = row.get("rank")
        if not isinstance(rank, int):
            rank = row.get("cmc_rank")
        rows.append({"cmc_id": cmc_id, "symbol": row.get("symbol"), "rank": rank})
    return rows


def fear_greed(payload: Mapping[str, object]) -> tuple[float | None, str | None]:
    data = payload.get("data")
    row: dict[str, object] | None = None
    if isinstance(data, list) and data and isinstance(data[0], dict):
        row = data[0]
    elif isinstance(data, dict):
        row = data
    if row is None:
        return None, None
    label = row.get("value_classification")
    return as_float(row.get("value")), label if isinstance(label, str) else None


def global_quote(payload: Mapping[str, object], currency: str) -> dict[str, float | None]:
    data = payload.get("data")
    if not isinstance(data, dict):
        return {}
    block = quote_of(data, currency)
    btc_dom = as_float(data.get("btc_dominance"))
    dominance_change = as_float(data.get("btc_dominance_24h_percentage_change"))
    if dominance_change is None:
        prior = as_float(data.get("btc_dominance_yesterday"))
        if (
            btc_dom is not None
            and prior is not None
            and 0.0 <= btc_dom <= 100.0
            and 0.0 <= prior <= 100.0
        ):
            # CMC btc_dominance_24h_percentage_change is percentage-point delta (current - prior)
            dominance_change = btc_dom - prior
    mcap_now = as_float(block.get("total_market_cap"))
    mcap_prev = as_float(block.get("total_market_cap_yesterday"))
    mcap_change_24h = as_float(block.get("total_market_cap_yesterday_percentage_change"))
    if mcap_now is not None and mcap_prev is not None and mcap_prev > 0.0:
        mcap_change_24h = ((mcap_now / mcap_prev) - 1.0) * 100.0
    return {
        "total_market_cap": mcap_now,
        "total_volume_24h": as_float(block.get("total_volume_24h")),
        "total_market_cap_change_24h_pct": mcap_change_24h,
        "btc_dominance": btc_dom,
        "eth_dominance": as_float(data.get("eth_dominance")),
        "btc_dominance_change_24h": dominance_change,
    }


def global_historical_trends(
    payload: Mapping[str, object],
    currency: str = "USD",
) -> dict[str, float | None]:
    """Compute 7d/30d total market cap % changes and BTC dominance deltas from history."""
    empty: dict[str, float | None] = {
        "total_market_cap_change_7d_pct": None,
        "total_market_cap_change_30d_pct": None,
        "btc_dominance_change_7d": None,
        "btc_dominance_change_30d": None,
    }
    data = payload.get("data")
    quotes: object = data.get("quotes") if isinstance(data, dict) else data
    if not isinstance(quotes, list) or not quotes:
        return empty

    points: list[tuple[datetime, float | None, float | None]] = []
    for idx, entry in enumerate(quotes):
        if not isinstance(entry, dict):
            continue
        ts = _parse_time(entry.get("timestamp"))
        if ts is None:
            ts = datetime.fromtimestamp(idx, tz=UTC)
        block = quote_of(entry, currency)
        mcap = as_float(block.get("total_market_cap"))
        if mcap is None:
            mcap = as_float(entry.get("total_market_cap"))
        btc_dom = as_float(entry.get("btc_dominance"))
        if btc_dom is None:
            btc_dom = as_float(block.get("btc_dominance"))
        points.append((ts, mcap, btc_dom))

    if len(points) < 2:
        return empty
    points.sort(key=lambda item: item[0])

    latest_mcap = points[-1][1]
    latest_dom = points[-1][2]

    def _pct_delta(prior: float | None, current: float | None) -> float | None:
        if prior is None or current is None or prior <= 0:
            return None
        return ((current / prior) - 1.0) * 100.0

    def _pp_delta(prior: float | None, current: float | None) -> float | None:
        if prior is None or current is None:
            return None
        return current - prior

    prior_7 = points[-8] if len(points) >= 8 else (points[0] if len(points) >= 7 else None)
    prior_30 = points[-31] if len(points) >= 31 else (points[0] if len(points) >= 28 else None)

    return {
        "total_market_cap_change_7d_pct": (
            _pct_delta(prior_7[1], latest_mcap) if prior_7 is not None else None
        ),
        "total_market_cap_change_30d_pct": (
            _pct_delta(prior_30[1], latest_mcap) if prior_30 is not None else None
        ),
        "btc_dominance_change_7d": (
            _pp_delta(prior_7[2], latest_dom) if prior_7 is not None else None
        ),
        "btc_dominance_change_30d": (
            _pp_delta(prior_30[2], latest_dom) if prior_30 is not None else None
        ),
    }


def fear_greed_historical_trends(payload: Mapping[str, object]) -> dict[str, float | None]:
    """Compute 7d and 30d Fear & Greed averages and deltas from historical observations."""
    empty: dict[str, float | None] = {
        "fear_greed_avg_7d": None,
        "fear_greed_avg_30d": None,
        "fear_greed_change_7d": None,
        "fear_greed_change_30d": None,
    }
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        return empty

    points: list[tuple[datetime, float]] = []
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            continue
        val = as_float(entry.get("value"))
        if val is None:
            continue
        ts = _parse_time(entry.get("timestamp") or entry.get("update_time"))
        if ts is None:
            ts = datetime.fromtimestamp(idx, tz=UTC)
        points.append((ts, val))

    if not points:
        return empty
    points.sort(key=lambda item: item[0])
    values = [val for _, val in points]
    latest = values[-1]

    avg_7 = sum(values[-7:]) / 7.0 if len(values) >= 7 else None
    avg_30 = sum(values[-30:]) / len(values[-30:]) if len(values) >= 28 else None
    prior_7 = values[-8] if len(values) >= 8 else (values[0] if len(values) >= 7 else None)
    prior_30 = values[-31] if len(values) >= 31 else (values[0] if len(values) >= 28 else None)

    return {
        "fear_greed_avg_7d": avg_7,
        "fear_greed_avg_30d": avg_30,
        "fear_greed_change_7d": (latest - prior_7) if prior_7 is not None else None,
        "fear_greed_change_30d": (latest - prior_30) if prior_30 is not None else None,
    }


@dataclass(frozen=True)
class ParsedDerivatives:
    funding_rate: float | None
    open_interest: float | None
    liquidations_24h: float | None
    market_pair_count: int | None
    sampled_pair_count: int
    open_interest_pairs_included: int
    outlier_pairs_excluded: int
    market_pairs: list[dict[str, object]]
    is_v5_nested: bool
    limitations: list[str]
    clean_open_interest: float | None = None
    clean_oi_pair_count: int = 0
    cmc_excluded_venue_open_interest: float | None = None
    cmc_excluded_venue_pair_count: int = 0
    cmc_excluded_venue_oi_share_pct: float | None = None
    locally_excluded_open_interest: float | None = None
    locally_excluded_pair_count: int = 0
    cmc_outlier_excluded_open_interest: float | None = None
    cmc_outlier_excluded_pair_count: int = 0
    raw_source_open_interest: float | None = None
    earliest_pair_timestamp: str | None = None
    latest_pair_timestamp: str | None = None
    pair_timestamp_spread_seconds: float | None = None
    venue_count: int | None = None
    top1_venue_oi_share_pct: float | None = None
    top3_venue_oi_share_pct: float | None = None
    venue_hhi: float | None = None
    funding_observations_count: int | None = None
    funding_missing_count: int | None = None
    warnings: list[str] = field(default_factory=list)
    quote_currency: str = "USD"


def _format_quote_amount(amount: float, currency: str) -> str:
    norm = currency.strip().upper() or "USD"
    return f"${amount:,.2f}" if norm == "USD" else f"{norm} {amount:,.2f}"


DEFAULT_MAX_PRICE_DEVIATION_PCT = 0.05
DEFAULT_MAX_INDEX_BASIS_ABS = 0.02
DEFAULT_MAX_COMPARABILITY_SKEW_SECONDS = 600.0
DEFAULT_MIN_COMPARABILITY_GROUP_SIZE = 3
DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES = 10.0


def _pair_base_asset(pair_symbol: str | None) -> str | None:
    if not pair_symbol or "/" not in pair_symbol:
        return None
    base_part = pair_symbol.split("/", 1)[0].strip().upper()
    return base_part or None


def _pair_quote_asset(pair_symbol: str | None) -> str | None:
    if not pair_symbol or "/" not in pair_symbol:
        return None
    parts = pair_symbol.split("/", 1)
    quote_part = parts[1].strip().upper()
    return quote_part or None


def _comparability_group_key(
    obs: Mapping[str, object],
    target_currency: str,
) -> tuple[str, str, str, str, str, str] | None:
    category = str(obs.get("category") or "").strip().lower()
    pair_sym_raw = obs.get("market_pair_symbol")
    pair_sym = pair_sym_raw if isinstance(pair_sym_raw, str) else None
    base_asset = _pair_base_asset(pair_sym) or ""
    pair_quote = _pair_quote_asset(pair_sym)
    convert_sym = str(obs.get("quote_currency") or target_currency).strip().upper()
    settlement_sym = str(
        obs.get("_settlement_currency") or obs.get("settlement_currency") or ""
    ).strip().upper()
    mult_raw = (
        obs.get("_contract_multiplier")
        if obs.get("_contract_multiplier") is not None
        else obs.get("contract_multiplier")
    )
    mult_key = (
        f"{float(mult_raw):.6g}"
        if isinstance(mult_raw, (int, float)) and not isinstance(mult_raw, bool) and mult_raw > 0
        else "1"
    )
    if not category or not pair_quote or not convert_sym:
        return None
    return (category, base_asset, pair_quote, convert_sym, settlement_sym, mult_key)


def _median_float(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _comparable_group_medians(
    observations: list[dict[str, object]],
    *,
    target_currency: str,
    max_skew_seconds: float,
    min_group_size: int,
) -> dict[tuple[str, str, str, str, str, str], tuple[float, float]]:
    """Compute reference (median_price, median_epoch) per strictly comparable contract group."""
    buckets: dict[tuple[str, str, str, str, str, str], list[tuple[float, float]]] = {}
    for obs in observations:
        if obs.get("outlier_detected") is True:
            continue
        group_key = _comparability_group_key(obs, target_currency)
        price = obs.get("price")
        parsed_ts = _parse_time(obs.get("last_updated"))
        if (
            group_key is None
            or not isinstance(price, (int, float))
            or isinstance(price, bool)
            or not math.isfinite(price)
            or price <= 0.0
            or parsed_ts is None
        ):
            continue
        buckets.setdefault(group_key, []).append((float(price), parsed_ts.timestamp()))

    medians: dict[tuple[str, str, str, str, str, str], tuple[float, float]] = {}
    for key, entries in buckets.items():
        if len(entries) < min_group_size:
            continue
        ts_median = _median_float([ts for _, ts in entries])
        sync_prices = [
            price for price, ts in entries if abs(ts - ts_median) <= max_skew_seconds
        ]
        if len(sync_prices) < min_group_size:
            continue
        medians[key] = (_median_float(sync_prices), ts_median)
    return medians


def parse_derivatives_pairs(
    payload: Mapping[str, object],
    currency: str = "USD",
    *,
    expected_symbol: str | None = None,
    expected_cmc_id: int | None = None,
    usd_per_quote: float | None = None,
    max_price_deviation_pct: float = DEFAULT_MAX_PRICE_DEVIATION_PCT,
    max_index_basis_abs: float = DEFAULT_MAX_INDEX_BASIS_ABS,
    max_comparability_skew_seconds: float = DEFAULT_MAX_COMPARABILITY_SKEW_SECONDS,
    min_comparability_group_size: int = DEFAULT_MIN_COMPARABILITY_GROUP_SIZE,
    max_timestamp_skew_minutes: float = DEFAULT_MAX_DERIVATIVES_TIMESTAMP_SKEW_MINUTES,
) -> ParsedDerivatives:
    """Parse CMC v5 nested derivatives market-pairs safely without unsafe cross-exchange merges."""
    target_currency = currency.strip().upper() or "USD"
    data = payload.get("data")
    block: Mapping[str, object]
    if isinstance(data, dict):
        block = data
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        block = data[0]
    else:
        return ParsedDerivatives(
            funding_rate=None,
            open_interest=None,
            liquidations_24h=None,
            market_pair_count=None,
            sampled_pair_count=0,
            open_interest_pairs_included=0,
            outlier_pairs_excluded=0,
            market_pairs=[],
            is_v5_nested=False,
            limitations=["Derivatives payload was empty or malformed."],
            quote_currency=target_currency,
        )

    raw_pairs = block.get("market_pairs")
    pair_dicts = (
        [item for item in raw_pairs if isinstance(item, dict)]
        if isinstance(raw_pairs, list)
        else []
    )
    num_pairs_raw = block.get("num_market_pairs")
    reported_total = (
        num_pairs_raw
        if isinstance(num_pairs_raw, int)
        and not isinstance(num_pairs_raw, bool)
        and num_pairs_raw >= 0
        else None
    )

    has_nested_v5 = reported_total is not None or any(
        any(k in item for k in ("quotes", "exchange_reported_quotes", "exchange", "market_id"))
        for item in pair_dicts
    )

    if not has_nested_v5:
        flat_funding = as_float(block.get("funding_rate"))
        flat_oi = as_float(block.get("open_interest"))
        flat_liq = as_float(block.get("liquidations_24h"))
        pair_count = len(raw_pairs) if isinstance(raw_pairs, list) else None
        notes: list[str] = []
        if flat_funding is None and flat_oi is None and flat_liq is None:
            notes.append("Derivatives response contained no extractable metrics.")
        return ParsedDerivatives(
            funding_rate=flat_funding,
            open_interest=flat_oi,
            liquidations_24h=flat_liq,
            market_pair_count=pair_count,
            sampled_pair_count=len(pair_dicts),
            open_interest_pairs_included=1 if flat_oi is not None else 0,
            outlier_pairs_excluded=0,
            market_pairs=[],
            is_v5_nested=False,
            limitations=notes,
            quote_currency=target_currency,
        )

    norm_symbol = expected_symbol.strip().upper() if expected_symbol else None
    usd_scale = (
        1.0 / usd_per_quote
        if target_currency not in {"USD", "USDT", "USDC"}
        and usd_per_quote is not None
        and usd_per_quote > 0.0
        else None
    )
    converted_from_usd = False
    left_in_usd = False
    seen_keys: set[object] = set()
    observations: list[dict[str, object]] = []
    oi_sum = 0.0
    raw_source_oi = 0.0
    has_any_oi = False
    clean_oi = 0.0
    cmc_excluded_oi = 0.0
    locally_excluded_oi = 0.0
    cmc_outlier_oi = 0.0
    oi_included = 0
    clean_pair_count = 0
    cmc_excluded_pair_count = 0
    locally_excluded_count = 0
    outlier_excluded = 0
    cmc_outlier_excluded = 0
    local_dislocation_excluded = 0
    spot_excluded = 0
    duplicate_pairs_skipped = 0
    quote_attributed_excluded = 0
    zero_oi_active_count = 0
    max_oi = 0.0
    max_oi_exchange: str | None = None
    cmc_outlier_names: list[str] = []
    local_outlier_names: list[str] = []
    funding_pair_count = 0
    seen_venue_contracts: set[object] = set()

    for idx, pair in enumerate(pair_dicts):
        market_id = pair.get("market_id")
        valid_market_id = (
            market_id if isinstance(market_id, int) and not isinstance(market_id, bool) else None
        )
        exchange = pair.get("exchange") if isinstance(pair.get("exchange"), dict) else {}
        exchange_id = exchange.get("exchange_id")
        valid_exchange_id = (
            exchange_id
            if isinstance(exchange_id, int) and not isinstance(exchange_id, bool)
            else None
        )
        exchange_name = (
            exchange.get("exchange_name")
            if isinstance(exchange.get("exchange_name"), str)
            else None
        )
        exchange_slug = (
            exchange.get("exchange_slug")
            if isinstance(exchange.get("exchange_slug"), str)
            else None
        )
        pair_symbol = (
            pair.get("market_pair_symbol")
            if isinstance(pair.get("market_pair_symbol"), str)
            else None
        )
        category = pair.get("category") if isinstance(pair.get("category"), str) else None

        base_id_raw = pair.get("base_currency_id") or pair.get("base_id")
        if (
            expected_cmc_id is not None
            and isinstance(base_id_raw, int)
            and not isinstance(base_id_raw, bool)
            and base_id_raw != expected_cmc_id
        ):
            quote_attributed_excluded += 1
            continue
        base_sym_raw = pair.get("base_currency_symbol") or pair.get("base_symbol")
        if (
            norm_symbol is not None
            and isinstance(base_sym_raw, str)
            and base_sym_raw.strip()
            and base_sym_raw.strip().upper() != norm_symbol
        ):
            quote_attributed_excluded += 1
            continue
        if norm_symbol is not None and pair_symbol and "/" in pair_symbol:
            base_part = pair_symbol.split("/", 1)[0].strip().upper()
            if base_part and base_part != norm_symbol:
                quote_attributed_excluded += 1
                continue

        quote_entry = _matching_v5_quote(pair.get("quotes"), target_currency)
        used_usd_fallback = False
        if not quote_entry and target_currency not in {"USD", "USDT", "USDC"}:
            quote_entry = _matching_v5_quote(pair.get("quotes"), "USD")
            if quote_entry:
                used_usd_fallback = True
        reported_entry = _matching_v5_quote(pair.get("exchange_reported_quotes"), target_currency)
        if not reported_entry:
            reported_entry = _matching_v5_quote(pair.get("exchange_reported_quotes"), "USD")
        if (
            not reported_entry
            and isinstance(pair.get("exchange_reported_quotes"), list)
            and pair["exchange_reported_quotes"]
            and isinstance(pair["exchange_reported_quotes"][0], dict)
        ):
            reported_entry = pair["exchange_reported_quotes"][0]
        quote_sym = quote_entry.get("convert_symbol") or reported_entry.get("convert_symbol")
        settlement_raw = (
            pair.get("settlement_currency")
            or pair.get("margin_currency")
            or quote_entry.get("settlement_currency")
            or reported_entry.get("settlement_currency")
        )
        settlement_sym = (
            str(settlement_raw).strip().upper()
            if isinstance(settlement_raw, str) and settlement_raw.strip()
            else ""
        )
        mult_val = as_float(pair.get("contract_multiplier") or pair.get("multiplier"))
        if mult_val is not None and mult_val <= 0:
            mult_val = None
        mult_key = f"{mult_val:.6g}" if mult_val is not None else "1"
        convert_key = (
            str(quote_sym).strip().upper()
            if isinstance(quote_sym, str) and quote_sym.strip()
            else target_currency
        )

        dedup_key: object
        if valid_market_id is not None:
            dedup_key = ("market_id", valid_market_id)
        elif valid_exchange_id is not None or pair_symbol is not None:
            dedup_key = ("tuple", valid_exchange_id, pair_symbol, category)
        else:
            dedup_key = ("idx", idx)
        if dedup_key in seen_keys:
            duplicate_pairs_skipped += 1
            continue

        ex_identity = (
            valid_exchange_id
            if valid_exchange_id is not None
            else (
                exchange_slug.strip().lower()
                if exchange_slug
                else (exchange_name.strip().lower() if exchange_name else None)
            )
        )
        venue_contract_key: object | None = None
        if ex_identity is not None and pair_symbol is not None:
            venue_contract_key = (
                "venue_contract",
                ex_identity,
                pair_symbol.strip().upper(),
                (category or "").strip().lower(),
                convert_key,
                settlement_sym,
                mult_key,
            )
            if venue_contract_key in seen_venue_contracts:
                duplicate_pairs_skipped += 1
                continue
        seen_keys.add(dedup_key)
        if venue_contract_key is not None:
            seen_venue_contracts.add(venue_contract_key)

        reported_sym_raw = reported_entry.get("convert_symbol") or reported_entry.get("symbol")
        reported_sym = (
            str(reported_sym_raw).strip().upper()
            if isinstance(reported_sym_raw, str) and reported_sym_raw.strip()
            else ""
        )
        pair_scale = 1.0
        pair_quote_currency: str | None = quote_sym if isinstance(quote_sym, str) else None
        if used_usd_fallback:
            if usd_scale is not None:
                pair_scale = usd_scale
                pair_quote_currency = target_currency
                converted_from_usd = True
            else:
                pair_quote_currency = "USD"
                left_in_usd = True

        price_from_quote = False
        price = as_float(quote_entry.get("price"))
        if price is not None:
            price_from_quote = True
        else:
            price = as_float(reported_entry.get("price"))
        if price is not None and price <= 0.0:
            price = None
        if price is not None and pair_scale != 1.0:
            if price_from_quote or reported_sym in {"USD", "USDT", "USDC"}:
                price = price * pair_scale

        volume_24h = as_float(quote_entry.get("volume_24h"))
        if volume_24h is not None and volume_24h < 0.0:
            volume_24h = None
        if volume_24h is not None and pair_scale != 1.0:
            volume_24h = volume_24h * pair_scale

        oi_from_quote = False
        open_interest = as_float(quote_entry.get("open_interest"))
        if open_interest is not None:
            oi_from_quote = True
        else:
            open_interest = as_float(reported_entry.get("open_interest"))
        if open_interest is not None and open_interest < 0.0:
            open_interest = None
        if open_interest is not None and pair_scale != 1.0:
            if oi_from_quote or reported_sym in {"USD", "USDT", "USDC"}:
                open_interest = open_interest * pair_scale

        funding_rate = as_float(reported_entry.get("funding_rate"))
        if funding_rate is None:
            funding_rate = as_float(quote_entry.get("funding_rate"))
        if funding_rate is not None:
            funding_pair_count += 1

        index_price = as_float(reported_entry.get("index_price"))
        if index_price is not None and index_price <= 0.0:
            index_price = None
        if (
            index_price is not None
            and pair_scale != 1.0
            and reported_sym in {"USD", "USDT", "USDC"}
        ):
            index_price = index_price * pair_scale
        index_basis = as_float(reported_entry.get("index_basis"))
        outlier_raw = pair.get("outlier_detected")
        outlier_detected = outlier_raw if isinstance(outlier_raw, bool) else None
        raw_exclusions = pair.get("exclusions")
        cmc_source_exclusions = (
            [str(item) for item in raw_exclusions if isinstance(item, str) and item.strip()]
            if isinstance(raw_exclusions, list)
            else []
        )
        local_exclusions: list[str] = []
        last_updated = quote_entry.get("last_updated") or reported_entry.get("last_updated")

        if category and category.strip().lower() == "spot":
            local_exclusions.append("non_derivative_spot_pair")

        is_zero_oi_with_volume = (
            open_interest is not None
            and open_interest == 0.0
            and volume_24h is not None
            and volume_24h > 0.0
        )
        if is_zero_oi_with_volume:
            local_exclusions.append("zero_oi_with_positive_volume")

        observations.append(
            {
                "market_id": valid_market_id,
                "exchange_id": valid_exchange_id,
                "exchange_name": exchange_name,
                "exchange_slug": exchange_slug,
                "market_pair_symbol": pair_symbol,
                "category": category,
                "quote_currency": pair_quote_currency,
                "price": price,
                "volume_24h": volume_24h,
                "open_interest": open_interest,
                "funding_rate": funding_rate,
                "index_price": index_price,
                "index_basis": index_basis,
                "outlier_detected": outlier_detected,
                "local_outlier_detected": False,
                "cmc_source_exclusions": cmc_source_exclusions,
                "local_exclusions": local_exclusions,
                "exclusions": [*cmc_source_exclusions, *local_exclusions],
                "included_in_open_interest": None,
                "last_updated": last_updated if isinstance(last_updated, str) else None,
                "_settlement_currency": settlement_sym,
                "_contract_multiplier": mult_val,
            }
        )

    resolved_quote_currency = (
        "USD" if (left_in_usd and not converted_from_usd) else target_currency
    )
    group_medians = _comparable_group_medians(
        observations,
        target_currency=resolved_quote_currency,
        max_skew_seconds=max_comparability_skew_seconds,
        min_group_size=min_comparability_group_size,
    )

    for obs in observations:
        local_ex = obs["local_exclusions"]
        assert isinstance(local_ex, list)
        cmc_ex = obs["cmc_source_exclusions"]
        assert isinstance(cmc_ex, list)

        category = str(obs.get("category") or "").strip().lower()
        obs_price = obs.get("price")
        obs_ts = _parse_time(obs.get("last_updated"))
        obs_basis = obs.get("index_basis")
        obs_index = obs.get("index_price")
        obs_oi = obs.get("open_interest")
        obs_outlier = obs.get("outlier_detected") is True
        ex_label = str(
            obs.get("exchange_name")
            or obs.get("exchange_slug")
            or obs.get("market_pair_symbol")
            or ""
        )

        if not obs_outlier and category == "perpetual" and isinstance(obs_basis, float):
            # Perpetual contracts should stay anchored to their index price.
            if abs(obs_basis) > max_index_basis_abs and "index_basis_outlier" not in local_ex:
                local_ex.append("index_basis_outlier")
        elif (
            not obs_outlier
            and category == "perpetual"
            and isinstance(obs_price, float)
            and isinstance(obs_index, float)
            and obs_index > 0.0
            and abs(obs_price - obs_index) / obs_index > max_index_basis_abs
            and "index_basis_outlier" not in local_ex
        ):
            local_ex.append("index_basis_outlier")

        group_key = _comparability_group_key(obs, resolved_quote_currency)
        group_ref = group_medians.get(group_key) if group_key is not None else None
        if (
            not obs_outlier
            and group_ref is not None
            and isinstance(obs_price, float)
            and obs_price > 0.0
            and obs_ts is not None
        ):
            peer_median_price, peer_median_ts = group_ref
            if (
                abs(obs_ts.timestamp() - peer_median_ts) <= max_comparability_skew_seconds
                and peer_median_price > 0.0
                and abs(obs_price - peer_median_price) / peer_median_price > max_price_deviation_pct
                and "price_dislocation_outlier" not in local_ex
            ):
                local_ex.append("price_dislocation_outlier")

        obs["exclusions"] = list(dict.fromkeys([*cmc_ex, *local_ex]))
        obs["local_outlier_detected"] = any(
            tag in local_ex for tag in ("price_dislocation_outlier", "index_basis_outlier")
        )
        has_zero_oi_flag = "zero_oi_with_positive_volume" in local_ex
        has_spot_flag = "non_derivative_spot_pair" in local_ex
        has_dislocation_flag = any(
            tag in local_ex for tag in ("price_dislocation_outlier", "index_basis_outlier")
        )

        if isinstance(obs_oi, float):
            raw_source_oi += obs_oi
            has_any_oi = True
            if obs_outlier:
                obs["included_in_open_interest"] = False
                cmc_outlier_excluded += 1
                cmc_outlier_oi += obs_oi
                outlier_excluded += 1
                if ex_label:
                    cmc_outlier_names.append(ex_label)
            elif has_spot_flag:
                obs["included_in_open_interest"] = False
                spot_excluded += 1
                locally_excluded_count += 1
                locally_excluded_oi += obs_oi
            elif has_zero_oi_flag:
                obs["included_in_open_interest"] = False
                zero_oi_active_count += 1
                locally_excluded_count += 1
            elif has_dislocation_flag:
                obs["included_in_open_interest"] = False
                local_dislocation_excluded += 1
                outlier_excluded += 1
                locally_excluded_count += 1
                locally_excluded_oi += obs_oi
                if ex_label:
                    local_outlier_names.append(ex_label)
            else:
                obs["included_in_open_interest"] = True
                oi_sum += obs_oi
                oi_included += 1
                if cmc_ex:
                    cmc_excluded_oi += obs_oi
                    cmc_excluded_pair_count += 1
                else:
                    clean_oi += obs_oi
                    clean_pair_count += 1
                if obs_oi > max_oi:
                    max_oi = obs_oi
                    max_oi_exchange = ex_label or None

    total_pairs = (
        len(observations)
        if quote_attributed_excluded > 0
        else (reported_total if reported_total is not None else len(observations))
    )
    cmc_excluded_share_pct = (
        round((100.0 * cmc_excluded_oi / oi_sum), 4)
        if oi_included > 0 and oi_sum > 0.0
        else None
    )
    notes: list[str] = []
    warnings: list[str] = []
    if quote_attributed_excluded > 0:
        target_label = norm_symbol or "the requested asset"
        notes.append(
            f"Excluded {quote_attributed_excluded} quote-attributed pair(s) where "
            f"{target_label} was the quote currency rather than the base asset."
        )
    if not observations:
        notes.append(
            "CoinMarketCap v5 derivatives response returned zero matching base-asset pairs."
        )
    else:
        if converted_from_usd and usd_per_quote is not None:
            notes.append(
                "CoinMarketCap v5 derivatives market pairs returned USD quotes; monetary "
                f"fields (open interest, volume, price) were converted to "
                f"{resolved_quote_currency} using 1 {resolved_quote_currency} = "
                f"${usd_per_quote:,.4f} USD."
            )
        elif left_in_usd and not converted_from_usd:
            notes.append(
                "CoinMarketCap v5 derivatives market pairs returned USD quotes only and no "
                f"USD/{target_currency} conversion rate was available; "
                "monetary metrics remain in USD."
            )
        if (
            reported_total is not None
            and quote_attributed_excluded == 0
            and len(observations) < reported_total
        ):
            notes.append(
                f"Sampled {len(observations)} of {reported_total} reported derivative market "
                f"pairs (top volume-ranked sample); summed open_interest reflects this sampled "
                f"subset ({oi_included} non-outlier {resolved_quote_currency} pairs), "
                "not market-wide open interest."
            )
        elif oi_included > 0:
            notes.append(
                f"open_interest sums {oi_included} deduplicated non-outlier "
                f"{resolved_quote_currency} pairs out of {len(observations)} parsed pairs."
            )
        if cmc_excluded_pair_count > 0 and oi_included > 0 and cmc_excluded_share_pct is not None:
            notes.append(
                f"CMC source exclusions decomposition: {clean_pair_count} pair(s) without CMC "
                f"exclusions contribute {_format_quote_amount(clean_oi, resolved_quote_currency)}; "
                f"{cmc_excluded_pair_count} pair(s) carrying CMC source exclusions (e.g. "
                "price/volume metadata flags, which do not prove manipulation or invalidate OI) "
                f"contribute {_format_quote_amount(cmc_excluded_oi, resolved_quote_currency)} "
                f"({cmc_excluded_share_pct:.2f}% of sampled open_interest)."
            )
            if cmc_excluded_share_pct >= 25.0:
                warnings.append(
                    f"HIGH_CMC_EXCLUSION_OI_SHARE: {cmc_excluded_share_pct:.1f}% of sampled "
                    "open_interest comes from pairs marked with CoinMarketCap source exclusions; "
                    "inspect clean_open_interest vs cmc_excluded_venue_open_interest."
                )
        if oi_sum > 0.0 and oi_included >= 2 and (max_oi / oi_sum) >= 0.5 and max_oi_exchange:
            notes.append(
                f"High single-venue OI concentration: {max_oi_exchange} accounts for "
                f"{100.0 * max_oi / oi_sum:.1f}% of sampled open_interest."
            )
        if zero_oi_active_count > 0:
            notes.append(
                f"{zero_oi_active_count} sampled pair(s) reported positive 24h volume with "
                "zero open_interest and were excluded locally from OI aggregation."
            )
        if cmc_outlier_excluded > 0:
            label = f" ({', '.join(cmc_outlier_names[:5])})" if cmc_outlier_names else ""
            notes.append(
                f"Excluded {cmc_outlier_excluded} CMC-flagged outlier pair(s){label} from "
                "summed open_interest while preserving them in market_pairs."
            )
        if local_dislocation_excluded > 0:
            label = f" ({', '.join(local_outlier_names[:5])})" if local_outlier_names else ""
            oi_label = _format_quote_amount(locally_excluded_oi, resolved_quote_currency)
            notes.append(
                f"Excluded {local_dislocation_excluded} CoinTrac price/index-dislocation "
                f"outlier pair(s){label} ({oi_label} OI; thresholds: "
                f">{max_price_deviation_pct * 100:.1f}% vs comparable peer median within "
                f"{int(max_comparability_skew_seconds)}s or >{max_index_basis_abs * 100:.1f}% "
                "perpetual index basis)."
            )
            warnings.append(
                f"LOCAL_DERIVATIVE_DISLOCATION_EXCLUDED: {', '.join(local_outlier_names[:5])}"
            )
        if funding_pair_count == 0:
            notes.append("No funding_rate values were present in the sampled derivative pairs.")
        notes.append(
            "Asset-level liquidations_24h is unavailable: CoinMarketCap v5 liquidations only "
            "exposes market-wide USD totals, not per-asset attribution."
        )

    valid_pair_dts: list[datetime] = []
    invalid_ts_count = 0
    for obs in observations:
        raw_ts = obs.get("last_updated")
        parsed_dt = _parse_time(raw_ts)
        if parsed_dt is not None:
            norm_dt = (
                parsed_dt.astimezone(UTC)
                if parsed_dt.tzinfo is not None
                else parsed_dt.replace(tzinfo=UTC)
            )
            valid_pair_dts.append(norm_dt)
        elif raw_ts is not None:
            invalid_ts_count += 1

    earliest_pair_iso: str | None = None
    latest_pair_iso: str | None = None
    pair_spread_sec: float | None = None
    if valid_pair_dts:
        min_dt = min(valid_pair_dts)
        max_dt = max(valid_pair_dts)
        earliest_pair_iso = min_dt.isoformat()
        latest_pair_iso = max_dt.isoformat()
        pair_spread_sec = round(max(0.0, (max_dt - min_dt).total_seconds()), 2)
        if pair_spread_sec > max_timestamp_skew_minutes * 60.0:
            spread_min = round(pair_spread_sec / 60.0, 2)
            msg = (
                f"DERIVATIVES_PAIR_TIMESTAMP_SPREAD: Pair timestamps span {spread_min:.2f}m "
                f"(spread={pair_spread_sec:.0f}s > {max_timestamp_skew_minutes:.0f}m threshold)."
            )
            warnings.append(msg)
            notes.append(
                f"Sampled derivative pair timestamps span {spread_min:.2f} minutes "
                f"({earliest_pair_iso} to {latest_pair_iso})."
            )
    if invalid_ts_count > 0:
        notes.append(
            f"{invalid_ts_count} derivative pair(s) had missing or malformed last_updated "
            "timestamps and were excluded from timestamp spread calculation."
        )

    for obs in observations:
        obs.pop("_settlement_currency", None)
        obs.pop("_contract_multiplier", None)

    if duplicate_pairs_skipped > 0:
        notes.append(
            f"Skipped {duplicate_pairs_skipped} duplicate exchange/contract pair listing(s) "
            "to prevent OI double-counting."
        )
    if spot_excluded > 0:
        notes.append(
            f"Excluded {spot_excluded} spot-category listing(s) from derivatives OI aggregation."
        )

    venue_oi_totals: dict[str, float] = {}
    if oi_sum > 0.0:
        for pair_idx, obs in enumerate(observations):
            if obs.get("included_in_open_interest") is not True:
                continue
            pair_oi = obs.get("open_interest")
            if not isinstance(pair_oi, float) or pair_oi <= 0.0:
                continue
            ex_id = obs.get("exchange_id")
            ex_name_val = obs.get("exchange_name") or obs.get("exchange_slug")
            v_key = (
                f"id:{ex_id}"
                if isinstance(ex_id, int)
                else (
                    f"name:{str(ex_name_val).strip().lower()}"
                    if isinstance(ex_name_val, str) and ex_name_val.strip()
                    else f"pair:{pair_idx}"
                )
            )
            venue_oi_totals[v_key] = venue_oi_totals.get(v_key, 0.0) + pair_oi

    venue_shares = sorted(
        (val / oi_sum for val in venue_oi_totals.values() if oi_sum > 0.0 and val > 0.0),
        reverse=True,
    )
    venue_count = len(venue_shares) if venue_shares else (0 if observations else None)
    top1_share_pct = round(100.0 * venue_shares[0], 2) if venue_shares else None
    top3_share_pct = round(100.0 * sum(venue_shares[:3]), 2) if venue_shares else None
    venue_hhi = (
        round(sum((share * 100.0) ** 2 for share in venue_shares), 1)
        if venue_shares
        else None
    )
    funding_obs_count = funding_pair_count
    funding_miss_count = max(0, len(observations) - funding_pair_count)
    weighted_funding = 0.0
    funding_weight = 0.0
    unweighted_funding = 0.0
    unweighted_count = 0
    for obs in observations:
        reported_funding = obs.get("funding_rate")
        if not isinstance(reported_funding, float):
            continue
        if obs.get("included_in_open_interest") is not True:
            continue
        pair_oi = obs.get("open_interest")
        if isinstance(pair_oi, float) and pair_oi > 0.0:
            weighted_funding += reported_funding * pair_oi
            funding_weight += pair_oi
        else:
            unweighted_funding += reported_funding
            unweighted_count += 1
    aggregate_funding: float | None
    if funding_weight > 0.0:
        aggregate_funding = weighted_funding / funding_weight
    elif unweighted_count > 0:
        aggregate_funding = unweighted_funding / unweighted_count
    else:
        aggregate_funding = None
    if aggregate_funding is not None:
        notes.append(
            "funding_rate is the open-interest-weighted mean of exchange-reported "
            "funding rates on pairs included in open interest. Intervals are not "
            "normalized to 8h, so this is not a single-convention funding rate."
        )
    elif funding_obs_count > 0:
        notes.append(
            "funding_rate is null because no included open-interest pair carried a "
            "numeric funding rate. Per-pair funding_rate values remain on market_pairs."
        )

    return ParsedDerivatives(
        funding_rate=aggregate_funding,
        open_interest=oi_sum if oi_included > 0 else None,
        liquidations_24h=None,
        market_pair_count=total_pairs,
        sampled_pair_count=len(observations),
        open_interest_pairs_included=oi_included,
        outlier_pairs_excluded=outlier_excluded,
        market_pairs=observations,
        is_v5_nested=True,
        limitations=notes,
        clean_open_interest=clean_oi if oi_included > 0 else None,
        clean_oi_pair_count=clean_pair_count,
        cmc_excluded_venue_open_interest=cmc_excluded_oi if oi_included > 0 else None,
        cmc_excluded_venue_pair_count=cmc_excluded_pair_count,
        cmc_excluded_venue_oi_share_pct=cmc_excluded_share_pct,
        locally_excluded_open_interest=(
            locally_excluded_oi if locally_excluded_count > 0 else (0.0 if observations else None)
        ),
        locally_excluded_pair_count=locally_excluded_count,
        cmc_outlier_excluded_open_interest=(
            cmc_outlier_oi if cmc_outlier_excluded > 0 else (0.0 if observations else None)
        ),
        cmc_outlier_excluded_pair_count=cmc_outlier_excluded,
        raw_source_open_interest=raw_source_oi if has_any_oi else None,
        earliest_pair_timestamp=earliest_pair_iso,
        latest_pair_timestamp=latest_pair_iso,
        pair_timestamp_spread_seconds=pair_spread_sec,
        venue_count=venue_count,
        top1_venue_oi_share_pct=top1_share_pct,
        top3_venue_oi_share_pct=top3_share_pct,
        venue_hhi=venue_hhi,
        funding_observations_count=funding_obs_count,
        funding_missing_count=funding_miss_count,
        warnings=warnings,
        quote_currency=resolved_quote_currency,
    )


def _matching_v5_quote(raw_quotes: object, target_currency: str) -> Mapping[str, object]:
    if not isinstance(raw_quotes, list):
        return {}
    target = target_currency.strip().upper()
    for entry in raw_quotes:
        if not isinstance(entry, dict):
            continue
        sym = entry.get("convert_symbol") or entry.get("symbol")
        if isinstance(sym, str) and sym.strip().upper() == target:
            return entry
    return {}


def _non_negative_float(value: object) -> float | None:
    parsed = as_float(value)
    if parsed is None or parsed < 0:
        return None
    return parsed


def _extract_metric(
    quote: Mapping[str, object],
    entry: Mapping[str, object],
    keys: tuple[str, ...],
) -> float | None:
    for source in (quote, entry):
        for k in keys:
            if k in source and source[k] is not None:
                val = _non_negative_float(source[k])
                if val is not None:
                    return val
    return None


def _extract_signed_metric(
    quote: Mapping[str, object],
    entry: Mapping[str, object],
    keys: tuple[str, ...],
) -> float | None:
    for source in (quote, entry):
        for k in keys:
            if k in source and source[k] is not None:
                val = as_float(source[k])
                if val is not None:
                    return val
    return None


def _valid_int(value: object, *, min_value: int = 0) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < min_value:
        return None
    return value


@dataclass(frozen=True)
class ParsedMarketLiquidations:
    quote_currency: str
    total_24h: float | None
    long_24h: float | None
    short_24h: float | None
    total_1h: float | None
    total_4h: float | None
    last_updated: str | None
    has_data: bool
    limitations: list[str]


def parse_market_wide_liquidations(
    payload: Mapping[str, object],
    currency: str = "USD",
    *,
    usd_per_quote: float | None = None,
) -> ParsedMarketLiquidations:
    """Parse CMC v5 market-wide liquidation quotes without attributing them to a single asset."""
    target_currency = currency.strip().upper() or "USD"
    data = payload.get("data")
    if not isinstance(data, (dict, list)) or not data:
        return ParsedMarketLiquidations(
            quote_currency=target_currency,
            total_24h=None,
            long_24h=None,
            short_24h=None,
            total_1h=None,
            total_4h=None,
            last_updated=None,
            has_data=False,
            limitations=["Market-wide liquidations payload was empty or malformed."],
        )

    total_24h: float | None = None
    long_24h: float | None = None
    short_24h: float | None = None
    total_1h: float | None = None
    total_4h: float | None = None
    last_updated: str | None = None
    extracted_from_usd = False

    def _extract_block(block: Mapping[str, object], *, force_usd: bool = False) -> None:
        nonlocal total_24h, long_24h, short_24h, total_1h, total_4h
        nonlocal last_updated, extracted_from_usd
        if last_updated is None:
            raw_ts = block.get("last_updated") or block.get("timestamp")
            if isinstance(raw_ts, str) and raw_ts.strip():
                last_updated = raw_ts.strip()

        nested_quote = quote_of(block, target_currency)
        sources: list[tuple[Mapping[str, object], bool]] = []
        if nested_quote:
            sources.append((nested_quote, force_usd))
        elif target_currency not in {"USD", "USDT", "USDC"}:
            usd_nested = quote_of(block, "USD")
            if usd_nested:
                sources.append((usd_nested, True))
            sources.append((block, True))
        else:
            sources.append((block, force_usd))

        for src, src_is_usd in sources:
            if total_24h is None:
                for key in (
                    "total_24h",
                    "liquidations_24h",
                    "total_liquidations_24h",
                    "total_liquidations_usd",
                    "total_liquidations",
                    "total",
                    "volume_24h",
                ):
                    val = _non_negative_float(src.get(key))
                    if val is not None:
                        total_24h = val
                        if src_is_usd or key.endswith("_usd"):
                            extracted_from_usd = True
                        break
            if long_24h is None:
                for key in (
                    "long_24h",
                    "long_liquidations_24h",
                    "long_liquidations_usd",
                    "long_liquidations",
                    "long",
                ):
                    val = _non_negative_float(src.get(key))
                    if val is not None:
                        long_24h = val
                        if src_is_usd or key.endswith("_usd"):
                            extracted_from_usd = True
                        break
            if short_24h is None:
                for key in (
                    "short_24h",
                    "short_liquidations_24h",
                    "short_liquidations_usd",
                    "short_liquidations",
                    "short",
                ):
                    val = _non_negative_float(src.get(key))
                    if val is not None:
                        short_24h = val
                        if src_is_usd or key.endswith("_usd"):
                            extracted_from_usd = True
                        break
            if total_1h is None:
                for key in ("total_1h", "liquidations_1h", "total_liquidations_1h"):
                    val = _non_negative_float(src.get(key))
                    if val is not None:
                        total_1h = val
                        if src_is_usd:
                            extracted_from_usd = True
                        break
            if total_4h is None:
                for key in ("total_4h", "liquidations_4h", "total_liquidations_4h"):
                    val = _non_negative_float(src.get(key))
                    if val is not None:
                        total_4h = val
                        if src_is_usd:
                            extracted_from_usd = True
                        break

    raw_quotes: object = data.get("quotes") if isinstance(data, dict) else data
    if isinstance(raw_quotes, list) and raw_quotes:
        matched_entries: list[Mapping[str, object]] = []
        used_usd_list_fallback = False
        for entry in raw_quotes:
            if not isinstance(entry, dict):
                continue
            sym = entry.get("convert_symbol") or entry.get("quote_currency")
            if isinstance(sym, str) and sym.strip():
                if sym.strip().upper() == target_currency:
                    matched_entries.append(entry)
            else:
                matched_entries.append(entry)
        if not matched_entries and target_currency not in {"USD", "USDT", "USDC"}:
            for entry in raw_quotes:
                if not isinstance(entry, dict):
                    continue
                sym = entry.get("convert_symbol") or entry.get("quote_currency")
                if isinstance(sym, str) and sym.strip().upper() == "USD":
                    matched_entries.append(entry)
                    used_usd_list_fallback = True

        # Prefer explicit interval entries if present (e.g. 1h, 4h, 24h)
        interval_handled = False
        for entry in matched_entries:
            interval = entry.get("interval") or entry.get("period") or entry.get("time_period")
            if isinstance(interval, str):
                norm_iv = interval.strip().lower()
                inner = quote_of(entry, target_currency)
                inner_is_usd = used_usd_list_fallback
                if not inner and target_currency not in {"USD", "USDT", "USDC"}:
                    usd_inner = quote_of(entry, "USD")
                    if usd_inner:
                        inner = usd_inner
                        inner_is_usd = True
                if not inner:
                    inner = entry
                if norm_iv in {"24h", "1d", "daily"}:
                    interval_handled = True
                    _extract_block(inner, force_usd=inner_is_usd)
                    if last_updated is None and isinstance(entry.get("timestamp"), str):
                        last_updated = str(entry["timestamp"]).strip()
                elif norm_iv == "1h" and total_1h is None:
                    interval_handled = True
                    total_1h = _non_negative_float(
                        inner.get("total")
                        or inner.get("total_1h")
                        or inner.get("total_liquidations_usd")
                    )
                    if total_1h is not None and (
                        inner_is_usd or inner.get("total_liquidations_usd") is not None
                    ):
                        extracted_from_usd = True
                elif norm_iv == "4h" and total_4h is None:
                    interval_handled = True
                    total_4h = _non_negative_float(
                        inner.get("total")
                        or inner.get("total_4h")
                        or inner.get("total_liquidations_usd")
                    )
                    if total_4h is not None and (
                        inner_is_usd or inner.get("total_liquidations_usd") is not None
                    ):
                        extracted_from_usd = True

        if not interval_handled and matched_entries:
            # Take latest entry by timestamp if multiple chronological snapshots exist
            ordered = sorted(
                matched_entries,
                key=lambda item: (
                    _parse_time(item.get("last_updated") or item.get("timestamp"))
                    or datetime.min.replace(tzinfo=UTC)
                ),
            )
            _extract_block(ordered[-1], force_usd=used_usd_list_fallback)
    elif isinstance(raw_quotes, dict) and raw_quotes:
        if target_currency in raw_quotes and isinstance(raw_quotes[target_currency], dict):
            _extract_block(raw_quotes[target_currency])
        elif (
            target_currency not in {"USD", "USDT", "USDC"}
            and "USD" in raw_quotes
            and isinstance(raw_quotes["USD"], dict)
        ):
            _extract_block(raw_quotes["USD"], force_usd=True)
        if isinstance(raw_quotes.get("24h"), dict):
            _extract_block(
                raw_quotes["24h"],
                force_usd=target_currency not in {"USD", "USDT", "USDC"},
            )
        if isinstance(raw_quotes.get("1h"), dict) and total_1h is None:
            total_1h = _non_negative_float(
                raw_quotes["1h"].get("total") or raw_quotes["1h"].get("total_1h")
            )
            if total_1h is not None and target_currency not in {"USD", "USDT", "USDC"}:
                extracted_from_usd = True
        if isinstance(raw_quotes.get("4h"), dict) and total_4h is None:
            total_4h = _non_negative_float(
                raw_quotes["4h"].get("total") or raw_quotes["4h"].get("total_4h")
            )
            if total_4h is not None and target_currency not in {"USD", "USDT", "USDC"}:
                extracted_from_usd = True
        if total_24h is None and long_24h is None and short_24h is None:
            _extract_block(raw_quotes, force_usd=target_currency not in {"USD", "USDT", "USDC"})
    elif isinstance(data, dict):
        _extract_block(data)

    if last_updated is None and isinstance(data, dict):
        raw_ts = data.get("last_updated") or data.get("timestamp")
        if isinstance(raw_ts, str) and raw_ts.strip():
            last_updated = raw_ts.strip()

    notes: list[str] = []
    if total_24h is None and long_24h is not None and short_24h is not None:
        total_24h = long_24h + short_24h
        notes.append(
            "Market-wide total_24h liquidations was derived by summing observed "
            "long_24h + short_24h liquidation totals."
        )

    has_data = any(
        value is not None for value in (total_24h, long_24h, short_24h, total_1h, total_4h)
    )
    resolved_quote_currency = target_currency
    if has_data and extracted_from_usd and target_currency not in {"USD", "USDT", "USDC"}:
        if usd_per_quote is not None and usd_per_quote > 0.0:
            conv = 1.0 / usd_per_quote
            if total_24h is not None:
                total_24h *= conv
            if long_24h is not None:
                long_24h *= conv
            if short_24h is not None:
                short_24h *= conv
            if total_1h is not None:
                total_1h *= conv
            if total_4h is not None:
                total_4h *= conv
            resolved_quote_currency = target_currency
            notes.append(
                f"CMC v5 market-wide liquidations returned USD totals; converted to "
                f"{target_currency} using 1 {target_currency} = ${usd_per_quote:,.4f} USD."
            )
        else:
            resolved_quote_currency = "USD"
            notes.append(
                f"CMC v5 market-wide liquidations returned USD totals only and no "
                f"USD/{target_currency} conversion rate was available; values remain in USD."
            )

    if not has_data:
        notes.append(
            "Market-wide liquidations response contained no extractable finite liquidation metrics."
        )
    else:
        notes.append(
            "market_wide_liquidations reflects observed cross-exchange aggregate liquidations "
            "from /v5/derivatives/liquidations/quotes/latest and is NOT attributable to an "
            "individual asset (asset-level liquidations_24h remains null)."
        )
        if long_24h is None or short_24h is None:
            notes.append(
                "Market-wide long/short 24h liquidation breakdown was incomplete; "
                "missing side(s) left null."
            )

    return ParsedMarketLiquidations(
        quote_currency=resolved_quote_currency,
        total_24h=total_24h,
        long_24h=long_24h,
        short_24h=short_24h,
        total_1h=total_1h,
        total_4h=total_4h,
        last_updated=last_updated,
        has_data=has_data,
        limitations=notes,
    )


@dataclass(frozen=True)
class ParsedDerivativesVenues:
    quote_currency: str
    total_exchanges: int | None
    sampled_exchanges: int
    total_open_interest: float | None
    total_volume_24h: float | None
    venues: list[dict[str, object]]
    limitations: list[str]


def parse_derivatives_exchanges(
    payload: Mapping[str, object],
    currency: str = "USD",
    *,
    usd_per_quote: float | None = None,
) -> ParsedDerivativesVenues:
    """Parse CMC v5 /v5/exchange/derivatives/list safely with deduplication by exchange ID."""
    target_currency = currency.strip().upper() or "USD"
    usd_scale = (
        1.0 / usd_per_quote
        if target_currency not in {"USD", "USDT", "USDC"}
        and usd_per_quote is not None
        and usd_per_quote > 0.0
        else None
    )
    converted_from_usd = False
    left_in_usd = False
    data = payload.get("data")
    raw_exchanges: object = None
    total_reported: int | None = None
    if isinstance(data, dict):
        raw_exchanges = data.get("exchanges")
        total_reported = _valid_int(data.get("total_count"))
        if total_reported is None:
            total_reported = _valid_int(data.get("total_size"))
    elif isinstance(data, list):
        raw_exchanges = data

    if not isinstance(raw_exchanges, list) or not raw_exchanges:
        return ParsedDerivativesVenues(
            quote_currency=target_currency,
            total_exchanges=total_reported,
            sampled_exchanges=0,
            total_open_interest=None,
            total_volume_24h=None,
            venues=[],
            limitations=["Derivatives exchanges payload was empty or malformed."],
        )

    seen_keys: set[object] = set()
    venues: list[dict[str, object]] = []

    for idx, entry in enumerate(raw_exchanges):
        if not isinstance(entry, dict):
            continue
        ex_id = _valid_int(
            entry.get("id") if "id" in entry else entry.get("exchange_id"), min_value=1
        )
        name_raw = entry.get("exchange_name") or entry.get("name")
        name = name_raw.strip() if isinstance(name_raw, str) and name_raw.strip() else None
        slug_raw = entry.get("exchange_slug") or entry.get("slug")
        slug = slug_raw.strip() if isinstance(slug_raw, str) and slug_raw.strip() else None
        dedup_key: object = ("id", ex_id) if ex_id is not None else ("name", name, slug, idx)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        quote_entry: Mapping[str, object] = quote_of(entry, target_currency)
        if not quote_entry:
            quote_entry = _matching_v5_quote(entry.get("quotes"), target_currency)
        used_usd_fallback = False
        if not quote_entry and target_currency not in {"USD", "USDT", "USDC"}:
            quote_entry = quote_of(entry, "USD") or _matching_v5_quote(entry.get("quotes"), "USD")
            if quote_entry:
                used_usd_fallback = True
            elif any(
                entry.get(key) is not None
                for key in ("derivative_volume_usd", "open_interest_usd")
            ):
                used_usd_fallback = True

        vol_24h = _extract_metric(quote_entry, entry, ("derivative_volume_usd", "volume_24h"))
        vol_adj = _extract_metric(quote_entry, entry, ("volume_24h_adjusted",))
        oi = _extract_metric(quote_entry, entry, ("open_interest_usd", "open_interest"))
        if used_usd_fallback and any(v is not None for v in (vol_24h, vol_adj, oi)):
            if usd_scale is not None:
                converted_from_usd = True
                if vol_24h is not None:
                    vol_24h *= usd_scale
                if vol_adj is not None:
                    vol_adj *= usd_scale
                if oi is not None:
                    oi *= usd_scale
            else:
                left_in_usd = True
        last_updated = quote_entry.get("last_updated") or entry.get("last_updated")

        venues.append(
            {
                "exchange_id": ex_id,
                "name": name,
                "slug": slug,
                "rank": _valid_int(entry.get("rank"), min_value=1),
                "num_market_pairs": _valid_int(entry.get("num_market_pairs")),
                "exchange_score": as_float(entry.get("exchange_score")),
                "liquidity_score": as_float(entry.get("liquidity_score")),
                "volume_24h": vol_24h,
                "volume_24h_adjusted": vol_adj,
                "open_interest": oi,
                "last_updated": last_updated if isinstance(last_updated, str) else None,
            }
        )

    if not venues:
        return ParsedDerivativesVenues(
            quote_currency=target_currency,
            total_exchanges=total_reported,
            sampled_exchanges=0,
            total_open_interest=None,
            total_volume_24h=None,
            venues=[],
            limitations=["Derivatives exchanges payload contained zero valid exchange objects."],
        )

    venues.sort(
        key=lambda row: (
            0 if isinstance(row["rank"], int) else 1,
            row["rank"] if isinstance(row["rank"], int) else 10**9,
            -(row["exchange_score"] if isinstance(row["exchange_score"], float) else -1.0),
            -(row["volume_24h"] if isinstance(row["volume_24h"], float) else -1.0),
        )
    )
    selected = venues[:10]
    sample_oi = [
        row["open_interest"] for row in selected if isinstance(row["open_interest"], float)
    ]
    sample_vol = [
        row["volume_24h"] for row in selected if isinstance(row["volume_24h"], float)
    ]
    total_exchanges = total_reported
    notes: list[str] = [
        "derivatives_venues summarizes market-wide derivatives exchanges from "
        "/v5/exchange/derivatives/list and is not asset-specific.",
        "The returned venues are the top 10 exchanges ordered by CoinMarketCap exchange "
        "rank (breaking ties by exchange score and reported 24h volume). "
        "total_open_interest and total_volume_24h sum only that sample and can disagree "
        "with one asset's market-pair open interest.",
    ]
    if len(venues) > len(selected):
        notes.append(
            f"Showing {len(selected)} of {len(venues)} parsed derivatives exchanges, "
            "chosen by CMC exchange rank."
        )
    if total_reported is not None and len(selected) < total_reported:
        notes.append(
            f"Sampled {len(selected)} of {total_reported} derivatives exchanges; venue open "
            "interest and volume sums reflect this sampled subset only."
        )
    resolved_quote_currency = (
        "USD" if (left_in_usd and not converted_from_usd) else target_currency
    )
    if converted_from_usd and usd_per_quote is not None:
        notes.append(
            f"CMC v5 derivatives exchanges returned USD quotes; venue OI and volume were "
            f"converted to {resolved_quote_currency} using 1 {resolved_quote_currency} = "
            f"${usd_per_quote:,.4f} USD."
        )
    elif left_in_usd and not converted_from_usd:
        notes.append(
            f"CMC v5 derivatives exchanges returned USD quotes only and no "
            f"USD/{target_currency} conversion rate was available; venue figures remain in USD."
        )

    return ParsedDerivativesVenues(
        quote_currency=resolved_quote_currency,
        total_exchanges=total_exchanges,
        sampled_exchanges=len(selected),
        total_open_interest=sum(sample_oi) if sample_oi else None,
        total_volume_24h=sum(sample_vol) if sample_vol else None,
        venues=selected,
        limitations=notes,
    )


@dataclass(frozen=True)
class ParsedRwaUniverse:
    total_rwa_assets: int | None
    sampled_rwa_assets: int
    asset_type_counts: dict[str, int]
    total_tokenized_market_cap: float | None
    total_tokenized_volume_24h: float | None
    top_rwa_assets: list[dict[str, object]]
    limitations: list[str]


def parse_rwa_universe(
    list_payload: Mapping[str, object] | None,
    map_payload: Mapping[str, object] | None = None,
    currency: str = "USD",
) -> ParsedRwaUniverse:
    """Parse CMC v5 RWA endpoints by rwa_id, kept separate from crypto sector cmc_id metrics."""
    target_currency = currency.strip().upper() or "USD"
    map_by_id: dict[int, Mapping[str, object]] = {}
    map_total: int | None = None
    if isinstance(map_payload, Mapping):
        mdata = map_payload.get("data")
        if isinstance(mdata, Mapping):
            map_total = _valid_int(mdata.get("total_size"))
            if map_total is None:
                map_total = _valid_int(mdata.get("total_count"))
            raw_map = mdata.get("rwa_assets")
        else:
            raw_map = mdata
        if isinstance(raw_map, list):
            for item in raw_map:
                if not isinstance(item, dict):
                    continue
                rid = _valid_int(item.get("rwa_id") or item.get("id"), min_value=1)
                if rid is not None:
                    map_by_id[rid] = item

    list_rows: list[dict[str, object]] = []
    list_total: int | None = None
    if isinstance(list_payload, Mapping):
        ldata = list_payload.get("data")
        if isinstance(ldata, Mapping):
            list_total = _valid_int(ldata.get("total_size"))
            if list_total is None:
                list_total = _valid_int(ldata.get("total_count"))
            raw_list = ldata.get("rwa_assets")
        else:
            raw_list = ldata
        if isinstance(raw_list, list):
            list_rows = [item for item in raw_list if isinstance(item, dict)]

    # Fall back to map entries if asset list was empty/unavailable while map succeeded
    source_rows: list[Mapping[str, object]] = list_rows if list_rows else list(map_by_id.values())
    total_reported = list_total if list_total is not None else map_total

    if not source_rows:
        return ParsedRwaUniverse(
            total_rwa_assets=total_reported,
            sampled_rwa_assets=0,
            asset_type_counts={},
            total_tokenized_market_cap=None,
            total_tokenized_volume_24h=None,
            top_rwa_assets=[],
            limitations=["CMC v5 RWA payload was empty or malformed."],
        )

    seen_keys: set[object] = set()
    parsed_assets: list[dict[str, object]] = []
    type_counts: dict[str, int] = {}
    mcap_sum = 0.0
    mcap_count = 0
    vol_sum = 0.0
    vol_count = 0

    for idx, entry in enumerate(source_rows):
        rid = _valid_int(entry.get("rwa_id") or entry.get("id"), min_value=1)
        meta = map_by_id.get(rid, {}) if rid is not None else {}

        symbol_raw = entry.get("symbol") or meta.get("symbol")
        name_raw = entry.get("name") or meta.get("name")
        symbol = (
            symbol_raw.strip().upper()
            if isinstance(symbol_raw, str) and symbol_raw.strip()
            else None
        )
        name = name_raw.strip() if isinstance(name_raw, str) and name_raw.strip() else None
        dedup_key: object = ("rwa_id", rid) if rid is not None else ("sym_name", symbol, name, idx)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        asset_type_raw = entry.get("asset_type") or meta.get("asset_type")
        asset_type = (
            asset_type_raw.strip().lower()
            if isinstance(asset_type_raw, str) and asset_type_raw.strip()
            else None
        )
        if asset_type:
            type_counts[asset_type] = type_counts.get(asset_type, 0) + 1

        rank = _valid_int(entry.get("rwa_rank") or meta.get("rwa_rank"), min_value=1)
        has_tokens_raw = (
            entry.get("has_tokens") if "has_tokens" in entry else meta.get("has_tokens")
        )
        has_tokens = has_tokens_raw if isinstance(has_tokens_raw, bool) else None

        quote_entry: Mapping[str, object] = quote_of(entry, target_currency)
        if not quote_entry:
            quote_entry = _matching_v5_quote(entry.get("quotes"), target_currency)

        price = _extract_metric(quote_entry, entry, ("average_tokenized_price", "price"))
        mcap = _extract_metric(quote_entry, entry, ("tokenized_market_cap", "market_cap"))
        vol = _extract_metric(quote_entry, entry, ("tokenized_volume_24h", "volume_24h"))
        c24 = _extract_signed_metric(quote_entry, entry, ("percent_change_24h",))
        c7 = _extract_signed_metric(quote_entry, entry, ("percent_change_7d",))
        last_updated = quote_entry.get("last_updated") or entry.get("last_updated")

        if mcap is not None:
            mcap_sum += mcap
            mcap_count += 1
        if vol is not None:
            vol_sum += vol
            vol_count += 1

        parsed_assets.append(
            {
                "rwa_id": rid,
                "symbol": symbol,
                "name": name,
                "asset_type": asset_type,
                "rwa_rank": rank,
                "has_tokens": has_tokens,
                "price": price,
                "market_cap": mcap,
                "volume_24h": vol,
                "percent_change_24h": c24,
                "percent_change_7d": c7,
                "last_updated": last_updated if isinstance(last_updated, str) else None,
            }
        )

    parsed_assets.sort(
        key=lambda row: (
            -(row["market_cap"] if isinstance(row["market_cap"], float) else -1.0),
            row["rwa_rank"] if isinstance(row["rwa_rank"], int) else 10**9,
        )
    )
    total_assets = total_reported if total_reported is not None else len(parsed_assets)
    notes: list[str] = [
        "rwa_universe reflects underlying tokenized real-world assets keyed by CMC rwa_id "
        "(/v5/real-world-assets/*) and is kept strictly separate from crypto RWA protocol "
        "sector aggregates."
    ]
    if total_reported is not None and len(parsed_assets) < total_reported:
        notes.append(
            f"Sampled {len(parsed_assets)} of {total_reported} tracked RWA assets; "
            "tokenized market cap and volume totals reflect this sampled subset only."
        )
    if not list_rows and map_by_id:
        notes.append(
            "Only /v5/real-world-assets/map metadata was available; tokenized pricing and "
            "market-cap fields remain null."
        )

    return ParsedRwaUniverse(
        total_rwa_assets=total_assets,
        sampled_rwa_assets=len(parsed_assets),
        asset_type_counts=dict(sorted(type_counts.items())),
        total_tokenized_market_cap=mcap_sum if mcap_count > 0 else None,
        total_tokenized_volume_24h=vol_sum if vol_count > 0 else None,
        top_rwa_assets=parsed_assets[:10],
        limitations=notes,
    )


def _v5_candle_rows(payload: Mapping[str, object]) -> list[list[object]] | None:
    """v5 OHLCV `data` is a list of 10-value candles, not keyed quote objects."""
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    if data and not all(isinstance(row, list) for row in data):
        return None
    return [row for row in data if isinstance(row, list)]


def _v5_stamp(value: object) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 10_000_000_000:
        value = float(value) / 1000.0
    return _parse_time(value)


def _array_ohlcv_bar(row: list[object]) -> dict[str, object] | None:
    """v5 is 10 values; k-line candles are 7; k-line points are 3."""
    if len(row) >= 10:
        close = as_float(row[3])
        stamp = _v5_stamp(row[9]) or _v5_stamp(row[6])
        open_price, high, low = as_float(row[0]), as_float(row[1]), as_float(row[2])
        volume = as_float(row[4])
    elif len(row) >= 7:
        close = as_float(row[3])
        stamp = _v5_stamp(row[5])
        open_price, high, low = as_float(row[0]), as_float(row[1]), as_float(row[2])
        volume = as_float(row[4])
    elif len(row) >= 3:
        close = as_float(row[0])
        stamp = _v5_stamp(row[2])
        open_price = high = low = close
        volume = as_float(row[1])
    else:
        return None
    if close is None or close <= 0.0 or stamp is None:
        return None
    return {
        "timestamp": stamp,
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def _v5_ohlcv_bars(payload: Mapping[str, object]) -> list[dict[str, object]] | None:
    rows = _v5_candle_rows(payload)
    if rows is None:
        return None
    bars = [bar for row in rows if (bar := _array_ohlcv_bar(row)) is not None]
    bars.sort(key=lambda bar: bar["timestamp"])  # type: ignore[arg-type,return-value]
    return bars


def ohlcv_points(payload: Mapping[str, object], currency: str) -> list[tuple[datetime, float]]:
    candles = _v5_ohlcv_bars(payload)
    if candles is not None:
        return [
            (bar["timestamp"], float(bar["close"]))
            for bar in candles
            if isinstance(bar["timestamp"], datetime) and isinstance(bar["close"], float)
        ]
    points: list[tuple[datetime, float]] = []
    for asset in keyed_assets(payload):
        quotes = asset.get("quotes")
        if not isinstance(quotes, list):
            continue
        for quote in quotes:
            if not isinstance(quote, dict):
                continue
            close = as_float(quote_of(quote, currency).get("close"))
            stamp = _parse_time(quote.get("time_close") or quote.get("timestamp"))
            if close is None or stamp is None:
                continue
            points.append((stamp, close))
    return points


def parse_v3_quotes_historical(
    payload: Mapping[str, object],
    currency: str = "USD",
) -> dict[int, list[dict[str, object]]]:
    """Parse CMC /v3/cryptocurrency/quotes/historical keyed by numeric cmc_id."""
    parsed: dict[int, list[dict[str, object]]] = {}
    target = currency.strip().upper() or "USD"
    for asset in keyed_assets(payload):
        raw_id = asset.get("id")
        if not isinstance(raw_id, int) or isinstance(raw_id, bool):
            continue
        quotes = asset.get("quotes")
        if not isinstance(quotes, list):
            continue
        bars: list[dict[str, object]] = []
        for entry in quotes:
            if not isinstance(entry, dict):
                continue
            stamp = _parse_time(entry.get("timestamp"))
            block = quote_of(entry, target)
            price = as_float(block.get("price"))
            if stamp is None or price is None or price <= 0.0:
                continue
            bars.append(
                {
                    "timestamp": stamp,
                    "close": price,
                    "volume": as_float(block.get("volume_24h")),
                    "market_cap": as_float(block.get("market_cap")),
                }
            )
        if bars:
            bars.sort(key=lambda b: b["timestamp"])  # type: ignore[arg-type,return-value]
            parsed[raw_id] = bars
    return parsed


def parse_ohlcv_bars(
    payload: Mapping[str, object],
    currency: str = "USD",
    *,
    cmc_id: int | None = None,
) -> dict[int, list[dict[str, object]]]:
    """Parse v5 candle arrays or legacy v2 quotes keyed by numeric cmc_id."""
    candles = _v5_ohlcv_bars(payload)
    if candles is not None:
        if cmc_id is None or isinstance(cmc_id, bool):
            return {}
        return {cmc_id: candles} if candles else {}
    parsed: dict[int, list[dict[str, object]]] = {}
    target = currency.strip().upper() or "USD"
    for asset in keyed_assets(payload):
        raw_id = asset.get("id")
        if not isinstance(raw_id, int) or isinstance(raw_id, bool):
            continue
        quotes = asset.get("quotes")
        if not isinstance(quotes, list):
            continue
        bars: list[dict[str, object]] = []
        for entry in quotes:
            if not isinstance(entry, dict):
                continue
            stamp = _parse_time(entry.get("time_close") or entry.get("timestamp"))
            block = quote_of(entry, target)
            close = as_float(block.get("close"))
            if stamp is None or close is None or close <= 0.0:
                continue
            bars.append(
                {
                    "timestamp": stamp,
                    "open": as_float(block.get("open")),
                    "high": as_float(block.get("high")),
                    "low": as_float(block.get("low")),
                    "close": close,
                    "volume": as_float(block.get("volume")),
                }
            )
        if bars:
            bars.sort(key=lambda b: b["timestamp"])  # type: ignore[arg-type,return-value]
            parsed[raw_id] = bars
    return parsed


def performance_rows(payload: Mapping[str, object], currency: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for asset in keyed_assets(payload):
        periods = asset.get("periods")
        if not isinstance(periods, dict):
            continue
        for name, period in periods.items():
            if not isinstance(period, dict):
                continue
            block = quote_of(period, currency)
            rows.append(
                {
                    "period": str(name),
                    "high": as_float(block.get("high")),
                    "low": as_float(block.get("low")),
                    "percent_change": as_float(block.get("percent_change")),
                }
            )
    return rows


def _parse_time(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        try:
            return datetime.fromtimestamp(float(value), tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.isdigit():
        try:
            return datetime.fromtimestamp(int(cleaned), tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None
