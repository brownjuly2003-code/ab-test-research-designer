"""First-error characterization of `runs._validate_reference_closure`.

Each single case starts from a real run that passes the closure, breaks one check and
pins the exact message the closure raises first. The cases are listed in check order;
a combined case applies several of them and expects the message of the earliest one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from types import SimpleNamespace
from typing import Any

import pytest

from app.backend.app.evidence._common import canonical_json_bytes, load_ijson_object
from app.backend.app.evidence.decision_statement import DECISION_RECORD_SCHEMA_ID
from app.backend.app.evidence.decisions import (
    record_finding_state,
    record_human_decision,
)
from app.backend.app.evidence.runs import (
    CompletedEvidenceRun,
    EvidenceRunArtifact,
    _artifact_documents,
    _validate_reference_closure,
    create_evidence_run_artifact,
)
from app.backend.tests.evidence_run_fixtures import completed_asos_run
from app.backend.tests.test_persisted_workbench_routes import (
    _blocked_asos_run,
    _MemoryEvidenceRunStore,
)

_PRINCIPAL = SimpleNamespace(actor_ref="owner_01", role="benchmark_reviewer")
_OTHER_DIGEST = "sha256:" + "0" * 64
_EARLIER = "2000-01-01T00:00:00Z"
_ASOS_QUERY_ID = (
    "sha256:74b991b1885b5a5949bbcb62c3f3b530ab01ec67d4372123243f2c2b6c7c89b1"
)


@lru_cache(maxsize=1)
def _baselines() -> dict[str, CompletedEvidenceRun]:
    """One real run per closure branch.

    `analysis` is the root ASOS run, `decision` its decision child, `preflight` a
    blocked run with an open finding and a method profile, and `remediate` and
    `override` the two finding-state children of `preflight`.
    """
    store = _MemoryEvidenceRunStore()
    analysis = completed_asos_run()
    preflight = _blocked_asos_run()
    assert store.create(analysis)
    assert store.create(preflight)
    finding_id = next(
        load_ijson_object(artifact.payload)["finding_id"]
        for artifact in preflight.artifacts
        if artifact.role == "finding"
    )
    return {
        "analysis": analysis,
        "decision": record_human_decision(
            analysis.run_id,
            _PRINCIPAL,
            "ship",
            "The characterization baseline approves the ASOS estimates.",
            out_store=store,
        ),
        "preflight": preflight,
        "remediate": record_finding_state(
            preflight.run_id,
            finding_id,
            _PRINCIPAL,
            "remediate",
            out_store=store,
        ),
        "override": record_finding_state(
            preflight.run_id,
            finding_id,
            _PRINCIPAL,
            "override",
            reason="The characterization baseline accepts this limitation.",
            out_store=store,
        ),
    }


@dataclass
class _Closure:
    """Mutable copies of the closure's inputs; `run` is the run document itself."""

    artifacts: list[EvidenceRunArtifact]
    documents: dict[str, dict[str, Any]]
    run: dict[str, Any]
    protocol_revision_id: str

    def document(self, role: str) -> dict[str, Any]:
        path = next(
            artifact.path for artifact in self.artifacts if artifact.role == role
        )
        return self.documents[path]

    def transition(self) -> dict[str, Any]:
        return self.run["extensions"]["trialmark.finding-state"]

    def validate(self) -> None:
        _validate_reference_closure(
            tuple(self.artifacts),
            self.documents,
            self.run,
            protocol_revision_id=self.protocol_revision_id,
        )


def _closure(baseline: str) -> _Closure:
    run = _baselines()[baseline]
    documents = _artifact_documents(run.artifacts)
    run_path = next(
        artifact.path for artifact in run.artifacts if artifact.role == "run"
    )
    return _Closure(
        list(run.artifacts),
        documents,
        documents[run_path],
        run.protocol_revision_id,
    )


def _second_metric_reuses_the_first_id(closure: _Closure) -> None:
    first, second = [
        closure.documents[artifact.path]
        for artifact in closure.artifacts
        if artifact.role == "metric"
    ][:2]
    second["metric_id"] = first["metric_id"]


def _second_method_profile(closure: _Closure) -> None:
    method = next(
        artifact for artifact in closure.artifacts if artifact.role == "method"
    )
    second = method.model_copy(update={"path": "methods/profile-2.json"})
    closure.artifacts.append(second)
    closure.documents[second.path] = dict(closure.documents[method.path])


def _plain_decision_without_citation(closure: _Closure) -> None:
    """Replace the Statement by a plain record, which skips the subject check, and
    drop the record's parent-bundle citation."""
    index, statement = next(
        (index, artifact)
        for index, artifact in enumerate(closure.artifacts)
        if artifact.role == "decision"
    )
    record = closure.documents.pop(statement.path)
    plain = create_evidence_run_artifact(
        path="decision/decision.json",
        role="decision",
        media_type="application/json",
        schema_id=DECISION_RECORD_SCHEMA_ID,
        payload=canonical_json_bytes(record),
    )
    del record["cites_bundle_id"]
    closure.artifacts[index] = plain
    closure.documents[plain.path] = record


def _update_transitions(closure: _Closure, **values: Any) -> None:
    """Change the run's transition and its finding's copy alike, so the binding
    check still passes and the change reaches a later check."""
    closure.transition().update(values)
    closure.document("finding")["extensions"]["trialmark.finding-state"].update(values)


_Mutation = Callable[[_Closure], object]

# (id, baseline, mutation, first message), in the closure's check order.
_SINGLE_CHECKS: list[tuple[str, str, _Mutation, str]] = [
    (
        "protocol-count",
        "analysis",
        lambda c: c.artifacts.remove(
            next(artifact for artifact in c.artifacts if artifact.role == "protocol")
        ),
        "completed runs require exactly one protocol artifact",
    ),
    (
        "method-count",
        "preflight",
        _second_method_profile,
        "completed runs allow at most one method profile artifact",
    ),
    (
        "source-id-missing",
        "analysis",
        lambda c: c.document("source").pop("source_snapshot_id"),
        "source artifact has no source_snapshot_id",
    ),
    (
        "metric-id-duplicate",
        "analysis",
        _second_metric_reuses_the_first_id,
        "duplicate metric artifact ID: metric_asos_1",
    ),
    (
        "finding-id-missing",
        "preflight",
        lambda c: c.document("finding").pop("finding_id"),
        "finding artifact has no finding_id",
    ),
    (
        "estimate-id-missing",
        "analysis",
        lambda c: c.document("estimate").pop("estimate_id"),
        "estimate artifact has no estimate_id",
    ),
    (
        "decision-id-missing",
        "decision",
        lambda c: c.document("decision").pop("decision_id"),
        "decision artifact has no decision_id",
    ),
    (
        "run-source-ids",
        "analysis",
        lambda c: c.run.update(source_snapshot_ids=[]),
        "run source_snapshot_ids do not match the persisted artifacts",
    ),
    (
        "run-metric-ids",
        "analysis",
        lambda c: c.run["metric_ids"].pop(),
        "run metric_ids do not match the persisted artifacts",
    ),
    (
        "run-finding-ids",
        "analysis",
        lambda c: c.run["finding_ids"].append("finding_unknown"),
        "run finding_ids do not match the persisted artifacts",
    ),
    (
        "run-estimate-ids",
        "analysis",
        lambda c: c.run.update(estimate_ids=[]),
        "run estimate_ids do not match the persisted artifacts",
    ),
    (
        "run-decision-id",
        "analysis",
        lambda c: c.run.update(decision_id="decision_unknown"),
        "run decision_id does not match the persisted artifacts",
    ),
    (
        "statement-subject",
        "decision",
        lambda c: c.document("decision").update(cites_bundle_id=_OTHER_DIGEST),
        "decision statement subject does not match its parent bundle citation",
    ),
    (
        "self-parent",
        "decision",
        lambda c: c.run.update(parent_run_id=c.run["run_id"]),
        "child run cannot name itself as its parent",
    ),
    (
        "decision-with-transition",
        "decision",
        lambda c: c.run["extensions"].update({"trialmark.finding-state": {}}),
        "decision child run cannot also change finding state",
    ),
    (
        "decision-without-citation",
        "decision",
        _plain_decision_without_citation,
        "decision child run requires one decision citing its parent bundle",
    ),
    (
        "parent-without-transition",
        "analysis",
        lambda c: c.run.update(parent_run_id="run_parent"),
        "finding-state child run requires a parent bundle transition",
    ),
    (
        "transition-fields",
        "remediate",
        lambda c: c.transition().pop("role"),
        "finding-state transition fields are invalid",
    ),
    (
        "transition-finding",
        "remediate",
        lambda c: c.transition().update(finding_id="finding_unknown"),
        "finding-state transition references an unknown finding",
    ),
    (
        "transition-binding",
        "remediate",
        lambda c: c.transition().update(actor_ref="owner_02"),
        "finding-state transition is not bound to its finding",
    ),
    (
        "transition-finding-time",
        "remediate",
        lambda c: c.document("finding").update(produced_at=_EARLIER),
        "finding-state transition time does not match its finding",
    ),
    (
        "transition-run-time",
        "remediate",
        lambda c: c.run.update(completed_at=_EARLIER),
        "finding-state transition time does not match its run",
    ),
    (
        "transition-bundle",
        "remediate",
        lambda c: _update_transitions(c, cites_bundle_id="sha256:not-a-digest"),
        "finding-state transition has an invalid parent bundle",
    ),
    (
        "transition-principal",
        "remediate",
        lambda c: _update_transitions(c, actor_ref=""),
        "finding-state transition principal is invalid",
    ),
    (
        "remediation-state",
        "remediate",
        lambda c: c.document("finding").update(state="open"),
        "remediation must resolve the target finding",
    ),
    (
        "override-binding",
        "override",
        lambda c: c.document("finding")["override"].update(actor_ref="owner_02"),
        "override transition does not match its finding",
    ),
    (
        "transition-action",
        "remediate",
        lambda c: _update_transitions(c, action="reopen"),
        "finding-state transition action is invalid",
    ),
    (
        "citation-without-parent",
        "decision",
        lambda c: c.run.pop("parent_run_id"),
        "child-run state cites a parent without a parent run",
    ),
    (
        "transition-without-parent",
        "remediate",
        lambda c: c.run.pop("parent_run_id"),
        "child-run state cites a parent without a parent run",
    ),
    (
        "query-duplicate",
        "analysis",
        lambda c: c.run["queries"].append(dict(c.run["queries"][0])),
        f"duplicate run query ID: {_ASOS_QUERY_ID}",
    ),
    (
        "query-artifact",
        "analysis",
        lambda c: c.run["queries"][0].update(statement_path="queries/missing.sql"),
        "run query artifact is missing: queries/missing.sql",
    ),
    (
        "query-digest",
        "analysis",
        lambda c: c.run["queries"][0].update(statement_digest=_OTHER_DIGEST),
        "run query digest does not match its exact payload",
    ),
    (
        "query-source",
        "analysis",
        lambda c: c.run["queries"][0].update(source_snapshot_id="source_unknown"),
        "run query references an unknown source snapshot",
    ),
    (
        "query-set",
        "analysis",
        lambda c: c.run.update(queries=[]),
        "persisted query artifacts do not match the run queries",
    ),
    (
        "method-profile",
        "preflight",
        lambda c: c.document("method").update(method_version="method_other_v9"),
        "method profile does not match the frozen protocol and run build",
    ),
    (
        "estimate-run",
        "analysis",
        lambda c: c.document("estimate").update(run_id="run_other"),
        "estimate references a different run",
    ),
    (
        "estimate-protocol",
        "analysis",
        lambda c: c.document("estimate")["lineage"].update(
            protocol_revision_id=_OTHER_DIGEST
        ),
        "estimate references a different protocol revision",
    ),
    (
        "estimate-metric",
        "analysis",
        lambda c: c.document("estimate")["lineage"]["metric"].update(
            metric_digest=_OTHER_DIGEST
        ),
        "estimate metric lineage is not persisted",
    ),
    (
        "estimate-queries",
        "analysis",
        lambda c: c.document("estimate")["lineage"]["query_ids"].append(
            "query_unknown"
        ),
        "estimate query lineage is not persisted",
    ),
    (
        "estimate-sources",
        "analysis",
        lambda c: c.document("estimate")["lineage"]["source_snapshot_ids"].append(
            "source_unknown"
        ),
        "estimate source lineage is not persisted",
    ),
    (
        "estimate-runner",
        "analysis",
        lambda c: c.document("estimate")["lineage"]["runner"].update(
            analyzer_version="analyzer_other"
        ),
        "estimate runner lineage does not match the run",
    ),
    (
        "finding-run",
        "preflight",
        lambda c: c.document("finding").update(run_id="run_other"),
        "finding references a different run",
    ),
    (
        "finding-evidence",
        "preflight",
        lambda c: c.document("finding")["evidence"][0].update(
            artifact_digest=_OTHER_DIGEST
        ),
        "finding evidence artifact is not persisted",
    ),
    (
        "decision-run",
        "decision",
        lambda c: c.document("decision").update(run_id="run_other"),
        "decision references a different run or protocol",
    ),
    (
        "decision-estimates",
        "decision",
        lambda c: c.document("decision")["evidence"]["estimate_ids"].append(
            "estimate_unknown"
        ),
        "decision estimate evidence is not persisted",
    ),
    (
        "decision-findings",
        "decision",
        lambda c: c.document("decision")["evidence"]["finding_ids"].append(
            "finding_unknown"
        ),
        "decision finding evidence is not persisted",
    ),
]

_CHECKS_BY_ID = {case[0]: case for case in _SINGLE_CHECKS}

# (baseline, single-case ids): each combination spans check groups.
_COMBINED_CHECKS: list[tuple[str, tuple[str, ...]]] = [
    ("analysis", ("estimate-sources", "metric-id-duplicate", "protocol-count")),
    (
        "analysis",
        (
            "estimate-run",
            "query-digest",
            "parent-without-transition",
            "run-decision-id",
        ),
    ),
    ("analysis", ("estimate-runner", "query-set", "run-estimate-ids")),
    ("decision", ("decision-findings", "citation-without-parent", "statement-subject")),
    ("preflight", ("finding-evidence", "method-profile", "query-duplicate")),
    ("preflight", ("finding-run", "method-profile")),
    (
        "remediate",
        (
            "finding-evidence",
            "query-artifact",
            "transition-run-time",
            "transition-finding-time",
        ),
    ),
]


def _raised_message(closure: _Closure) -> str:
    with pytest.raises(ValueError) as raised:
        closure.validate()
    assert type(raised.value) is ValueError
    return str(raised.value)


@pytest.mark.parametrize(
    "baseline", ["analysis", "decision", "preflight", "remediate", "override"]
)
def test_reference_closure_accepts_each_baseline_run(baseline: str) -> None:
    _closure(baseline).validate()


@pytest.mark.parametrize(
    ("baseline", "mutate", "message"),
    [pytest.param(*case[1:], id=case[0]) for case in _SINGLE_CHECKS],
)
def test_reference_closure_raises_each_check_with_its_exact_message(
    baseline: str,
    mutate: _Mutation,
    message: str,
) -> None:
    closure = _closure(baseline)
    mutate(closure)

    assert _raised_message(closure) == message


@pytest.mark.parametrize(
    ("baseline", "case_ids"),
    [
        pytest.param(baseline, case_ids, id="+".join(case_ids))
        for baseline, case_ids in _COMBINED_CHECKS
    ],
)
def test_reference_closure_raises_the_earliest_of_several_failed_checks(
    baseline: str,
    case_ids: tuple[str, ...],
) -> None:
    closure = _closure(baseline)
    for case_id in case_ids:
        _CHECKS_BY_ID[case_id][2](closure)
    earliest = min(case_ids, key=list(_CHECKS_BY_ID).index)

    assert _raised_message(closure) == _CHECKS_BY_ID[earliest][3]
