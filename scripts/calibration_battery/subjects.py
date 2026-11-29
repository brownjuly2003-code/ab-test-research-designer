"""Thin adapters to production statistics. No numerical or decision rule is patched."""

from collections import Counter
from functools import lru_cache

from app.backend.app.evidence.stats_kernel import (
    AnalysisPlan,
    BinaryArmStatistics,
    BinarySufficientStatistics,
    LegacyStatsKernelAdapter,
    StatsKernelInputLineage,
    StatsKernelRequest,
    load_stats_kernel_build,
)
from app.backend.app.schemas.api import (
    ObservedResultsBinary,
    ObservedResultsContinuous,
    ResultsRequest,
)
from app.backend.app.services.decision_service import synthesize_decision
from app.backend.app.services.live_stats.common import _continuous_moments
from app.backend.app.services.live_stats.cuped import _build_cuped_block
from app.backend.app.services.live_stats.primary import (
    _build_comparison,
    _build_ratio_comparison,
)
from app.backend.app.services.results_service import (
    analyze_results,
    build_ratio_results_response,
)
from app.backend.app.stats.always_valid import evaluate_always_valid
from app.backend.app.stats.ratio import compare_ratios
from app.backend.app.stats.sequential import obrien_fleming_boundaries

from .sampling import population, true_effect

ALPHA = 0.05


@lru_cache(maxsize=3)
def boundaries(looks):
    return tuple(item["z_boundary"] for item in obrien_fleming_boundaries(looks, ALPHA))


def arm(index, y):
    centered = y - y.mean()
    return {"variation_index": index, "exposed_users": len(y), "converted_users": int(y.sum()),
            "value_sum": float(y.sum()), "value_sq_sum": float(y @ y),
            "value_centered_ss": float(centered @ centered)}


def moments(index, x, y, *, cuped=False):
    dx, dy = x - x.mean(), y - y.mean()
    base = {"variation_index": index, "n": len(y), "sum_y": float(y.sum()),
            "sum_y2": float(y @ y), "centered_syy": float(dy @ dy)}
    if cuped:
        return {**base, "sum_x": [float(x.sum())], "sum_xy": [float(x @ y)],
                "sum_xx": [[float(x @ x)]], "centered_sxy": [float(dx @ dy)],
                "centered_sxx": [[float(dx @ dx)]]}
    return {**base, "sum_x": float(x.sum()), "sum_xy": float(x @ y), "sum_x2": float(x @ x),
            "centered_sxy": float(dx @ dy), "centered_sxx": float(dx @ dx)}


def metric_type(scenario):
    return "binary" if scenario.distribution.startswith("bernoulli") else "ratio" if scenario.distribution == "ratio" else "continuous"


def policy_inputs(scenario):
    mean, sd = population(scenario.distribution)
    mwe = 0.2 * (mean if metric_type(scenario) in ("binary", "ratio") else sd)
    return {"metric_type": metric_type(scenario), "baseline_value": mean,
            "minimum_worthwhile_effect": mwe, "power": 0.8}


class SubjectRunner:
    def __init__(self):
        self.kernel = LegacyStatsKernelAdapter(load_stats_kernel_build())
        self.plan = AnalysisPlan(alpha=ALPHA)
        # Synthetic lineage is explicit and fixed; the actual build is resolved from Git/BUILD_INFO.
        self.lineage = StatsKernelInputLineage(
            protocol_revision_id="sha256:" + "0" * 64, metric_id="synthetic_metric",
            metric_version="1", metric_digest="sha256:" + "1" * 64,
            query_ids=("sha256:" + "2" * 64,), source_snapshot_ids=("synthetic_snapshot",),
        )

    def kernel_request(self, yc, yt):
        return StatsKernelRequest(plan=self.plan, lineage=self.lineage,
            aggregates=BinarySufficientStatistics(
                control=BinaryArmStatistics(intervention_id="control", conversions=int(yc.sum()), users=len(yc)),
                treatment=BinaryArmStatistics(intervention_id="treatment", conversions=int(yt.sum()), users=len(yt))))

    def read(self, scenario, data, look):
        nc, nt = scenario.sizes[look]
        yc, yt = data.control_y[:nc], data.treatment_y[:nt]
        xc, xt = data.control_x[:nc], data.treatment_x[:nt]
        if scenario.scope_reason[0] == "unsupported":
            raise ValueError("unsupported scenario must not be executed")
        truth = true_effect(scenario)
        if scenario.subject == "kernel":
            result = self.kernel.analyze(self.kernel_request(yc, yt))
            ci = result.estimate.uncertainty
            return {"status": "ok", "analysis": result.model_dump(mode="json"),
                    "events": {"type_i": result.diagnostics.is_significant,
                               "noncoverage": not ci.lower <= truth <= ci.upper}}
        if scenario.subject == "cuped":
            return self._cuped(yc, yt, xc, xt, truth)
        arms = (arm(0, yc), arm(1, yt))
        ratios = (moments(0, xc, yc), moments(1, xt, yt)) if metric_type(scenario) == "ratio" else None
        if scenario.subject == "ship":
            return self._ship(scenario, arms, ratios, look)
        effect, variance = self._effect_variance(scenario, arms, ratios)
        if scenario.subject == "msprt":
            if variance is None or variance <= 0:
                return {"status": "nonpositive_variance", "events": {"type_i": None, "noncoverage": None}}
            result = evaluate_always_valid(effect, variance, (0.2 * population(scenario.distribution)[1])**2, ALPHA)
            return {"status": "ok", "effect": effect, "always_valid": result,
                    "events": {"type_i": result["is_significant"],
                               "noncoverage": not result["ci_sequence_lower"] <= truth <= result["ci_sequence_upper"]}}
        analysis = self._analysis(scenario, arms, ratios)
        if analysis is None:
            return {"status": "analysis_unavailable", "events": {"type_i": None}}
        return {"status": "ok", "analysis": analysis,
                "events": {"type_i": abs(analysis["test_statistic"]) > boundaries(scenario.looks)[look]}}

    @staticmethod
    def _effect_variance(scenario, arms, ratios):
        control, treatment = arms
        nc, nt = control["exposed_users"], treatment["exposed_users"]
        if ratios is not None:
            result = compare_ratios(*ratios, ALPHA)
            return (result["effect"], result["variance"]) if result else (None, None)
        if metric_type(scenario) == "binary":
            pc, pt = control["converted_users"] / nc, treatment["converted_users"] / nt
            return pt - pc, pc * (1 - pc) / nc + pt * (1 - pt) / nt
        mc, sc = _continuous_moments(control)
        mt, st = _continuous_moments(treatment)
        if sc is None or st is None:
            return None, None
        variance = 1 / nc + 1 / nt if scenario.mode == "known" else sc**2 / nc + st**2 / nt
        return mt - mc, variance

    @staticmethod
    def _analysis(scenario, arms, ratios):
        if ratios is not None:
            result = compare_ratios(*ratios, ALPHA)
            return build_ratio_results_response(result, ALPHA).model_dump() if result else None
        control, treatment = arms
        if metric_type(scenario) == "binary":
            request = ResultsRequest(metric_type="binary", binary=ObservedResultsBinary(
                control_users=control["exposed_users"], control_conversions=control["converted_users"],
                treatment_users=treatment["exposed_users"], treatment_conversions=treatment["converted_users"], alpha=ALPHA))
        else:
            mc, sc = _continuous_moments(control)
            mt, st = _continuous_moments(treatment)
            if not sc or not st:
                return None
            request = ResultsRequest(metric_type="continuous", continuous=ObservedResultsContinuous(
                control_mean=mc, control_std=sc, control_n=control["exposed_users"],
                treatment_mean=mt, treatment_std=st, treatment_n=treatment["exposed_users"], alpha=ALPHA))
        return analyze_results(request).model_dump()

    @staticmethod
    def _cuped(yc, yt, xc, xt, truth):
        block = _build_cuped_block(metric_type="continuous", alpha=ALPHA, variants_count=2,
            exposed_total=len(yc) + len(yt), exposed_by_index={0: len(yc), 1: len(yt)},
            cuped_aggregates={"covariate_names": ["pre_period"],
                              "variations": [moments(0, xc, yc, cuped=True), moments(1, xt, yt, cuped=True)]})
        comparison = block["comparisons"][0] if block["comparisons"] else {}
        analysis = comparison.get("analysis")
        if comparison.get("status") != "ok" or not analysis:
            return {"status": "cuped_unavailable", "events": {"type_i": None, "noncoverage": None}}
        return {"status": "ok", "cuped": block, "analysis": analysis,
                "events": {"type_i": analysis["is_significant"],
                           "noncoverage": not analysis["ci_lower"] <= truth <= analysis["ci_upper"]}}

    def _ship(self, scenario, arms, ratios, look):
        mixture_variance = (0.2 * population(scenario.distribution)[1])**2
        if ratios is not None:
            comparison = _build_ratio_comparison(*ratios, ALPHA, mixture_variance)
        else:
            comparison = _build_comparison(metric_type=metric_type(scenario),
                baseline_value=population(scenario.distribution)[0], alpha=ALPHA,
                control=arms[0], treatment=arms[1], mixture_variance=mixture_variance)
        if scenario.mode.endswith("absent"):
            comparison["probability_treatment_beats_control"] = None
        fraction = (look + 1) / scenario.looks
        sequential = {"status": "fixed_horizon", "information_fraction": fraction}
        if scenario.mode.startswith("planned"):
            sequential["status"] = "active"
            if comparison.get("analysis"):
                comparison["sequential_significant"] = abs(comparison["analysis"]["test_statistic"]) > boundaries(scenario.looks)[look]
        elif scenario.mode.startswith("early_fixed"):
            sequential["information_fraction"] = fraction / 2
        live = {"experiment_id": "synthetic_calibration", "metric_type": metric_type(scenario),
                "exposures_total": sum(a["exposed_users"] for a in arms), "comparisons": [comparison],
                "sequential": sequential, "srm": {"is_srm": False}, "guardrail": {"metrics": []},
                "decision_policy_inputs": policy_inputs(scenario)}
        decision = synthesize_decision(live)
        status = "ok" if comparison.get("status") == "ok" and comparison.get("analysis") else "comparison_unavailable"
        # Missing mSPRT evidence at an early read is an explicit refusal, never a safe negative.
        if scenario.mode.startswith("early_fixed") and (comparison.get("always_valid") or {}).get("status") != "ok":
            status = "always_valid_unavailable"
        return {"status": status, "decision": decision, "live_stats": live,
                "events": {"false_ship": decision["verdict"] == "ship" if status == "ok" else None}}

    def trajectory(self, scenario, data):
        events, refusals = {}, Counter()
        blocked_reads = 0
        for look in range(scenario.looks):
            read = self.read(scenario, data, look)
            for guarantee, event in read["events"].items():
                events.setdefault(guarantee, []).append(event)
            if read["status"] != "ok":
                refusals[read["status"]] += 1
            if read.get("decision", {}).get("blockers"):
                blocked_reads += 1
        return {"events": events, "refusals": dict(refusals), "blocked_reads": blocked_reads}
