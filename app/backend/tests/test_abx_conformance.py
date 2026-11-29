from __future__ import annotations

import hashlib
import importlib
import json
import tomllib
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

import pytest

from app.backend.app.evidence.abx import verify_bundle

REPO_ROOT = Path(__file__).resolve().parents[3]
SPEC_PATH = REPO_ROOT / "docs" / "specs" / "trialmark-abx-0.1.md"
CORPUS_ROOT = REPO_ROOT / "conformance" / "abx" / "0.1"
CORPUS_PATH = CORPUS_ROOT / "corpus.json"


def _load_verifier_cli() -> ModuleType:
    return importlib.import_module("app.backend.app.evidence.verifier_cli")


def _load_corpus() -> dict[str, Any]:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def test_abx_v0_1_publishes_spec_and_standalone_entry_point() -> None:
    spec = SPEC_PATH.read_text(encoding="utf-8")
    assert spec.startswith("# Trialmark ABX 0.1")
    assert "`0.1.0`" in spec
    assert "conformance/abx/0.1/corpus.json" in spec

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["scripts"]["trialmark-verify"] == (
        "app.backend.app.evidence.verifier_cli:main"
    )
    assert callable(_load_verifier_cli().main)


def test_resealed_design_mismatch_keeps_base_verdict() -> None:
    result = verify_bundle(CORPUS_ROOT / "additional/design-mismatch.tmk")
    assert result["valid"], result["errors"]
    assert result["errors"] == []
    check = result["additional_checks"]["design_conformance"]
    assert check["status"] == "fail"
    assert check["reason"] == "unsupported_design"
    assert [finding["code"] for finding in check["findings"]] == ["DESIGN_STOPPING_UNSUPPORTED"]


@pytest.mark.parametrize("name,status", [
    ("replay-control", "pass"), ("replay-edited", "fail"),
    ("replay-loose-tolerances", "fail"), ("replay-ambiguous", "not_applicable"),
])
def test_resealed_replay_vectors(name: str, status: str) -> None:
    result = verify_bundle(CORPUS_ROOT / "additional" / f"{name}.tmk")
    assert result["valid"], result["errors"]
    assert result["errors"] == []
    assert result["additional_checks"]["statistical_replay"]["status"] == status
    assert result["verdicts"]["statistical_validity"] == "not_asserted"


def test_abx_v0_1_archive_conformance_corpus(
    capsys: pytest.CaptureFixture[str],
) -> None:
    corpus = _load_corpus()
    assert set(corpus) == {"abx_version", "cases", "schema_version"}
    assert corpus["schema_version"] == 1
    assert corpus["abx_version"] == "0.1.0"

    cases = corpus["cases"]
    assert isinstance(cases, list)
    assert cases
    assert len({case["id"] for case in cases}) == len(cases)
    assert {case["valid"] for case in cases} == {False, True}

    verifier_cli = _load_verifier_cli()
    for case in cases:
        assert set(case) == {
            "archive",
            "expected_error_codes",
            "expected_exit_code",
            "id",
            "sha256",
            "valid",
        }
        relative = PurePosixPath(case["archive"])
        assert not relative.is_absolute()
        assert ".." not in relative.parts
        archive_path = CORPUS_ROOT.joinpath(*relative.parts)
        assert archive_path.is_file(), case["id"]
        assert "sha256:" + hashlib.sha256(archive_path.read_bytes()).hexdigest() == case["sha256"]

        expected_codes = case["expected_error_codes"]
        assert expected_codes == sorted(set(expected_codes))
        result = verify_bundle(archive_path)
        actual_codes = sorted({error["code"] for error in result["errors"]})
        assert result["valid"] is case["valid"], case["id"]
        assert actual_codes == expected_codes, case["id"]
        design = result["additional_checks"]["design_conformance"]
        if not case["valid"]:
            assert design == {
                "status": "not_checked", "reason": "base_verification_failed", "findings": [],
            }
        elif case["id"] == "valid-asos":
            assert design == {
                "status": "not_applicable", "reason": "method_profile_missing", "findings": [],
            }

        exit_code = verifier_cli.main([str(archive_path)])
        emitted = json.loads(capsys.readouterr().out)
        assert emitted == result, case["id"]
        assert exit_code == case["expected_exit_code"], case["id"]
