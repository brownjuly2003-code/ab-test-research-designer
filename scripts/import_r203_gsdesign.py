"""Import the R2-03 gsDesign export and the Jennison-Turnbull reprint tables.

Standalone (no project imports). Inputs are produced outside the repository:

* ``<input>/``: the output directory of ``Rscript --vanilla scripts/export_r203_gsdesign.R``
  plus ``exporter.sha256`` (``shasum -a 256`` of the exporter that ran);
* ``--jt-pdf``: the authors' reprint *From Group Sequential to Adaptive Designs*
  (Jennison and Turnbull, 16 December 2009), whose text layer holds Table 2 (p.42)
  and Table 4 (p.44). Needs ``pypdf``.

Writes two fixtures under ``app/backend/tests/fixtures/statistical_oracle/``:
``gsdesign_obf.json`` (resolution-80 reference values with resolution-64
convergence values) and ``jennison_turnbull_classical.json`` (printed tables).

Usage: python scripts/import_r203_gsdesign.py --input .tmp/r203-gsdesign --jt-pdf <pdf>
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import NormalDist
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "app/backend/tests/fixtures/statistical_oracle"
EXPORTER = ROOT / "scripts/export_r203_gsdesign.R"
REMOTE_SHA = "d15fcff2e16f252f4b4e3963c89120abe1fc5cb6"
JT_SHA256 = "be31aa690260f3378ef341a9c2866ff30f1823a57b0d0bb132bd43bc0418d862"
JT_URL = "https://people.bath.ac.uk/mascj/papers/crc_book_chapter.pdf"
REFERENCE_R = "80"
CONVERGENCE_R = "64"
Z_BOUNDARY_TOLERANCE = 5.2e-5
CSV_FILES = (
    "ld_obf_looks.csv",
    "ld_obf_inflation.csv",
    "classical_obf_constants.csv",
    "classical_obf_inflation.csv",
)
JT_KS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 20)
ALPHAS = (0.01, 0.05, 0.10)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _by_resolution(
    rows: list[dict[str, str]], key: tuple[str, ...]
) -> dict[tuple[str, ...], dict[str, dict[str, str]]]:
    grouped: dict[tuple[str, ...], dict[str, dict[str, str]]] = defaultdict(dict)
    for row in rows:
        grouped[tuple(row[name] for name in key)][row["resolution"]] = row
    return grouped


def _num(text: str) -> float:
    value = float(text)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"non-finite reference value {text!r}")
    return value


def _check_session(input_dir: Path) -> dict[str, str]:
    lines = (input_dir / "session.txt").read_text(encoding="utf-8").splitlines()
    expected = {
        0: "R 4.6.2",
        1: "gsDesign 4.0.0",
        2: f"gsDesign RemoteSha {REMOTE_SHA}",
        4: "quadrature jt",
        5: "BOUND_TOL 1e-10",
        6: "ROOT_TOL 1e-14",
    }
    for index, value in expected.items():
        if lines[index] != value:
            raise SystemExit(
                f"session.txt line {index + 1}: {lines[index]!r}, expected {value!r}"
            )
    if not lines[3].startswith("gsDesign Built "):
        raise SystemExit(f"session.txt line 4: {lines[3]!r}")
    return {
        "gsDesign_built": lines[3].removeprefix("gsDesign Built "),
        "platform": next(
            (
                line.removeprefix("Running under: ")
                for line in lines
                if line.startswith("Running under: ")
            ),
            "unknown",
        ),
    }


def _gsdesign_fixture(input_dir: Path) -> dict[str, Any]:
    session = _check_session(input_dir)
    exporter_digest = _sha256(EXPORTER)
    ran_digest = (input_dir / "exporter.sha256").read_text(encoding="utf-8").split()[0]
    if ran_digest != exporter_digest:
        raise SystemExit(
            f"exporter that ran ({ran_digest}) differs from {EXPORTER.name} ({exporter_digest})"
        )

    looks = _by_resolution(
        _rows(input_dir / "ld_obf_looks.csv"), ("alpha_total", "K", "look")
    )
    looks_out = []
    normal = NormalDist()
    prefix_tolerance = 0.0
    for (alpha, k, look), res in sorted(
        looks.items(),
        key=lambda item: (float(item[0][0]), int(item[0][1]), int(item[0][2])),
    ):
        ref, conv = res[REFERENCE_R], res[CONVERGENCE_R]
        if ref["gsbound_error"] != "0":
            raise SystemExit(
                f"gsBound error {ref['gsbound_error']} at alpha={alpha}, K={k}, look={look}"
            )
        # Each marginal boundary strip can change the prefix crossing probability
        # by at most 2 * epsilon * its largest normal density. Use only the R export.
        if int(look) == 1:
            prefix_tolerance = 2e-8
        z = _num(ref["z_upper"])
        prefix_tolerance += 2 * Z_BOUNDARY_TOLERANCE * normal.pdf(max(z - Z_BOUNDARY_TOLERANCE, 0.0))
        looks_out.append(
            {
                "alpha": _num(alpha),
                "K": int(k),
                "look": int(look),
                "t": _num(ref["t"]),
                "target_cumulative": _num(ref["target_cumulative"]),
                "target_increment_per_side": _num(ref["target_increment_per_side"]),
                "z": z,
                "rounded_prefix_tolerance": prefix_tolerance,
                "z_r64": _num(conv["z_upper"]),
                "null_increment": _num(ref["null_upper_increment"])
                + _num(ref["null_lower_increment"]),
                "null_cumulative": _num(ref["null_cumulative"]),
                "nominal_p": _num(ref["nominal_p"]),
            }
        )

    sizing = _by_resolution(
        _rows(input_dir / "ld_obf_inflation.csv"), ("alpha_total", "power", "K")
    )
    inflation_out = [
        {
            "alpha": _num(alpha),
            "power": _num(power),
            "K": int(k),
            "inflation": _num(res[REFERENCE_R]["inflation"]),
            "inflation_r64": _num(res[CONVERGENCE_R]["inflation"]),
            "power_residual": _num(res[REFERENCE_R]["power_residual"]),
            "gsdesign_default_tol_inflation": (
                None
                if res[REFERENCE_R]["gsdesign_default_tol_inflation"] == "NA"
                else _num(res[REFERENCE_R]["gsdesign_default_tol_inflation"])
            ),
        }
        for (alpha, power, k), res in sorted(
            sizing.items(), key=lambda item: tuple(map(float, item[0]))
        )
    ]

    constants = _by_resolution(
        _rows(input_dir / "classical_obf_constants.csv"), ("alpha_total", "K")
    )
    classical_sizing = _by_resolution(
        _rows(input_dir / "classical_obf_inflation.csv"), ("alpha_total", "power", "K")
    )
    classical_out = [
        {
            "alpha": _num(alpha),
            "K": int(k),
            "C_B": _num(res[REFERENCE_R]["C_B"]),
            "C_B_r64": _num(res[CONVERGENCE_R]["C_B"]),
            "R_B": {
                power: _num(
                    classical_sizing[(alpha, power_text, k)][REFERENCE_R]["R_B"]
                )
                for power, power_text in (
                    ("0.8", "0.80000000000000004"),
                    ("0.9", "0.90000000000000002"),
                )
            },
            "R_B_r64": {
                power: _num(
                    classical_sizing[(alpha, power_text, k)][CONVERGENCE_R]["R_B"]
                )
                for power, power_text in (
                    ("0.8", "0.80000000000000004"),
                    ("0.9", "0.90000000000000002"),
                )
            },
        }
        for (alpha, k), res in sorted(
            constants.items(), key=lambda item: (float(item[0][0]), int(item[0][1]))
        )
    ]

    def max_gap(pairs: list[tuple[float, float]]) -> float:
        return max(abs(a - b) for a, b in pairs)

    return {
        "case": "gsdesign_obf",
        "design": (
            "Two-sided symmetric Lan-DeMets O'Brien-Fleming design matching production: t_i=i/K, "
            "|Z_i|>b_i, total spending A(t)=2*Phi(-z_(1-alpha/2)/sqrt(t)) split equally between tails; "
            "inflation = I_max/n_fix for the target directional (upper) first-exit power, theta=1, "
            "n_fix=(z_(1-alpha/2)+z_power)^2. Classical O'Brien-Fleming b_i=C_B*sqrt(K/i) kept for G2."
        ),
        "producer": {
            "R": "4.6.2",
            "gsDesign": "4.0.0",
            "gsDesign_remote_sha": REMOTE_SHA,
            "gsDesign_built": session["gsDesign_built"],
            "quadrature": "jt",
            "bound_tol": 1e-10,
            "root_tol": 1e-14,
            "reference_resolution": int(REFERENCE_R),
            "convergence_resolution": int(CONVERGENCE_R),
            "exporter": "scripts/export_r203_gsdesign.R",
            "exporter_sha256": exporter_digest,
            "command": "Rscript --vanilla scripts/export_r203_gsdesign.R <dir> (OMP/BLAS threads=1)",
            "run": f"owner's iMac ({session['platform']}, x86_64), single process, 2026-11-20, 176 s",
            "csv_sha256": {name: _sha256(input_dir / name) for name in CSV_FILES},
            "session_sha256": _sha256(input_dir / "session.txt"),
        },
        "convergence_r64_vs_r80": {
            "z_max_abs": max_gap([(row["z"], row["z_r64"]) for row in looks_out]),
            "inflation_max_abs": max_gap(
                [(row["inflation"], row["inflation_r64"]) for row in inflation_out]
            ),
            "C_B_max_abs": max_gap(
                [(row["C_B"], row["C_B_r64"]) for row in classical_out]
            ),
            "R_B_max_abs": max_gap(
                [
                    (row["R_B"][p], row["R_B_r64"][p])
                    for row in classical_out
                    for p in ("0.8", "0.9")
                ]
            ),
        },
        "tolerances": {
            "exact": {"absolute": 0.0, "relative": 0.0},
            "z_boundary": {
                "absolute": Z_BOUNDARY_TOLERANCE,
                "relative": 0.0,
                "rationale": "four-decimal display half-unit 5e-5 plus 2e-6 numerical reserve (spec §3)",
            },
            "z_unrounded": {
                "absolute": 5e-7,
                "relative": 0.0,
                "rationale": ">2.5x the largest r64-r80 boundary change (1.96e-7); r80 is gsDesign's maximum resolution",
            },
            "info_fraction": {
                "absolute": 5.0001e-5,
                "relative": 0.0,
                "rationale": "four-decimal display (spec §3)",
            },
            "probability": {
                "absolute": 5.1e-7,
                "relative": 0.0,
                "rationale": "six-decimal display half-unit plus 1e-8 integration allowance (spec §3)",
            },
            "inflation": {
                "absolute": 5e-8,
                "relative": 0.0,
                "rationale": "r80 reference error <=0.85*|r64-r80| (r32/r64/r80 gaps converge at order "
                "3.6-4) <=2.1e-8 under the 2.5e-8 admission bound, plus production's 2e-8 "
                "SciPy envelope; the independent SciPy check keeps 2e-8",
            },
            "z_convergence": {
                "absolute": 1e-6,
                "relative": 0.0,
                "rationale": "spec §3 bound on reference-resolution differences, here r64 vs r80",
            },
            "inflation_convergence": {
                "absolute": 2.5e-8,
                "relative": 0.0,
                "rationale": "admission bound behind the inflation tolerance; spec §3 asked "
                "for 1e-8, unattainable at gsDesign's largest r=80 (1.94e-8)",
            },
            "crossing_vs_target": {
                "absolute": 1e-8,
                "relative": 0.0,
                "rationale": "spec §3 reference convergence for crossing probabilities",
            },
            "power_residual": {
                "absolute": 1e-10,
                "relative": 0.0,
                "rationale": "root solve to 1e-14 on the information ratio",
            },
            "design_spending": {
                "absolute": 1e-12,
                "relative": 0.0,
                "rationale": "relative gap between exported and analytic Lan-DeMets spending "
                "(R pnorm vs SciPy)",
            },
        },
        "looks": looks_out,
        "inflation": inflation_out,
        "classical": classical_out,
    }


def _parse_rows(text: str, columns: int) -> dict[int, list[str]]:
    # Printed decimal strings are kept as printed (three decimals).
    pattern = re.compile(r"^(\d+)" + r" (\d\.\d{3})" * columns + r"$")
    rows = {}
    for line in text.splitlines():
        match = pattern.match(line.strip())
        if match:
            rows[int(match.group(1))] = list(match.groups()[1:])
    if tuple(rows) != JT_KS:
        raise SystemExit(f"unexpected table rows {tuple(rows)}")
    return rows


def _jt_fixture(pdf: Path) -> dict[str, Any]:
    from pypdf import PdfReader

    digest = _sha256(pdf)
    if digest != JT_SHA256:
        raise SystemExit(f"reprint digest {digest} differs from {JT_SHA256}")
    reader = PdfReader(str(pdf))
    table_c = reader.pages[41].extract_text()
    table_r = reader.pages[43].extract_text()
    if (
        "Table 2: Constants CB(K, α)" not in table_c
        or "Table 4: Constants RB(K, α, β)" not in table_r
    ):
        raise SystemExit("reprint pages 42/44 do not hold Tables 2/4")
    c_rows = _parse_rows(table_c, 3)
    r_rows = _parse_rows(table_r, 6)
    return {
        "case": "jennison_turnbull_classical",
        "source": {
            "citation": "Jennison C., Turnbull B.W. From Group Sequential to Adaptive Designs. Authors' manuscript, 16 December 2009.",
            "url": JT_URL,
            "sha256": digest,
            "pages": len(reader.pages),
            "status": (
                "Authors' reprint of book Tables 2.1-2.4 (Group Sequential Methods with Applications to Clinical "
                "Trials, 2000), per its pp.5-6; the printed first-edition pages were not inspected."
            ),
            "transcription": "Text layer of the born-digital PDF, extracted with pypdf by scripts/import_r203_gsdesign.py.",
        },
        "design": "Classical O'Brien-Fleming two-sided tests, K equally sized groups, boundaries C_B*sqrt(K/k).",
        "alphas": list(ALPHAS),
        "C_B": {
            "table": "Table 2",
            "page": 42,
            "rows": {str(k): v for k, v in c_rows.items()},
        },
        "R_B": {
            "table": "Table 4",
            "page": 44,
            "header_as_printed": "RP (K, α, β)",
            "columns": [{"power": p, "alpha": a} for p in (0.8, 0.9) for a in ALPHAS],
            "rows": {str(k): v for k, v in r_rows.items()},
        },
        "tolerances": {
            "exact": {"absolute": 0.0, "relative": 0.0},
            "printed_3dp": {
                "absolute": 5.01e-4,
                "relative": 0.0,
                "rationale": "half-unit of the printed third decimal plus 1e-6 for the r80 reference",
            },
            "classical_convergence": {
                "absolute": 1e-6,
                "relative": 0.0,
                "rationale": "r64 vs r80 classical constants, far below the printed half-unit",
            },
        },
    }


def _write(path: Path, data: dict[str, Any]) -> None:
    # One JSON object per line for the long row lists keeps diffs per look.
    rows = {
        key: data[key] for key in ("looks", "inflation", "classical") if key in data
    }
    head = json.dumps(
        {key: value for key, value in data.items() if key not in rows},
        indent=2,
        ensure_ascii=False,
    )
    parts = [head[:-2]]
    for key, items in rows.items():
        body = ",\n".join(
            "    " + json.dumps(item, ensure_ascii=False, separators=(", ", ": "))
            for item in items
        )
        parts.append(f',\n  "{key}": [\n{body}\n  ]')
    path.write_bytes(("".join(parts) + "\n}\n").encode("utf-8"))
    print(f"wrote {path.relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--jt-pdf", type=Path, required=True)
    args = parser.parse_args()
    gs = _gsdesign_fixture(args.input)
    gs["importer_sha256"] = _sha256(Path(__file__))
    jt = _jt_fixture(args.jt_pdf)
    jt["importer_sha256"] = gs["importer_sha256"]
    _write(FIXTURES / "gsdesign_obf.json", gs)
    _write(FIXTURES / "jennison_turnbull_classical.json", jt)


if __name__ == "__main__":
    main()
