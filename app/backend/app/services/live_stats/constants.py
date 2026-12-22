"""Shared constants for live Bayesian probability estimates."""

from app.backend.app.constants import (
    DECISION_SHIP_PROBABILITY,
    DECISION_STRONG_LOSS_PROBABILITY,
    DECISION_STRONG_PROBABILITY,
)

_BAYESIAN_SIMULATIONS = 10000
_BAYESIAN_SEED = 42
# Continuous P(treatment > control) is a Monte-Carlo estimate. With 10k draws its
# standard error is sqrt(p(1-p)/N) <= sqrt(0.25/10000) = 0.005, so anything past
# the third decimal is normally omitted. Keep the draw fraction near decision
# boundaries and endpoints. Binary comparisons use the deterministic beta posterior.
_BAYESIAN_PROBABILITY_DECIMALS = 3

# Compare at the reporting precision, including the loss cutoff.
_PROBABILITY_BOUNDARIES = frozenset(
    round(cutoff, _BAYESIAN_PROBABILITY_DECIMALS)
    for cutoff in (
        0.0, 1.0, DECISION_SHIP_PROBABILITY,
        DECISION_STRONG_PROBABILITY, DECISION_STRONG_LOSS_PROBABILITY,
    )
)
