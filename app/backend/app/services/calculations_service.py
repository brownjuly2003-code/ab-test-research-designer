import math
from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction
from statistics import NormalDist, StatisticsError
from typing import Any

from app.backend.app.constants import MAX_SUPPORTED_VARIANTS
from app.backend.app.i18n import translate
from app.backend.app.metric_capabilities import requires_std_dev_for_planning
from app.backend.app.rules.engine import evaluate_warnings
from app.backend.app.stats.bayesian import (
    bayesian_sample_size_binary,
    bayesian_sample_size_continuous,
)
from app.backend.app.stats.binary import (
    binary_planning_rates,
    calculate_binary_sample_size,
    two_sided_normal_critical,
)
from app.backend.app.stats.cluster import inflate_for_cluster_design
from app.backend.app.stats.continuous import (
    absolute_continuous_effect,
    calculate_continuous_sample_size,
    calculate_cuped_theta,
    calculate_cuped_variance_reduction,
)
from app.backend.app.stats.duration import estimate_experiment_duration_days
from app.backend.app.stats.equivalence import (
    calculate_tost_sample_size,
    tost_power_quantile,
)
from app.backend.app.stats.fisher_exact import calculate_fisher_exact_sample_size
from app.backend.app.stats.mann_whitney import calculate_mann_whitney_sample_size
from app.backend.app.stats.poisson_rate import calculate_poisson_rate_sample_size
from app.backend.app.stats.sequential import (
    obrien_fleming_boundaries,
    sequential_sample_size_inflation,
)


def _validate_variant_configuration(variants_count: int, traffic_split: list[int]) -> None:
    if not 2 <= variants_count <= MAX_SUPPORTED_VARIANTS:
        raise ValueError(f"variants_count must be between 2 and {MAX_SUPPORTED_VARIANTS}")
    if len(traffic_split) != variants_count:
        raise ValueError("traffic_split length must match variants_count")


def sequential_design_sizes(calculations: dict[str, Any]) -> dict[str, int] | None:
    """Return the sequential maximum only when the snapshot has all three figures."""
    per_variant = calculations.get("sequential_adjusted_sample_size")
    total = calculations.get("sequential_total_sample_size")
    days = calculations.get("sequential_duration_days")
    if per_variant is None or total is None or days is None:
        return None
    return {"sample_size_per_variant": per_variant, "total_sample_size": total, "estimated_duration_days": days}


def planned_design_size(calculations: dict[str, Any]) -> dict[str, Any]:
    """The size and duration the experiment has to be planned for.

    ``results`` always holds the fixed-horizon design. With interim looks the plan is the
    group-sequential maximum: live monitoring places its looks on that size, so a report that
    quoted the fixed-horizon numbers promised a shorter test than the one that is monitored.
    Analyses stored before the sequential total and duration existed keep their fixed-horizon
    numbers, so the values always describe one design. ``clusters_per_variant`` is the number
    of whole clusters that size needs in a cluster-randomized design (``None`` otherwise).
    """
    results = calculations["results"]
    clusters_per_variant = calculations.get("clusters_per_variant")
    sequential = sequential_design_sizes(calculations)
    if sequential is None:
        return {
            "sequential": False,
            "sample_size_per_variant": results["sample_size_per_variant"],
            "total_sample_size": results["total_sample_size"],
            "estimated_duration_days": results["estimated_duration_days"],
            "clusters_per_variant": clusters_per_variant,
        }
    avg_cluster_size = calculations.get("avg_cluster_size")
    if clusters_per_variant is not None and avg_cluster_size:
        clusters_per_variant = math.ceil(sequential["sample_size_per_variant"] / Fraction(str(avg_cluster_size)))
    return {
        "sequential": True,
        **sequential,
        "clusters_per_variant": clusters_per_variant,
    }


def sequential_plan_note(calculations: dict[str, Any], *, use_total_sample: bool = False) -> str | None:
    """The sentence that tells a reader the quoted plan is the sequential maximum and names
    the fixed-horizon design it is compared with, when the snapshot has those details."""
    if sequential_design_sizes(calculations) is None:
        return None
    boundaries = calculations.get("sequential_boundaries")
    inflation = calculations.get("sequential_inflation_factor")
    results = calculations.get("results")
    if (
        not isinstance(boundaries, list) or len(boundaries) < 2
        or not isinstance(inflation, (int, float)) or not 1 <= inflation < math.inf
        or not isinstance(results, dict)
    ):
        return None
    fixed_n = results.get("sample_size_per_variant")
    fixed_days = results.get("estimated_duration_days")
    if not isinstance(fixed_n, int) or not isinstance(fixed_days, int):
        return None
    fixed_sample = translate("report.users_per_variant", {"count": f"{fixed_n:,}"})
    if use_total_sample:
        total = results.get("total_sample_size")
        fixed_sample = translate("report.users_in_total", {"count": f"{total:,}"}) if isinstance(total, int) else f"n={fixed_n:,}"
    return translate(
        "report.sequential_plan_note",
        {
            "n_looks": len(boundaries),
            "pct": f"{(inflation - 1) * 100:.1f}",
            "fixed_sample": fixed_sample,
            "fixed_duration_days": fixed_days,
        },
    )


def _fraction(value: Any) -> float | None:
    """``value`` as a float when it is a number strictly between 0 and 1."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1:
        return None
    return float(value)


def binary_sensitivity_candidates(baseline: float, current_mde: float, candidates: list[float]) -> list[float]:
    """Omit hypothetical uplifts reaching 100% conversion. Keep the design's MDE for normal validation."""
    feasible = []
    for mde in candidates:
        _, variant_rate = binary_planning_rates(baseline, baseline * (mde / 100))
        if mde == current_mde or 0 < variant_rate < 1:
            feasible.append(mde)
    return feasible


def power_curve_sample_sizes(
    calculations: dict[str, Any],
    powers: Sequence[float],
    *,
    variants_count: int | None = None,
) -> list[int] | None:
    """The fixed-horizon size per variant at other power levels, rescaled from the computed one.

    ``n(power) = n * ((z_alpha + z_power) / (z_alpha + z_computed)) ** 2`` with the quantile
    of the per-comparison alpha the size was computed for (Bonferroni with more than two
    variants), so the curve passes through the computed size whatever test, traffic split and
    cluster inflation it was sized with. An equivalence (TOST) plan is sized with the
    one-sided level and with the power split between its two bounds, so it is rescaled with
    those quantiles. For the exact tests (Fisher, Poisson) the normal quantiles are an
    approximation away from the computed point.

    An analysis stored before the per-comparison alpha was recorded carries the nominal one
    only; it is then derived from ``variants_count`` when the caller knows the design.
    ``None`` when the calculation has no usable size, alpha or power, or a level has no
    quantile.
    """
    summary = calculations.get("calculation_summary")
    results = calculations.get("results")
    if not isinstance(summary, dict) or not isinstance(results, dict):
        return None
    sample_size = results.get("sample_size_per_variant")
    computed_power = _fraction(summary.get("power"))
    alpha = _fraction(summary.get("adjusted_alpha"))
    if alpha is None:
        alpha = _fraction(summary.get("alpha"))
        if (
            alpha is not None
            and not isinstance(variants_count, bool)
            and isinstance(variants_count, int)
            and variants_count > 2
        ):
            alpha = alpha / (variants_count - 1)
    if isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size <= 0:
        return None
    if alpha is None or computed_power is None:
        return None

    dist = NormalDist()
    equivalence = summary.get("planned_test") == "tost"

    def z_power(power: float) -> float:
        return tost_power_quantile(power) if equivalence else dist.inv_cdf(power)

    try:
        z_alpha = -dist.inv_cdf(alpha) if equivalence else two_sided_normal_critical(alpha)
        z_computed = z_alpha + z_power(computed_power)
        if z_computed <= 0:
            return None
        minimum = 2 if equivalence else 1
        sizes = []
        for power in powers:
            if power == computed_power:
                sizes.append(sample_size)  # Preserve the saved integer even above 2**53.
                continue
            # As in sizing, a nonpositive required drift already meets the target.
            drift = max(0.0, z_alpha + z_power(power))
            sizes.append(max(minimum, round(sample_size * (drift / z_computed) ** 2)))
        return sizes
    except (StatisticsError, TypeError, OverflowError):
        # Includes a legacy per-comparison alpha that underflowed in the Bonferroni correction.
        return None


def allocated_traffic_fraction(
    holdout_fraction: float | None, mutually_exclusive_experiments: int | None
) -> Fraction:
    """The share of the effective traffic a holdout and mutually exclusive tests leave.

    It slows the accrual and leaves the sample size alone, so it scales durations only.
    """
    holdout = Fraction(str(holdout_fraction)) if holdout_fraction is not None else Fraction(0)
    me_count = int(mutually_exclusive_experiments) if mutually_exclusive_experiments is not None else 1
    return (1 - holdout) / me_count


def _build_bonferroni_note(variants_count: int, adjusted_alpha: float | None) -> str | None:
    if variants_count <= 2 or adjusted_alpha is None:
        return None

    comparison_count = max(1, variants_count - 1)
    return (
        f"Bonferroni correction is applied across {comparison_count} treatment-vs-control comparisons "
        f"with adjusted alpha {adjusted_alpha:.6g}. Consider a less conservative correction if the design "
        "becomes impractically large."
    )


# Default planned analysis per metric type when the request does not name one. "z_test" is the
# historical normal-approximation path (binary two-proportion z; continuous/ratio mean z formula);
# count metrics have exactly one plan (the conditional Poisson rate test).
_DEFAULT_PLANNED_TEST = {
    "binary": "z_test",
    "continuous": "z_test",
    "ratio": "z_test",
    "count": "poisson_rate",
}


def default_planned_test(metric_type: str | None) -> str | None:
    """The test a design is sized for when it names none."""
    return _DEFAULT_PLANNED_TEST.get(metric_type or "")


def calculate_experiment_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    metric_type = payload["metric_type"]
    variants_count = int(payload.get("variants_count", len(payload["traffic_split"])))
    traffic_split = payload["traffic_split"]
    n_looks = int(payload.get("n_looks", 1))
    planned_test = payload.get("planned_test") or _DEFAULT_PLANNED_TEST.get(metric_type)

    _validate_variant_configuration(variants_count, traffic_split)

    if metric_type == "binary":
        if planned_test == "fisher_exact":
            calculation_summary = calculate_fisher_exact_sample_size(
                baseline_rate=payload["baseline_value"],
                mde_pct=payload["mde_pct"],
                alpha=payload["alpha"],
                power=payload["power"],
                variants_count=variants_count,
            )
        elif planned_test == "z_test":
            calculation_summary = calculate_binary_sample_size(
                baseline_rate=payload["baseline_value"],
                mde_pct=payload["mde_pct"],
                alpha=payload["alpha"],
                power=payload["power"],
                variants_count=variants_count,
                traffic_split=traffic_split,
            )
        else:
            raise ValueError(f"Unsupported planned_test for binary metrics: {planned_test}")
    elif metric_type == "continuous" and planned_test == "mann_whitney":
        if payload.get("std_dev") is None and requires_std_dev_for_planning(metric_type):
            raise ValueError("std_dev must be positive for continuous and ratio metrics")
        calculation_summary = calculate_mann_whitney_sample_size(
            baseline_mean=payload["baseline_value"],
            std_dev=payload["std_dev"],
            mde_pct=payload["mde_pct"],
            alpha=payload["alpha"],
            power=payload["power"],
            variants_count=variants_count,
        )
    elif metric_type == "continuous" and planned_test == "tost":
        if payload.get("std_dev") is None and requires_std_dev_for_planning(metric_type):
            raise ValueError("std_dev must be positive for continuous and ratio metrics")
        if payload.get("equivalence_margin_pct") is None:
            raise ValueError("equivalence_margin_pct is required for a TOST equivalence plan")
        calculation_summary = calculate_tost_sample_size(
            baseline_mean=payload["baseline_value"],
            std_dev=payload["std_dev"],
            equivalence_margin_pct=payload["equivalence_margin_pct"],
            alpha=payload["alpha"],
            power=payload["power"],
            variants_count=variants_count,
        )
        # An equivalence plan is driven by the margin, not the MDE (the assumptions say so), but
        # the summary still echoes the user's MDE fields for a uniform response shape.
        calculation_summary["mde_pct"] = payload["mde_pct"]
        calculation_summary["mde_absolute"] = absolute_continuous_effect(payload["baseline_value"], payload["mde_pct"])
    elif metric_type in ("continuous", "ratio"):
        if planned_test != "z_test":
            raise ValueError(f"Unsupported planned_test for {metric_type} metrics: {planned_test}")
        if payload.get("std_dev") is None and requires_std_dev_for_planning(metric_type):
            raise ValueError("std_dev must be positive for continuous and ratio metrics")
        calculation_summary = calculate_continuous_sample_size(
            baseline_mean=payload["baseline_value"],
            std_dev=payload["std_dev"],
            mde_pct=payload["mde_pct"],
            alpha=payload["alpha"],
            power=payload["power"],
            variants_count=variants_count,
            traffic_split=traffic_split,
        )
        if metric_type == "ratio":
            # A ratio metric R = E[Y]/E[X] is sized by the delta method: the per-user linearized value
            # (numerator - R*denominator) is the continuous analysis unit, with mean R (baseline_value)
            # and the supplied per-user standard deviation, so the two-sample continuous sample-size
            # formula applies unchanged. Restamp the metric identity and the lead assumption the
            # continuous calculator returned.
            calculation_summary["metric_type"] = "ratio"
            calculation_summary["assumptions"] = [
                "Ratio metric sized by the delta method: the per-user value "
                "(numerator - R x denominator) is the analysis unit, with baseline ratio R and the "
                "supplied per-user standard deviation.",
                *calculation_summary["assumptions"][1:],
            ]
    elif metric_type == "count":
        # Reachable today at the service level (the wizard/schema count metric type is the 2.2
        # increment); sized through the same conditional framing the Poisson rate analyzer uses.
        if planned_test != "poisson_rate":
            raise ValueError(f"Unsupported planned_test for count metrics: {planned_test}")
        calculation_summary = calculate_poisson_rate_sample_size(
            baseline_rate=payload["baseline_value"],
            mde_pct=payload["mde_pct"],
            alpha=payload["alpha"],
            power=payload["power"],
            exposure_per_user=payload.get("exposure_per_user") or 1.0,
            variants_count=variants_count,
        )
    else:
        raise ValueError(f"Unsupported metric_type: {metric_type}")

    # Cluster-randomized design effect (P5.2). When the randomization unit is a cluster and the
    # average cluster size + ICC are supplied, inflate the individual-level per-arm sample size by
    # the Kish design effect DEFF = 1 + (m - 1)*ICC (Donner & Klar 2000; Hayes & Moulton 2009).
    # Applied to the primary plan here — and, further down, to the CUPED and Bayesian companions —
    # so every reported per-arm size reflects the design; it degenerates to the individual-level
    # path exactly at ICC=0 or m=1. The duration below is computed from the inflated size, and the
    # sequential block reuses it, so both stack correctly for free. The deterministic
    # CLUSTER_RANDOMIZATION warning still fires: sizing accounts for clustering, but the live
    # analysis still uses naive SEs (cluster-robust analysis is a separate future increment).
    avg_cluster_size = payload.get("avg_cluster_size")
    icc = payload.get("icc")
    cluster_design = (
        payload.get("randomization_unit") == "cluster"
        and avg_cluster_size is not None
        and icc is not None
    )
    design_effect: float | None = None
    clusters_per_variant: int | None = None
    if cluster_design and avg_cluster_size is not None and icc is not None:
        cluster = inflate_for_cluster_design(
            individual_sample_size_per_variant=calculation_summary["sample_size_per_variant"],
            avg_cluster_size=avg_cluster_size,
            icc=icc,
            variants_count=variants_count,
        )
        design_effect = cluster["design_effect"]
        clusters_per_variant = cluster["clusters_per_variant"]
        calculation_summary["sample_size_per_variant"] = cluster["sample_size_per_variant"]
        calculation_summary["total_sample_size"] = cluster["total_sample_size"]
        calculation_summary["assumptions"] = [
            *calculation_summary["assumptions"],
            (
                "Cluster-randomized design: the individual-level sample size is inflated by the Kish "
                f"design effect DEFF = 1 + (m - 1) x ICC = {design_effect:.4g} "
                f"(m = {avg_cluster_size:g} individuals per cluster, ICC = {icc:g}), requiring about "
                f"{clusters_per_variant:,} clusters per arm (Donner & Klar 2000; Hayes & Moulton 2009)."
            ),
            (
                "Cluster sizes are assumed equal; unequal cluster sizes inflate the true design effect "
                "further (Eldridge & Kerry's coefficient-of-variation correction is out of scope here)."
            ),
            (
                "The design effect adjusts the planned sample size only; the live analysis still uses "
                "naive standard errors, and valid cluster inference needs enough clusters per arm."
            ),
        ]

    holdout_fraction = payload.get("holdout_fraction")
    mutually_exclusive_experiments = payload.get("mutually_exclusive_experiments")
    traffic_allocation_fraction = allocated_traffic_fraction(
        holdout_fraction, mutually_exclusive_experiments
    )
    has_traffic_allocation = holdout_fraction is not None or mutually_exclusive_experiments is not None

    duration_uses_total = planned_test == "z_test" and metric_type in ("binary", "continuous", "ratio")
    duration = estimate_experiment_duration_days(
        sample_size_per_variant=calculation_summary["sample_size_per_variant"],
        expected_daily_traffic=payload["expected_daily_traffic"],
        audience_share_in_test=payload["audience_share_in_test"],
        traffic_split=traffic_split,
        traffic_allocation_fraction=traffic_allocation_fraction,
        total_sample_size=calculation_summary["total_sample_size"] if duration_uses_total else None,
    )

    result = {
        "calculation_summary": {
            "metric_type": calculation_summary["metric_type"],
            "baseline_value": calculation_summary["baseline_value"],
            "mde_pct": calculation_summary["mde_pct"],
            "mde_absolute": calculation_summary["mde_absolute"],
            "alpha": calculation_summary["alpha"],
            # The per-comparison alpha the size was computed for (alpha itself with two variants).
            "adjusted_alpha": calculation_summary.get("adjusted_alpha"),
            "power": calculation_summary["power"],
            "planned_test": planned_test,
            "equivalence_margin_pct": calculation_summary.get("equivalence_margin_pct"),
            "equivalence_margin_absolute": calculation_summary.get("equivalence_margin_absolute"),
        },
        "results": {
            "sample_size_per_variant": calculation_summary["sample_size_per_variant"],
            "total_sample_size": calculation_summary["total_sample_size"],
            "effective_daily_traffic": duration["effective_daily_traffic"],
            "estimated_duration_days": duration["estimated_duration_days"],
            "holdout_fraction": holdout_fraction,
            "mutually_exclusive_experiments": mutually_exclusive_experiments,
            "allocated_daily_traffic": (
                duration["allocated_daily_traffic"] if has_traffic_allocation else None
            ),
        },
        "assumptions": calculation_summary["assumptions"],
        "warnings": [],
        "bonferroni_note": _build_bonferroni_note(
            variants_count,
            calculation_summary.get("adjusted_alpha"),
        ),
        "design_effect": round(design_effect, 4) if design_effect is not None else None,
        "avg_cluster_size": avg_cluster_size if cluster_design else None,
        "icc": icc if cluster_design else None,
        "clusters_per_variant": clusters_per_variant,
        "bayesian_sample_size_per_variant": None,
        "bayesian_credibility": None,
        "bayesian_desired_precision": None,
        "bayesian_note": None,
        "sequential_boundaries": None,
        "sequential_inflation_factor": None,
        "sequential_adjusted_sample_size": None,
        "sequential_total_sample_size": None,
        "sequential_duration_days": None,
        "cuped_std": None,
        "cuped_sample_size_per_variant": None,
        "cuped_variance_reduction_pct": None,
        "cuped_duration_days": None,
        "cuped_theta": None,
    }

    # The CUPED companion quantifies variance reduction on the default mean-based plan; its numbers
    # (MDE-driven continuous formula) would be misleading next to a rank or equivalence plan.
    if (
        metric_type == "continuous"
        and planned_test == "z_test"
        and payload.get("cuped_correlation") is not None
        and payload.get("cuped_pre_experiment_std") is not None
    ):
        cuped_std, variance_reduction = calculate_cuped_variance_reduction(
            outcome_std=payload["std_dev"],
            pre_experiment_std=payload["cuped_pre_experiment_std"],
            correlation=payload["cuped_correlation"],
        )
        cuped_summary = calculate_continuous_sample_size(
            baseline_mean=payload["baseline_value"],
            std_dev=payload["std_dev"],
            residual_std_dev=cuped_std,
            mde_pct=payload["mde_pct"],
            alpha=payload["alpha"],
            power=payload["power"],
            variants_count=variants_count,
            traffic_split=traffic_split,
        )
        if cluster_design and avg_cluster_size is not None and icc is not None:
            # The design effect applies to the CUPED-reduced size too; leaving it individual-level
            # next to an inflated primary would understate it.
            cuped_summary = inflate_for_cluster_design(
                individual_sample_size_per_variant=cuped_summary["sample_size_per_variant"],
                avg_cluster_size=avg_cluster_size,
                icc=icc,
                variants_count=variants_count,
            )
        cuped_duration = estimate_experiment_duration_days(
            sample_size_per_variant=cuped_summary["sample_size_per_variant"],
            expected_daily_traffic=payload["expected_daily_traffic"],
            audience_share_in_test=payload["audience_share_in_test"],
            traffic_split=traffic_split,
            traffic_allocation_fraction=traffic_allocation_fraction,
            total_sample_size=cuped_summary["total_sample_size"],
        )
        # Keep the established four decimals for larger values without
        # rounding small-scale measurements or signed coefficients to zero.
        result["cuped_std"] = round(cuped_std, 4) if cuped_std >= 1 else cuped_std
        result["cuped_sample_size_per_variant"] = cuped_summary["sample_size_per_variant"]
        result["cuped_variance_reduction_pct"] = variance_reduction * 100
        result["cuped_duration_days"] = float(cuped_duration["estimated_duration_days"])
        result["cuped_theta"] = calculate_cuped_theta(
            outcome_std=payload["std_dev"],
            pre_experiment_std=payload["cuped_pre_experiment_std"],
            correlation=payload["cuped_correlation"],
        )

    # The Bayesian precision companion exists for the proportion/mean estimators only; a count
    # metric has no std_dev to feed the continuous branch (schema-level count arrives with 2.2).
    desired_precision = payload.get("desired_precision")
    if (
        payload.get("analysis_mode") == "bayesian"
        and desired_precision is not None
        and metric_type in ("binary", "continuous", "ratio")
    ):
        credibility = payload.get("credibility", 0.95)
        if metric_type == "binary":
            bayesian_sample_size = bayesian_sample_size_binary(
                baseline_rate=payload["baseline_value"],
                desired_precision=desired_precision / 100,
                credibility=credibility,
            )
            precision_unit = "pp"
        else:
            bayesian_sample_size = bayesian_sample_size_continuous(
                std_dev=payload["std_dev"],
                desired_precision=desired_precision,
                credibility=credibility,
            )
            precision_unit = "units"

        if cluster_design and avg_cluster_size is not None and icc is not None:
            # A credible-interval half-width is variance-driven, so the same design effect inflates
            # the Bayesian precision size just like the frequentist one.
            bayesian_sample_size = inflate_for_cluster_design(
                individual_sample_size_per_variant=bayesian_sample_size,
                avg_cluster_size=avg_cluster_size,
                icc=icc,
                variants_count=variants_count,
            )["sample_size_per_variant"]

        result["bayesian_sample_size_per_variant"] = bayesian_sample_size
        result["bayesian_credibility"] = credibility
        result["bayesian_desired_precision"] = desired_precision
        credibility_pct = (Decimal(str(credibility)) * 100).normalize()
        precision_label = str(desired_precision).removesuffix(".0")
        result["bayesian_note"] = (
            f"Bayesian estimate: N={bayesian_sample_size:,} per variant gives a "
            f"{credibility_pct:f}% credible interval half-width <= {precision_label} {precision_unit}."
        )

    if n_looks > 1:
        inflation = sequential_sample_size_inflation(
            n_looks=n_looks,
            alpha=calculation_summary["adjusted_alpha"],
            power=payload["power"],
        )
        # The boundaries spend the same per-comparison alpha the size was computed for and the
        # live comparisons are tested at (Bonferroni over treatment-vs-control comparisons).
        # With the nominal alpha here, a three-variant plan sized for 80% power monitored at
        # looser boundaries (final z 2.0635 instead of 2.3183) and spent alpha per comparison,
        # not per family.
        result["sequential_boundaries"] = obrien_fleming_boundaries(
            n_looks=n_looks,
            alpha=calculation_summary["adjusted_alpha"],
        )
        result["sequential_inflation_factor"] = round(inflation, 4)
        sequential_sample_size = math.ceil(calculation_summary["sample_size_per_variant"] * inflation)
        # Same total as live monitoring uses for its information fraction.
        sequential_total = sequential_sample_size * variants_count
        result["sequential_adjusted_sample_size"] = sequential_sample_size
        result["sequential_total_sample_size"] = sequential_total
        result["sequential_duration_days"] = estimate_experiment_duration_days(
            sample_size_per_variant=sequential_sample_size,
            expected_daily_traffic=payload["expected_daily_traffic"],
            audience_share_in_test=payload["audience_share_in_test"],
            traffic_split=traffic_split,
            traffic_allocation_fraction=traffic_allocation_fraction,
            total_sample_size=sequential_total if duration_uses_total else None,
        )["estimated_duration_days"]
        if clusters_per_variant is not None:
            # The cluster assumption above counts clusters for the fixed-horizon size; read
            # next to the sequential plan it promised fewer clusters than the plan fills.
            result["assumptions"] = [
                *result["assumptions"],
                (
                    f"With {n_looks} looks the experiment is planned for the group-sequential "
                    f"maximum of {sequential_sample_size:,} individuals per arm, about "
                    f"{planned_design_size(result)['clusters_per_variant']:,} clusters per arm; "
                    f"the {clusters_per_variant:,} clusters above are the fixed-horizon count."
                ),
            ]

    result["warnings"] = evaluate_warnings(
        payload=payload,
        results={
            # The low-traffic rules must see the traffic this experiment actually
            # receives after holdout / mutual exclusion (equals effective when neither
            # is set, so the no-allocation path is unchanged).
            "effective_daily_traffic": duration["allocated_daily_traffic"],
            # With interim looks the test may run to the sequential maximum, so the
            # duration rules judge that, not the shorter fixed-horizon estimate.
            "estimated_duration_days": planned_design_size(result)["estimated_duration_days"],
            "sequential_inflation_factor": result["sequential_inflation_factor"],
        },
    )
    return result
