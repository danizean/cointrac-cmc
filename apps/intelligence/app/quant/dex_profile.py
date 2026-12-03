"""Parse CoinMarketCap DEX platform, contract, security, and pool payloads.

Field names are the ones printed in the current platform and token docs
(`n`, `liqUsd`, `honeypotStatus`). Unrecognized labels are left unused.
"""

from __future__ import annotations

from dataclasses import dataclass


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return None
        try:
            number = float(cleaned)
        except ValueError:
            return None
        return number if abs(number) != float("inf") else None
    return None

PLATFORM_LIST = "/v1/dex/platform/list"
SECURITY = "/v1/dex/security/detail"
POOLS = "/v1/dex/token/pools"
KLINE_CANDLES = "/v1/k-line/candles"

_SAFE_HONEYPOT = frozenset({"safe", "unknown", "no", "none", "non-honeypot", "not honeypot"})
_SAFE_RUG = frozenset({"no risk", "safe", "unknown", "none", "no"})
_SAFE_FAKE = frozenset({"genuine", "unknown", "safe", "none", "no"})


@dataclass(frozen=True)
class DexContract:
    platform_name: str
    address: str
    platform_id: int | None = None


@dataclass(frozen=True)
class DexSecurity:
    security_level: str | None
    buy_tax: str | None
    sell_tax: str | None
    sell_tax_pct: float | None
    honeypot_status: str | None
    mintable_status: str | None
    freezable_status: str | None
    rug_pull_status: str | None
    fake_token_status: str | None
    source: str | None


@dataclass(frozen=True)
class DexPool:
    pool_address: str | None
    exchange_name: str | None
    liquidity_usd: float | None


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def is_native_placeholder_contract(address: str | None) -> bool:
    """Return True for native L1 sentinel addresses (0xeeee... / 0x0000...)."""
    cleaned = _text(address)
    if cleaned is None:
        return True
    lowered = cleaned.lower()
    if lowered in {"native", "eth", "btc", "sol"}:
        return True
    if lowered.startswith("0x") and len(lowered) >= 10:
        body = lowered[2:]
        if set(body) <= {"e"} or set(body) <= {"0"}:
            return True
    return False


_NATIVE_SOL_MINT = "So11111111111111111111111111111111111111111"
_WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"


def select_primary_dex_contract(
    contracts: tuple[DexContract, ...] | list[DexContract],
) -> DexContract | None:
    """Pick the first contract that is not a native L1 placeholder address."""
    for contract in contracts:
        if not is_native_placeholder_contract(contract.address):
            return contract
    return None


def canonical_dex_contract(contract: DexContract) -> DexContract:
    """Map native SOL system address to Wrapped SOL for Solana DEX pool/security APIs."""
    if contract.platform_name.strip().lower() == "solana" and contract.address == _NATIVE_SOL_MINT:
        return DexContract(
            platform_name=contract.platform_name,
            address=_WRAPPED_SOL_MINT,
            platform_id=contract.platform_id,
        )
    return contract


def _info_target(payload: dict[str, object], cmc_id: int) -> dict[str, object] | None:
    data = payload.get("data")
    if isinstance(data, dict):
        keyed = data.get(str(cmc_id))
        if isinstance(keyed, dict):
            return keyed
        if _int_id(data.get("id")) == cmc_id:
            return data
    return None


def info_native_platform_address(
    payload: dict[str, object], cmc_id: int
) -> tuple[str | None, str | None]:
    """Read `(category, platform.token_address)` from `/v2/cryptocurrency/info`."""
    target = _info_target(payload, cmc_id)
    if target is None:
        return None, None
    category = _text(target.get("category"))
    platform = target.get("platform")
    token_address = _text(platform.get("token_address")) if isinstance(platform, dict) else None
    return (category.lower() if category else None), token_address


def contracts_from_info(payload: dict[str, object], cmc_id: int) -> tuple[DexContract, ...]:
    """Read `contract_address` rows from `/v2/cryptocurrency/info` for one id."""
    target = _info_target(payload, cmc_id)
    if target is None:
        return ()
    raw = target.get("contract_address")
    if not isinstance(raw, list):
        return ()
    found: list[DexContract] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        address = _text(entry.get("contract_address"))
        platform = entry.get("platform")
        name: str | None = None
        if isinstance(platform, dict):
            name = _text(platform.get("name"))
            if name is None:
                coin = platform.get("coin")
                if isinstance(coin, dict):
                    name = _text(coin.get("slug")) or _text(coin.get("name"))
        if address is None or name is None:
            continue
        found.append(DexContract(platform_name=name, address=address))
    return tuple(found)


def contracts_from_metadata(metadata: dict[str, object]) -> tuple[DexContract, ...]:
    raw = metadata.get("contracts")
    if not isinstance(raw, list):
        return ()
    found: list[DexContract] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get("platform_name"))
        address = _text(entry.get("address"))
        if name is None or address is None:
            continue
        platform_id = entry.get("platform_id")
        found.append(
            DexContract(
                platform_name=name,
                address=address,
                platform_id=platform_id if _int_id(platform_id) is not None else None,
            )
        )
    return tuple(found)


def platform_index(payload: dict[str, object]) -> dict[str, tuple[int | None, str]]:
    """Map a lowercased platform name to `(id, canonical name)` from platform list."""
    data = payload.get("data")
    if not isinstance(data, list):
        return {}
    index: dict[str, tuple[int | None, str]] = {}
    for row in data:
        if not isinstance(row, dict):
            continue
        name = _text(row.get("n"))
        if name is None:
            continue
        index[name.lower()] = (_int_id(row.get("id")), name)
    return index


def bind_platforms(
    contracts: tuple[DexContract, ...],
    index: dict[str, tuple[int | None, str]],
) -> tuple[DexContract, ...]:
    bound: list[DexContract] = []
    for contract in contracts:
        match = index.get(contract.platform_name.lower())
        if match is None:
            bound.append(contract)
            continue
        platform_id, canonical = match
        bound.append(
            DexContract(
                platform_name=canonical,
                address=contract.address,
                platform_id=platform_id,
            )
        )
    return tuple(bound)


def parse_security(payload: dict[str, object]) -> DexSecurity | None:
    row = _first_dict(payload.get("data"))
    if row is None:
        return None
    extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
    display = row.get("evmDisplay") if isinstance(row.get("evmDisplay"), dict) else {}
    if not display and isinstance(row.get("solanaDisplay"), dict):
        display = row["solanaDisplay"]
    sell_tax = _text(extra.get("sellTax"))
    return DexSecurity(
        security_level=_text(row.get("securityLevel")),
        buy_tax=_text(extra.get("buyTax")),
        sell_tax=sell_tax,
        sell_tax_pct=_tax_pct(extra.get("sellTax")),
        honeypot_status=_text(display.get("honeypotStatus")),
        mintable_status=_text(display.get("mintableStatus")),
        freezable_status=_text(display.get("freezableStatus")),
        rug_pull_status=_text(display.get("rugPullStatus")),
        fake_token_status=_text(display.get("fakeTokenStatus")),
        source=_text(extra.get("source")),
    )


def parse_top_pool(payload: dict[str, object]) -> DexPool | None:
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    best: DexPool | None = None
    best_liquidity = -1.0
    for row in data:
        if not isinstance(row, dict):
            continue
        liquidity = _number(row.get("liqUsd"))
        if liquidity is None:
            continue
        if liquidity > best_liquidity:
            best_liquidity = liquidity
            best = DexPool(
                pool_address=_text(row.get("addr")),
                exchange_name=_text(row.get("exn")),
                liquidity_usd=liquidity,
            )
    return best


def security_block_reason(security: DexSecurity | None) -> str | None:
    """Reject only documented unsafe display statuses. Missing status stays open."""
    if security is None:
        return None
    if _unsafe(security.honeypot_status, _SAFE_HONEYPOT):
        return f"DEX honeypot status is {security.honeypot_status}."
    if _unsafe(security.rug_pull_status, _SAFE_RUG):
        return f"DEX rug-pull status is {security.rug_pull_status}."
    if _unsafe(security.fake_token_status, _SAFE_FAKE):
        return f"DEX fake-token status is {security.fake_token_status}."
    return None


def _unsafe(value: str | None, safe: frozenset[str]) -> bool:
    if value is None:
        return False
    return value.strip().lower() not in safe


def _tax_pct(value: object) -> float | None:
    """Accept `5`, `5%`, or `5.5%`. A bare fraction such as `0.05` is not a percent."""
    marked_percent = isinstance(value, str) and "%" in value
    raw = value.replace("%", "").strip() if isinstance(value, str) else value
    number = _number(raw)
    if number is None or number < 0.0 or number > 100.0:
        return None
    if not marked_percent and 0.0 < number < 1.0:
        return None
    return number


def _first_dict(value: object) -> dict[str, object] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                return item
    return None


def _int_id(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
