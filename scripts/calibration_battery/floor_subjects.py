"""R2-02 production bindings and descriptive direction/event diagnostics.

Live fixed_horizon: services/live_stats/primary.py::_build_sequential_block.
Binary: _binary_comparison -> results_service.analyze_results ->
results/binary.py::_analyze_binary (pooled z, unrounded p significance).
Continuous: _continuous_comparison -> analyze_results ->
results/continuous.py::_analyze_continuous -> _continuous_t_response (Welch t).
Ratio: _build_ratio_comparison -> stats.ratio.compare_ratios ->
results/ratio.py::build_ratio_results_response (returned significance).
These are the exact numerical paths used live; policy/Bayesian views do not
filter rejections. SubjectRunner._analysis supplies the same live aggregates.
"""

from collections import Counter

from .subjects import SubjectRunner, arm, metric_type, moments


class FloorSubjectRunner(SubjectRunner):
    def read(self, scenario, data, look):
        if scenario.subject == "fixed_horizon":
            nc, nt = scenario.sizes[look]
            yc, yt = data.control_y[:nc], data.treatment_y[:nt]
            arms = (arm(0, yc), arm(1, yt))
            ratios = (
                (
                    moments(0, data.control_x[:nc], yc),
                    moments(1, data.treatment_x[:nt], yt),
                )
                if metric_type(scenario) == "ratio"
                else None
            )
            analysis = self._analysis(scenario, arms, ratios)
            result = {
                "status": "ok" if analysis else "analysis_unavailable",
                "analysis": analysis,
                "events": {"type_i": analysis["is_significant"] if analysis else None},
            }
        else:
            result = super().read(scenario, data, look)
        if metric_type(scenario) == "binary":
            nc, nt = scenario.sizes[look]
            successes = int(data.control_y[:nc].sum() + data.treatment_y[:nt].sum())
            if successes in (0, nc + nt):
                # Retain the production response, but its degenerate zero-variance
                # false flag is unknown evidence under the R2-02 refusal contract.
                result["status"] = "nonpositive_variance"
                result["events"] = dict.fromkeys(result["events"])
        if "noncoverage" in result["events"]:
            result["events"]["noncoverage_at_zero"] = result["events"].pop(
                "noncoverage"
            )
        return result

    def trajectory(self, scenario, data):
        events, signs, refusals, actual_events = {}, {}, Counter(), Counter()
        for look, (nc, nt) in enumerate(scenario.sizes):
            read = self.read(scenario, data, look)
            effect = (
                read.get(
                    "effect", (read.get("analysis") or {}).get("test_statistic", 0)
                )
                or 0
            )
            for guarantee, event in read["events"].items():
                events.setdefault(guarantee, []).append(event)
                signs.setdefault(guarantee, []).append(
                    1
                    if event is True and effect > 0
                    else -1
                    if event is True and effect < 0
                    else 0
                )
            if read["status"] != "ok":
                refusals[read["status"]] += 1
            if scenario.distribution.startswith("bernoulli"):
                for name, y, n in (
                    ("control", data.control_y, nc),
                    ("treatment", data.treatment_y, nt),
                ):
                    successes = int(y[:n].sum())
                    actual_events[f"look{look + 1}/{name}/successes"] += successes
                    actual_events[f"look{look + 1}/{name}/failures"] += n - successes
        directional = {}
        for guarantee, values in signs.items():
            positive, negative = 1 in values, -1 in values
            directional[guarantee] = {
                "positive_trajectories": int(positive),
                "negative_trajectories": int(negative),
                "both_trajectories": int(positive and negative),
                "positive_reads": values.count(1),
                "negative_reads": values.count(-1),
            }
        return {
            "events": events,
            "refusals": dict(refusals),
            "blocked_reads": 0,
            "directional": directional,
            "actual_events": dict(actual_events),
        }
