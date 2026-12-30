"""Audit policy fixtures run the dependency-free Node gate, without registry I/O."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
NPM_ROOTS = ("app/frontend", "app/frontend/eslint-toolchain", "docs-site")
FIXTURE = Path(__file__).parent / "fixtures" / "npm_audit_gate.json"
DRIVER = """
import fs from 'node:fs';
import { evaluateAudit } from './scripts/npm_audit_gate.mjs';
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
try {
  const result = evaluateAudit({
    ...input,
    audit: input.rawAudit ?? JSON.stringify(input.audit),
    getVersions: name => {
      if (input.registryError) throw new Error('Registry unavailable');
      return JSON.stringify(input.publishedVersions[name]);
    },
  });
  console.log(JSON.stringify(result));
  process.exitCode = result.ok ? 0 : 1;
} catch (error) {
  console.log(JSON.stringify({ok: false, messages: [error.message]}));
  process.exitCode = 1;
}
"""


@pytest.fixture
def case():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def run_gate(case):
    result = subprocess.run(
        ["node", "--input-type=module", "-e", DRIVER],
        cwd=REPO,
        input=json.dumps(case),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert result.stdout, result.stderr
    payload = json.loads(result.stdout)
    assert result.returncode == (0 if payload["ok"] else 1)
    return payload["ok"], "\n".join(payload["messages"])


def advisory(case):
    return case["audit"]["vulnerabilities"]["picomatch"]["via"][0]


@pytest.mark.parametrize("root", NPM_ROOTS)
def test_ci_audits_each_npm_lock_after_prior_findings(root):
    workflow = yaml.safe_load((REPO / ".github/workflows/test.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["dependency-audit"]
    assert not job.get("continue-on-error")
    assert (REPO / root / "package-lock.json").is_file()
    checks = [step for step in job["steps"] if step.get("working-directory") == root]
    assert len(checks) == 1
    check = checks[0]
    executable, script, target = check["run"].split()
    assert (executable, target) == ("node", ".")
    assert (REPO / root / script).resolve() == REPO / "scripts/npm_audit_gate.mjs"
    assert check.get("if") == "${{ !cancelled() }}"
    assert not check.get("continue-on-error")


@pytest.mark.parametrize("root", ["app/frontend", "docs-site"])
def test_listed_advisory_and_inherited_findings_pass(case, root):
    case["root"] = root
    ok, output = run_gate(case)
    assert ok
    assert "GHSA-fc5q-39xc-vjpf" in output
    assert "2026-12-17" in output


@pytest.mark.parametrize("root", NPM_ROOTS)
def test_tracked_policy_blocks_the_withdrawn_advisory_if_reported_again(case, root):
    case["root"] = root
    case["exceptions"] = json.loads(
        (REPO / "scripts" / "npm_audit_exceptions.json").read_text(encoding="utf-8")
    )
    ok, output = run_gate(case)
    assert not ok
    assert "Unlisted high advisory: GHSA-fc5q-39xc-vjpf" in output
    assert case["exceptions"] == []


@pytest.mark.parametrize("severity", ["high", "critical"])
def test_removing_exception_blocks_high_and_critical(case, severity):
    case["exceptions"] = []
    advisory(case)["severity"] = severity
    ok, output = run_gate(case)
    assert not ok
    assert "Unlisted" in output


def test_exception_does_not_hide_another_advisory_in_same_package(case):
    second = dict(
        advisory(case), url="https://github.com/advisories/GHSA-aaaa-bbbb-cccc"
    )
    case["audit"]["vulnerabilities"]["picomatch"]["via"].append(second)
    ok, output = run_gate(case)
    assert not ok
    assert "GHSA-aaaa-bbbb-cccc" in output


def test_exception_is_scoped_to_root(case):
    case["root"] = "other/root"
    assert not run_gate(case)[0]


@pytest.mark.parametrize("day, expected", [("2026-12-17", True), ("2026-12-18", False)])
def test_expiry_uses_utc_calendar_date_inclusively(case, day, expected):
    case["today"] = day
    ok, output = run_gate(case)
    assert ok is expected
    if not expected:
        assert "Expired" in output


def test_stale_exception_fails_even_when_audit_is_clean(case):
    case["audit"]["vulnerabilities"] = {}
    case["audit"]["metadata"]["vulnerabilities"] = dict.fromkeys(
        case["audit"]["metadata"]["vulnerabilities"], 0
    )
    ok, output = run_gate(case)
    assert not ok
    assert "Stale" in output


def test_clean_audit_without_exception_passes(case):
    case["exceptions"] = []
    case["audit"]["vulnerabilities"] = {}
    case["audit"]["metadata"]["vulnerabilities"] = dict.fromkeys(
        case["audit"]["metadata"]["vulnerabilities"], 0
    )
    assert run_gate(case)[0]


@pytest.mark.parametrize("version", ["4.0.8", "5.0.0", "4.0.8-rc.1"])
def test_published_version_outside_advisory_range_fails(case, version):
    case["publishedVersions"]["picomatch"].append(version)
    ok, output = run_gate(case)
    assert not ok
    assert "Published" in output
    assert version in output


def test_any_unaffected_published_version_invalidates_exception(case):
    advisory(case)["range"] = ">=3.0.0 <=4.0.7"
    ok, output = run_gate(case)
    assert not ok
    assert "2.3.2" in output


def test_universal_range_reports_expiry_as_the_limit(case):
    advisory(case)["range"] = "*"
    case["publishedVersions"]["picomatch"].extend(["5.0.0", "6.0.0-beta.1"])
    ok, output = run_gate(case)
    assert ok
    assert "every version" in output
    assert "expiry" in output


def test_disjoint_ranges_use_union(case):
    advisory(case)["range"] = "<=2.3.2 || >=4.0.0 <4.0.8"
    assert run_gate(case)[0]


@pytest.mark.parametrize("severity", ["info", "low", "moderate"])
def test_lower_severities_are_reported_without_blocking(case, severity):
    case["exceptions"] = []
    advisory(case)["severity"] = severity
    for finding in case["audit"]["vulnerabilities"].values():
        finding["severity"] = severity
    case["audit"]["metadata"]["vulnerabilities"]["high"] = 0
    case["audit"]["metadata"]["vulnerabilities"][severity] = 2
    ok, output = run_gate(case)
    assert ok
    assert severity in output


@pytest.mark.parametrize("raw", ["not json", "{}", '{"error":{"code":"E403"}}'])
def test_malformed_audit_fails_closed(case, raw):
    case["rawAudit"] = raw
    assert not run_gate(case)[0]


def test_inclusive_hyphen_range_covers_both_ends(case):
    advisory(case)["range"] = "0.0.3 - 4.0.7"
    case["publishedVersions"]["picomatch"] = ["0.0.3", "4.0.0", "4.0.7"]
    assert run_gate(case)[0]


def test_version_above_hyphen_range_invalidates_exception(case):
    advisory(case)["range"] = "0.0.3 - 4.0.7"
    case["publishedVersions"]["picomatch"] = ["0.0.3", "4.0.7", "4.0.8"]
    ok, output = run_gate(case)
    assert not ok
    assert "4.0.8" in output


@pytest.mark.parametrize(
    "range_", ["", "nonsense", "<=04.0.7", "<4.0.8 ||", "^4.0.0", "1.2 - 2", "1.0.0 - "]
)
def test_malformed_or_unsupported_ranges_fail_closed(case, range_):
    advisory(case)["range"] = range_
    ok, output = run_gate(case)
    assert not ok
    assert "range" in output.lower()


def test_incomplete_audit_counts_fail_closed(case):
    case["audit"]["metadata"]["vulnerabilities"]["total"] = 0
    assert not run_gate(case)[0]


def test_unresolved_transitive_advisory_fails_closed(case):
    case["audit"]["vulnerabilities"]["vite"]["via"] = ["missing"]
    assert not run_gate(case)[0]


def test_cyclic_meta_dependencies_still_resolve_to_concrete_advisory(case):
    case["audit"]["vulnerabilities"]["picomatch"]["via"].append("vite")
    assert run_gate(case)[0]


def test_dependency_chain_without_any_concrete_advisory_fails_closed(case):
    case["audit"]["vulnerabilities"]["picomatch"]["via"] = ["vite"]
    assert not run_gate(case)[0]


def test_prereleases_inside_vulnerable_interval_are_not_patches(case):
    case["publishedVersions"]["picomatch"].extend(
        ["4.0.7-rc.2", "4.0.7-rc.10", "4.0.7+build.8"]
    )
    assert run_gate(case)[0]


@pytest.mark.parametrize("versions", [[], {}, ["invalid"], ["04.0.8"], ["4.0.8-01"]])
def test_malformed_registry_versions_fail_closed(case, versions):
    case["publishedVersions"]["picomatch"] = versions
    assert not run_gate(case)[0]


def test_registry_failure_fails_closed(case):
    case["registryError"] = True
    assert not run_gate(case)[0]


@pytest.mark.parametrize(
    "field, value",
    [("expires", "2026-02-30"), ("decisionDate", "2027-01-01"), ("justification", "")],
)
def test_invalid_exception_fails_closed(case, field, value):
    case["exceptions"][0][field] = value
    assert not run_gate(case)[0]


def test_duplicate_exception_fails_closed(case):
    case["exceptions"].append(case["exceptions"][0].copy())
    assert not run_gate(case)[0]


def test_exception_does_not_allow_another_package_with_same_advisory(case):
    case["exceptions"][0]["package"] = "another-package"
    assert not run_gate(case)[0]
