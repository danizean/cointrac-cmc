import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

MIN_ANOMALY_SAMPLE = 5
ANOMALY_METHODOLOGY_VERSION = "anomaly_mad_v2"
DEFAULT_OPPOSITE_DIVERGENCE_THRESHOLD_PCT = 8.0
DEFAULT_SAME_DIRECTION_TAIL_THRESHOLD_PCT = 20.0
AnomalyDirection = Literal[
    "HIGH_VOLUME_TO_MCAP",
    "LOW_VOLUME_ILLIQUIDITY",
    "NOT_DIRECTIONAL",
    "INSUFFICIENT_DATA",
]
BtcDivergenceType = Literal[
    "OUTPERFORM_OPPOSITE",
    "UNDERPERFORM_OPPOSITE",
    "TAIL_OUTPERFORM",
    "TAIL_UNDERPERFORM",
]


@dataclass(frozen=True)
class BtcDivergenceClassification:
    divergence_pct: float
    divergence_type: BtcDivergenceType


def classify_volume_anomaly_direction(
    z_score: float | None,
    modified_z_score: float | None,
) -> AnomalyDirection:
    """Classify volume-to-mcap outlier tail without making bullish/bearish claims."""
    z_ok = _finite(z_score)
    m_ok = _finite(modified_z_score)
    if not z_ok and not m_ok:
        return "INSUFFICIENT_DATA"
    signs: set[int] = set()
    if z_ok and z_score is not None and z_score != 0:
        signs.add(1 if z_score > 0 else -1)
    if m_ok and modified_z_score is not None and modified_z_score != 0:
        signs.add(1 if modified_z_score > 0 else -1)
    if len(signs) != 1:
        return "INSUFFICIENT_DATA"
    return "HIGH_VOLUME_TO_MCAP" if 1 in signs else "LOW_VOLUME_ILLIQUIDITY"


def standard_zscores(values: Sequence[float | None]) -> list[float | None]:
    clean = [value for value in values if _finite(value)]
    if len(clean) < 2:
        return [None for _ in values]
    mean = float(np.mean(clean))
    deviation = float(np.std(clean, ddof=1))
    if deviation == 0 or not math.isfinite(deviation):
        return [None for _ in values]
    return [None if not _finite(value) else (value - mean) / deviation for value in values]


def modified_zscores(values: Sequence[float | None]) -> list[float | None]:
    clean = [value for value in values if _finite(value)]
    if not clean:
        return [None for _ in values]
    center = float(np.median(clean))
    deviation = float(np.median(np.abs(np.array(clean) - center)))
    if deviation == 0 or not math.isfinite(deviation):
        return [None for _ in values]
    scores: list[float | None] = []
    for value in values:
        if not _finite(value):
            scores.append(None)
            continue
        scores.append(0.6745 * (value - center) / deviation)
    return scores


def classify_btc_divergence(
    asset_change_24h: float | None,
    btc_change_24h: float | None,
    *,
    opposite_threshold_pct: float = DEFAULT_OPPOSITE_DIVERGENCE_THRESHOLD_PCT,
    tail_threshold_pct: float = DEFAULT_SAME_DIRECTION_TAIL_THRESHOLD_PCT,
) -> BtcDivergenceClassification | None:
    """Detect opposite-sign decoupling and extreme same-direction relative performance tails."""
    if not _finite(asset_change_24h) or not _finite(btc_change_24h):
        return None
    assert asset_change_24h is not None and btc_change_24h is not None
    diff = asset_change_24h - btc_change_24h
    abs_diff = abs(diff)
    opposite = (
        asset_change_24h != 0.0
        and btc_change_24h != 0.0
        and math.copysign(1, asset_change_24h) != math.copysign(1, btc_change_24h)
    )
    if opposite and abs_diff >= opposite_threshold_pct:
        kind: BtcDivergenceType = "OUTPERFORM_OPPOSITE" if diff > 0 else "UNDERPERFORM_OPPOSITE"
        return BtcDivergenceClassification(divergence_pct=diff, divergence_type=kind)
    if abs_diff >= tail_threshold_pct:
        kind = "TAIL_OUTPERFORM" if diff > 0 else "TAIL_UNDERPERFORM"
        return BtcDivergenceClassification(divergence_pct=diff, divergence_type=kind)
    return None


def btc_divergence(
    asset_change_24h: float | None,
    btc_change_24h: float | None,
    *,
    threshold_pct: float = DEFAULT_OPPOSITE_DIVERGENCE_THRESHOLD_PCT,
    tail_threshold_pct: float = DEFAULT_SAME_DIRECTION_TAIL_THRESHOLD_PCT,
    include_same_direction_tail: bool = False,
) -> bool:
    if include_same_direction_tail:
        return (
            classify_btc_divergence(
                asset_change_24h,
                btc_change_24h,
                opposite_threshold_pct=threshold_pct,
                tail_threshold_pct=tail_threshold_pct,
            )
            is not None
        )
    if not _finite(asset_change_24h) or not _finite(btc_change_24h):
        return False
    if asset_change_24h == 0 or btc_change_24h == 0:
        return False
    separated = abs(asset_change_24h - btc_change_24h) >= threshold_pct
    opposite = math.copysign(1, asset_change_24h) != math.copysign(1, btc_change_24h)
    return separated and opposite


def log_volume_to_mcap(ratio: float | None) -> float | None:
    if ratio is None or not math.isfinite(ratio) or ratio <= 0:
        return None
    return math.log(ratio)


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)
