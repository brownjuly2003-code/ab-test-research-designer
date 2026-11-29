"""Upper-tail regression values for the survival functions ratified with `2b05d443`.

References were computed with mpmath at 50 digits and are pinned to 20 significant
digits. The chi-square references also cover the 5% threshold.
``math.isclose`` keeps ``abs_tol`` at zero: an absolute floor would accept 0.0
for every reference below it.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest

from app.backend.app.stats.binary import standard_normal_sf
from app.backend.app.stats.srm import chi_square_sf
from app.backend.app.stats.student_t import t_sf


@pytest.mark.parametrize(
    ("function", "arguments", "reference", "rel_tol"),
    [
        pytest.param(
            standard_normal_sf,
            (1.959963984540054,),
            0.025000000000000010876,
            1e-10,
            id="normal-1.96",
        ),
        pytest.param(
            standard_normal_sf,
            (8.3,),
            5.2055697448902540246e-17,
            1e-10,
            id="normal-8.3",
        ),
        pytest.param(
            standard_normal_sf, (10.0,), 7.619853024160526066e-24, 1e-10, id="normal-10"
        ),
        pytest.param(
            standard_normal_sf,
            (20.0,),
            2.7536241186062336951e-89,
            1e-10,
            id="normal-20",
        ),
        pytest.param(
            standard_normal_sf,
            (37.5,),
            4.6053530095819548438e-308,
            1e-10,
            id="normal-37.5",
        ),
        pytest.param(t_sf, (2.0, 10), 0.036694017385370182809, 1e-6, id="t-2-df10"),
        pytest.param(t_sf, (10.0, 10), 7.9477658779820597717e-7, 1e-8, id="t-10-df10"),
        pytest.param(t_sf, (30.0, 30), 3.1258958153044439765e-24, 1e-8, id="t-30-df30"),
        pytest.param(t_sf, (5.0, 100), 1.2250867067519002115e-6, 1e-7, id="t-5-df100"),
        pytest.param(
            t_sf, (1000.0, 3), 1.1026538212882963483e-9, 1e-11, id="t-1000-df3"
        ),
        pytest.param(
            chi_square_sf,
            (3.841458820694124, 1),
            0.050000000000000057435,
            2e-15,
            id="chi2-3.84-df1",
        ),
        pytest.param(
            chi_square_sf, (4.0, 3), 0.26146412994911062220, 3e-15, id="chi2-4-df3"
        ),
        pytest.param(
            chi_square_sf, (7.81472790325118, 3), 0.049999999999999997826,
            3e-15, id="chi2-7.81-df3",
        ),
        pytest.param(
            chi_square_sf,
            (200.0, 3),
            4.2185411071920423377e-43,
            1e-11,
            id="chi2-200-df3",
        ),
        pytest.param(
            chi_square_sf,
            (500.0, 10),
            4.4147360999137312769e-101,
            1e-11,
            id="chi2-500-df10",
        ),
        pytest.param(
            chi_square_sf,
            (1000.0, 100),
            2.3060767380353980174e-148,
            1e-11,
            id="chi2-1000-df100",
        ),
    ],
)
def test_survival_function_matches_its_mpmath_tail_reference(
    function: Callable[..., float],
    arguments: tuple[float, ...],
    reference: float,
    rel_tol: float,
) -> None:
    assert math.isclose(function(*arguments), reference, rel_tol=rel_tol, abs_tol=0.0)
