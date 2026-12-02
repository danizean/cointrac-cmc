"""DEX contract, security, and pool parsing shared by Basic and Startup."""

from datetime import UTC, datetime

from app.quant.dex_profile import (
    contracts_from_info,
    parse_security,
    parse_top_pool,
    platform_index,
    bind_platforms,
    security_block_reason,
)
from app.quant.hidden_gems import FilterPreset, SnapshotInput, evaluate_hard_gates


def test_info_contract_binds_to_platform_list() -> None:
    info = {
        "data": {
            "9001": {
                "id": 9001,
                "contract_address": [
                    {
                        "contract_address": "0xabc",
                        "platform": {"name": "ethereum"},
                    }
                ],
            }
        }
    }
    contracts = contracts_from_info(info, 9001)
    index = platform_index({"data": [{"id": 1, "n": "Ethereum"}]})
    bound = bind_platforms(contracts, index)
    assert bound[0].platform_name == "Ethereum"
    assert bound[0].platform_id == 1
    assert bound[0].address == "0xabc"


def test_security_blocks_honeypot_and_keeps_safe_status() -> None:
    blocked = parse_security(
        {
            "data": [
                {
                    "securityLevel": "High",
                    "extra": {"sellTax": "12%", "source": "GoPlus"},
                    "evmDisplay": {
                        "honeypotStatus": "Honeypot",
                        "rugPullStatus": "No risk",
                        "fakeTokenStatus": "Genuine",
                    },
                }
            ]
        }
    )
    assert blocked is not None
    assert blocked.sell_tax_pct == 12.0
    assert security_block_reason(blocked) == "DEX honeypot status is Honeypot."

    safe = parse_security(
        {
            "data": [
                {
                    "extra": {"sellTax": "0.05"},
                    "evmDisplay": {
                        "honeypotStatus": "Safe",
                        "rugPullStatus": "No risk",
                        "fakeTokenStatus": "Genuine",
                    },
                }
            ]
        }
    )
    assert safe is not None
    assert safe.sell_tax_pct is None
    assert security_block_reason(safe) is None


def test_top_pool_uses_largest_liquidity() -> None:
    pool = parse_top_pool(
        {
            "data": [
                {"addr": "small", "exn": "A", "liqUsd": "1000"},
                {"addr": "large", "exn": "B", "liqUsd": "250000"},
            ]
        }
    )
    assert pool is not None
    assert pool.pool_address == "large"
    assert pool.liquidity_usd == 250000.0


def test_hard_gate_rejects_dex_security_block() -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    asset = SnapshotInput(
        canonical_provider_id="1",
        symbol="GEM",
        name="Gem",
        identity_status="VERIFIED",
        tags=(),
        source_timestamp=now,
        price=1.0,
        market_cap=20_000_000.0,
        volume_24h=2_000_000.0,
        date_added=datetime(2026, 1, 1, tzinfo=UTC),
        dex_security_block="DEX honeypot status is Honeypot.",
    )
    reasons, _partial = evaluate_hard_gates(
        asset,
        now=now,
        track="CONFIRMED",
        preset=FilterPreset(),
    )
    assert any(reason.code == "DEX_SECURITY_RISK" for reason in reasons)
