"""Post-stratification block over per-stratum sufficient statistics."""
from __future__ import annotations

from typing import Any

from app.backend.app.i18n import translate
from app.backend.app.stats import stratification
from app.backend.app.stats.binary import binomial_difference_variance


def _stratum_arm_estimate(metric_type: str, arm: dict[str, Any]) -> tuple[float, float] | None:
    """``(point estimate, variance of that estimate)`` for one stratum arm, or ``None`` when the arm
    has fewer than 2 users (too small to contribute a per-stratum effect variance)."""
    n = int(arm["exposed_users"])
    if n < 2:
        return None
    if metric_type == "binary":
        return stratification.binary_point_variance(int(arm["converted_users"]), n)
    return stratification.continuous_point_variance(
        float(arm["value_sum"]),
        float(arm["value_sq_sum"]),
        n,
        value_centered_ss=arm.get("value_centered_ss"),
    )


def _stratum_difference(
    metric_type: str, control: dict[str, Any], treatment: dict[str, Any]
) -> dict[str, float] | None:
    if metric_type == "binary":
        control_n = int(control["exposed_users"])
        treatment_n = int(treatment["exposed_users"])
        if min(control_n, treatment_n) < 2:
            return None
        delta, variance = binomial_difference_variance(
            int(treatment["converted_users"]), treatment_n,
            int(control["converted_users"]), control_n,
        )
        return {"delta": delta, "variance": variance}

    control_estimate = _stratum_arm_estimate(metric_type, control)
    treatment_estimate = _stratum_arm_estimate(metric_type, treatment)
    if control_estimate is None or treatment_estimate is None:
        return None
    return stratification.stratum_difference(control_estimate, treatment_estimate)


def _empty_stratum_arm() -> dict[str, Any]:
    return {"exposed_users": 0, "converted_users": 0, "value_sum": 0.0, "value_sq_sum": 0.0}


def _accumulate_stratum_arm(target: dict[str, Any], arm: dict[str, Any]) -> None:
    target["exposed_users"] += int(arm["exposed_users"])
    target["converted_users"] += int(arm["converted_users"])
    target["value_sum"] += float(arm["value_sum"])
    target["value_sq_sum"] += float(arm["value_sq_sum"])


def _pool_stratum_arms(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Pool raw moments and stable centered SS when every non-empty part provides it."""
    pooled = _empty_stratum_arm()
    contributors = [arm for arm in parts if int(arm["exposed_users"]) > 0]
    for arm in contributors:
        _accumulate_stratum_arm(pooled, arm)
    if contributors and all("value_centered_ss" in arm for arm in contributors):
        total_n = int(pooled["exposed_users"])
        grand_mean = float(pooled["value_sum"]) / total_n
        centered = 0.0
        for arm in contributors:
            arm_n = int(arm["exposed_users"])
            arm_mean = float(arm["value_sum"]) / arm_n
            delta = arm_mean - grand_mean
            centered += float(arm["value_centered_ss"]) + arm_n * delta * delta
        pooled["value_centered_ss"] = centered
    return pooled


def _stratified_comparison(
    metric_type: str,
    strata: list[dict[str, Any]],
    treatment_index: int,
    alpha: float,
) -> dict[str, Any]:
    strata_effects: list[dict[str, Any]] = []
    combine_input: list[dict[str, Any]] = []
    control_parts: list[dict[str, Any]] = []
    treatment_parts: list[dict[str, Any]] = []
    for stratum in strata:
        by_index = {int(arm["variation_index"]): arm for arm in stratum.get("variations", [])}
        control = by_index.get(0)
        treatment = by_index.get(treatment_index)
        control_n = int(control["exposed_users"]) if control else 0
        treatment_n = int(treatment["exposed_users"]) if treatment else 0
        delta: float | None = None
        if control is not None and treatment is not None:
            difference = _stratum_difference(metric_type, control, treatment)
            if difference is not None:
                control_parts.append(control)
                treatment_parts.append(treatment)
                delta = difference["delta"]
                combine_input.append(
                    {
                        "n": control_n + treatment_n,
                        "delta": difference["delta"],
                        "variance": difference["variance"],
                    }
                )
        strata_effects.append(
            {
                "stratum": str(stratum["stratum"]),
                "users": control_n + treatment_n,
                "control_users": control_n,
                "treatment_users": treatment_n,
                "effect": delta,
            }
        )

    base: dict[str, Any] = {
        "treatment_index": treatment_index,
        "status": "insufficient_data",
        "effect": None,
        "standard_error": None,
        "test_statistic": None,
        "p_value": None,
        "ci_lower": None,
        "ci_upper": None,
        "ci_level": None,
        "is_significant": None,
        "variance_reduction_pct": None,
        "num_strata": None,
        "strata": strata_effects,
        "note": translate("live_stats.stratified.insufficient_data"),
    }
    combined = stratification.combine_strata(combine_input, alpha) if combine_input else None
    if combined is None:
        return base

    pooled_control = _pool_stratum_arms(control_parts)
    pooled_treatment = _pool_stratum_arms(treatment_parts)
    # Compare the stratified and naive estimates over the same contributing strata.
    variance_reduction: float | None = None
    pooled_control_estimate = _stratum_arm_estimate(metric_type, pooled_control)
    pooled_treatment_estimate = _stratum_arm_estimate(metric_type, pooled_treatment)
    if pooled_control_estimate is not None and pooled_treatment_estimate is not None:
        pooled_variance = pooled_control_estimate[1] + pooled_treatment_estimate[1]
        variance_reduction = stratification.variance_reduction_pct(
            pooled_variance, combined["variance"]
        )

    return {
        "treatment_index": treatment_index,
        "status": "ok",
        "effect": combined["effect"],
        "standard_error": combined["standard_error"],
        "test_statistic": combined["test_statistic"],
        "p_value": combined["p_value"],
        "ci_lower": combined["ci_lower"],
        "ci_upper": combined["ci_upper"],
        "ci_level": combined["ci_level"],
        "alpha": alpha,
        "is_significant": combined["is_significant"],
        "variance_reduction_pct": (
            round(variance_reduction, 4) if variance_reduction is not None else None
        ),
        "num_strata": combined["num_strata"],
        "strata": strata_effects,
        "note": None,
    }


def _build_stratified_block(
    *,
    metric_type: str,
    alpha: float,
    variants_count: int,
    exposed_total: int,
    stratified_aggregates: dict[str, Any] | None,
) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "num_strata": None,
        "stratified_users_total": None,
        "exposed_users_total": None,
        "comparisons": [],
    }
    if metric_type not in ("binary", "continuous"):
        return {"status": "unavailable", "note": translate("live_stats.stratified.not_applicable"), **empty}

    aggregates = stratified_aggregates or {}
    if aggregates.get("too_many_strata"):
        return {
            "status": "too_many_strata",
            "note": translate("live_stats.stratified.too_many"),
            **empty,
            "num_strata": aggregates.get("num_strata"),
            "exposed_users_total": exposed_total,
        }

    strata = list(aggregates.get("strata", []))
    covered_total = sum(
        int(arm["exposed_users"]) for stratum in strata for arm in stratum.get("variations", [])
    )
    if not strata or covered_total == 0:
        return {
            "status": "unavailable",
            "note": translate("live_stats.stratified.unavailable"),
            **empty,
            "num_strata": len(strata) or None,
            "stratified_users_total": 0,
            "exposed_users_total": exposed_total,
        }

    comparisons = [
        _stratified_comparison(metric_type, strata, treatment_index, alpha)
        for treatment_index in range(1, variants_count)
    ]
    return {
        "status": "available",
        "note": translate("live_stats.stratified.available"),
        "num_strata": len(strata),
        "stratified_users_total": covered_total,
        "exposed_users_total": exposed_total,
        "comparisons": comparisons,
    }


# --- Guardrail metrics on live data (F4) -----------------------------------------------------
#
# A guardrail metric must not be harmed by the treatment. Unlike the two-sided primary test, each
# guardrail is checked with a *directed* one-sided breach test (``stats.guardrail``): the harm is the
# treatment−control difference signed by the guardrail's harm direction, its variance is the same
# unpooled (binary p(1−p)/n) / Welch (continuous s²/n) variance the primary comparison uses, and a
# breach is a statistically significant degradation beyond an optional tolerance margin. Guardrail
# outcomes are ingested through the ordinary conversion stream (one conversion metric per guardrail
# name) and rolled up by ``repository.get_experiment_analysis_aggregates`` per guardrail — no new
# store and no new test statistic. A breach feeds the decision readout as a ship blocker.
