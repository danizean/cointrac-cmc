from dataclasses import dataclass, field

MIN_BREADTH_SAMPLE = 10
DEFAULT_MAX_HISTORICAL_SKEW_HOURS = 6.0
REGIME_RULES_VERSION = "regime_rules_v1"
REGIME_RULE_PRECEDENCE: tuple[str, ...] = (
    "1_structural_stress_mcap_or_breadth",
    "2_sentiment_stress_fear_greed_vs_bullish_structure",
    "3_risk_on_altseason",
    "4_btc_led_expansion",
    "5_range_consolidation_fallback",
)
REGIME_THRESHOLDS: dict[str, float | int | tuple[str, ...]] = {
    "structural_stress_mcap_24h_max_pct": -2.0,
    "structural_stress_breadth_max_pct": 30.0,
    "sentiment_stress_fear_greed_max": 30,
    "bullish_structure_mcap_min_pct": 0.0,
    "bullish_structure_breadth_min_pct": 60.0,
    "risk_on_fear_greed_min": 55,
    "btc_led_mcap_min_pct": 0.0,
    "btc_led_dom_min_pp": 0.0,
    "min_breadth_sample": MIN_BREADTH_SAMPLE,
    "max_historical_skew_hours": DEFAULT_MAX_HISTORICAL_SKEW_HOURS,
    "rule_precedence": REGIME_RULE_PRECEDENCE,
}


@dataclass(frozen=True)
class RegimeAssessment:
    regime: str | None
    rationale: list[str]
    signal_conflict: bool = False
    confidence: str | None = None
    dominant_signals: list[str] = field(default_factory=list)
    conflicting_signals: list[str] = field(default_factory=list)


def classify_regime(
    *,
    total_mcap_change_24h_pct: float | None,
    btc_dominance_change_24h: float | None,
    top50_breadth_positive_pct: float | None,
    fear_greed_value: float | None,
    btc_outperforming_median_alt: bool | None,
    breadth_sample_size: int | None = None,
    stale_inputs: bool = False,
    fear_greed_avg_7d: float | None = None,
    fear_greed_avg_30d: float | None = None,
    fear_greed_change_7d: float | None = None,
    total_mcap_change_7d_pct: float | None = None,
    historical_context_skew_hours: float | None = None,
    max_historical_skew_hours: float = DEFAULT_MAX_HISTORICAL_SKEW_HOURS,
    stabilizing_7d_majors_count: int | None = None,
    majors_sample_count: int | None = None,
) -> RegimeAssessment:
    present = [
        total_mcap_change_24h_pct,
        btc_dominance_change_24h,
        top50_breadth_positive_pct,
        fear_greed_value,
        btc_outperforming_median_alt,
    ]
    available_count = sum(1 for value in present if value is not None)
    if available_count == 0:
        return RegimeAssessment(
            None,
            ["No regime inputs were available."],
            confidence=None,
        )

    low_breadth_sample = (
        breadth_sample_size is not None and breadth_sample_size < MIN_BREADTH_SAMPLE
    )
    effective_breadth = None if breadth_sample_size == 0 else top50_breadth_positive_pct

    structural_stress = _structural_stress_reasons(
        total_mcap_change_24h_pct,
        effective_breadth,
    )
    sentiment_stress = fear_greed_value is not None and fear_greed_value <= 30
    strong_bullish_structure = (
        total_mcap_change_24h_pct is not None
        and total_mcap_change_24h_pct > 0
        and effective_breadth is not None
        and effective_breadth >= 60
    )

    dominant: list[str] = []
    conflicts: list[str] = []
    notes: list[str] = []

    has_skewed_history = (
        historical_context_skew_hours is not None
        and historical_context_skew_hours > max_historical_skew_hours
    )
    if low_breadth_sample:
        notes.append(
            f"Breadth sample size ({breadth_sample_size}) is below minimum "
            f"{MIN_BREADTH_SAMPLE}; classification confidence reduced."
        )
    if stale_inputs:
        notes.append(
            "One or more regime inputs are aging/stale; classification confidence reduced."
        )
    if has_skewed_history:
        notes.append(
            f"7d/30d historical macro context lags live quotes by "
            f"{historical_context_skew_hours:.1f}h (>{max_historical_skew_hours:.1f}h); "
            "confidence capped due to temporal skew."
        )
    if fear_greed_avg_7d is not None and fear_greed_avg_30d is not None:
        delta_avg = fear_greed_avg_7d - fear_greed_avg_30d
        direction = (
            "improving" if delta_avg >= 3.0 else ("deteriorating" if delta_avg <= -3.0 else "flat")
        )
        notes.append(
            f"Historical Fear & Greed trend is {direction} "
            f"(7d avg {fear_greed_avg_7d:.1f} vs 30d avg {fear_greed_avg_30d:.1f})."
        )
    if fear_greed_change_7d is not None and abs(fear_greed_change_7d) >= 15.0:
        notes.append(
            f"7d Fear & Greed shifted sharply ({fear_greed_change_7d:+.1f} pts), "
            "indicating rapid multi-day sentiment transition."
        )
    comparable_mcap_7d = None if has_skewed_history else total_mcap_change_7d_pct
    if total_mcap_change_7d_pct is not None:
        if has_skewed_history:
            notes.append(
                f"7d total market-cap trend is {total_mcap_change_7d_pct:+.2f}% on a "
                "skewed historical clock and is not used as a conflicting signal."
            )
        else:
            notes.append(f"7d total market-cap trend is {total_mcap_change_7d_pct:+.2f}%.")

    # 1. Structural stress (mcap <= -2% or breadth <= 30%) cannot be erased by positive sentiment
    if structural_stress:
        dominant.extend(structural_stress)
        if sentiment_stress:
            dominant.append(f"Fear & Greed is at {fear_greed_value:.0f} (<= 30).")
        elif fear_greed_value is not None and fear_greed_value >= 65:
            conflicts.append(
                f"Fear & Greed ({fear_greed_value:.0f}) remains elevated despite structural stress."
            )
        if effective_breadth is not None and effective_breadth >= 60:
            conflicts.append(
                f"Top-50 breadth ({effective_breadth:.1f}%) is positive despite "
                "market-cap drawdown."
            )
        if comparable_mcap_7d is not None and comparable_mcap_7d > 0.0:
            conflicts.append(
                f"7d total market cap remains positive ({comparable_mcap_7d:+.2f}%) "
                "despite 24h structural stress."
            )
        if (
            stabilizing_7d_majors_count is not None
            and majors_sample_count is not None
            and majors_sample_count >= 5
            and stabilizing_7d_majors_count > (majors_sample_count / 2.0)
        ):
            conflicts.append(
                f"Multi-horizon divergence: {stabilizing_7d_majors_count}/{majors_sample_count} "
                "top majors show positive 7d stabilization despite 24h structural stress."
            )
        has_conflict = bool(conflicts)
        confidence = _confidence(
            available_count=available_count,
            has_conflict=has_conflict,
            stale_inputs=stale_inputs,
            skewed_history=has_skewed_history,
            low_breadth_sample=low_breadth_sample,
            strong_agreement=(len(dominant) >= 2),
        )
        rationale = [*dominant, *conflicts, *notes]
        return RegimeAssessment(
            "RISK_OFF_STRESS",
            rationale,
            signal_conflict=has_conflict,
            confidence=confidence,
            dominant_signals=dominant,
            conflicting_signals=conflicts,
        )

    # 2. Sentiment-only stress (F&G <= 30) conflicts with strong positive market structure
    if sentiment_stress:
        if strong_bullish_structure:
            dominant.append(
                f"Total market cap is +{total_mcap_change_24h_pct:.2f}% (24h) with "
                f"{effective_breadth:.1f}% Top-50 positive breadth."
            )
            if btc_dominance_change_24h is not None and btc_dominance_change_24h > 0:
                dominant.append(
                    f"BTC dominance rose +{btc_dominance_change_24h:.2f}pp"
                    + (
                        " with BTC outperforming the median alt."
                        if btc_outperforming_median_alt
                        else "."
                    )
                )
            conflicts.append(
                f"Fear & Greed at {fear_greed_value:.0f} (<= 30) strongly conflicts with "
                "broad positive market structure; single lagging sentiment reading cannot "
                "force RISK_OFF_STRESS."
            )
            rationale = [
                "Market structure and sentiment are in explicit conflict "
                "(relief rally / lagging fear); classified as RANGE_CONSOLIDATION "
                "with LOW confidence.",
                *dominant,
                *conflicts,
                *notes,
            ]
            return RegimeAssessment(
                "RANGE_CONSOLIDATION",
                rationale,
                signal_conflict=True,
                confidence="LOW",
                dominant_signals=dominant,
                conflicting_signals=conflicts,
            )
        dominant.append(
            f"Fear & Greed is at {fear_greed_value:.0f} (<= 30) without offsetting rally."
        )
        confidence = _confidence(
            available_count=available_count,
            has_conflict=False,
            stale_inputs=stale_inputs,
            skewed_history=has_skewed_history,
            low_breadth_sample=low_breadth_sample,
            strong_agreement=False,
        )
        return RegimeAssessment(
            "RISK_OFF_STRESS",
            [*dominant, *notes],
            signal_conflict=False,
            confidence=confidence,
            dominant_signals=dominant,
            conflicting_signals=[],
        )

    # 3. Risk-on altseason
    if _risk_on(
        total_mcap_change_24h_pct,
        btc_dominance_change_24h,
        effective_breadth,
        fear_greed_value,
    ):
        dominant.append(
            "Market cap is rising, BTC dominance is falling, breadth is at least 60%, "
            "and Fear & Greed is at least 55."
        )
        confidence = _confidence(
            available_count=available_count,
            has_conflict=False,
            stale_inputs=stale_inputs,
            skewed_history=has_skewed_history,
            low_breadth_sample=low_breadth_sample,
            strong_agreement=True,
        )
        return RegimeAssessment(
            "RISK_ON_ALTSEASON",
            [*dominant, *notes],
            signal_conflict=False,
            confidence=confidence,
            dominant_signals=dominant,
            conflicting_signals=[],
        )

    # 4. BTC-led expansion
    if _btc_led(
        total_mcap_change_24h_pct,
        btc_dominance_change_24h,
        btc_outperforming_median_alt,
    ):
        dominant.append(
            "Market cap is rising, BTC dominance is rising, and BTC is ahead of the median alt."
        )
        confidence = _confidence(
            available_count=available_count,
            has_conflict=False,
            stale_inputs=stale_inputs,
            skewed_history=has_skewed_history,
            low_breadth_sample=low_breadth_sample,
            strong_agreement=(effective_breadth is not None and effective_breadth >= 40),
        )
        return RegimeAssessment(
            "BTC_LED_EXPANSION",
            [*dominant, *notes],
            signal_conflict=False,
            confidence=confidence,
            dominant_signals=dominant,
            conflicting_signals=[],
        )

    # 5. Range / mixed consolidation
    has_conflict = (
        total_mcap_change_24h_pct is not None
        and effective_breadth is not None
        and (
            (total_mcap_change_24h_pct > 1 and effective_breadth < 45)
            or (total_mcap_change_24h_pct < -1 and effective_breadth > 55)
        )
    )
    if has_conflict:
        conflicts.append(
            f"Market cap change ({total_mcap_change_24h_pct:+.2f}%) diverges from "
            f"Top-50 breadth ({effective_breadth:.1f}%)."
        )
    dominant.append("Signals are mixed, so no directional regime rule matched.")
    confidence = _confidence(
        available_count=available_count,
        has_conflict=has_conflict,
        stale_inputs=stale_inputs,
        skewed_history=has_skewed_history,
        low_breadth_sample=low_breadth_sample,
        strong_agreement=False,
    )
    return RegimeAssessment(
        "RANGE_CONSOLIDATION",
        [*dominant, *conflicts, *notes],
        signal_conflict=has_conflict,
        confidence=confidence,
        dominant_signals=dominant,
        conflicting_signals=conflicts,
    )


def _structural_stress_reasons(
    market_cap_change: float | None,
    breadth: float | None,
) -> list[str]:
    reasons: list[str] = []
    if market_cap_change is not None and market_cap_change <= -2:
        reasons.append("Total market-cap change is at or below -2%.")
    if breadth is not None and breadth <= 30:
        reasons.append("Top-50 breadth is at or below 30%.")
    return reasons


def _confidence(
    *,
    available_count: int,
    has_conflict: bool,
    stale_inputs: bool,
    low_breadth_sample: bool,
    strong_agreement: bool,
    skewed_history: bool = False,
) -> str:
    if has_conflict or stale_inputs or low_breadth_sample or available_count < 3:
        return "LOW"
    if skewed_history:
        return "MEDIUM"
    if strong_agreement and available_count >= 4:
        return "HIGH"
    return "MEDIUM"


def _risk_on(
    market_cap_change: float | None,
    dominance_change: float | None,
    breadth: float | None,
    fear_greed: float | None,
) -> bool:
    return (
        market_cap_change is not None
        and market_cap_change > 0
        and dominance_change is not None
        and dominance_change < 0
        and breadth is not None
        and breadth >= 60
        and fear_greed is not None
        and fear_greed >= 55
    )


def _btc_led(
    market_cap_change: float | None,
    dominance_change: float | None,
    btc_outperforming: bool | None,
) -> bool:
    return (
        market_cap_change is not None
        and market_cap_change > 0
        and dominance_change is not None
        and dominance_change > 0
        and btc_outperforming is True
    )
