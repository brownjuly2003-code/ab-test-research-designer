"""Standard error and Welch–Satterthwaite degrees of freedom for two independent means."""

from math import inf, sqrt


def welch_standard_error_df(
    control_variance: float, control_n: int, treatment_variance: float, treatment_n: int,
) -> tuple[float, float]:
    """Combine the variances of the two mean estimators, expressed in common scaled units."""
    variance = control_variance + treatment_variance
    if variance == 0:
        return 0.0, inf
    inverse_df = sum(
        (term / variance) ** 2 / (n - 1)
        for term, n in ((control_variance, control_n), (treatment_variance, treatment_n)) if n > 1
    )
    return sqrt(variance), 1 / inverse_df if inverse_df else inf
