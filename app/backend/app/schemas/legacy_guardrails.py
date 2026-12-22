from typing import Any


def migrate_named_guardrails(payload: dict[str, Any]) -> dict[str, Any]:
    """Apply the historical design migration without changing the input payload."""
    metrics = payload.get("metrics")
    if not isinstance(metrics, dict):
        return payload
    guardrails = metrics.get("guardrail_metrics")
    if not isinstance(guardrails, list) or "payment_error_rate" not in guardrails:
        return payload
    migrated = [
        {"name": "Payment error rate", "metric_type": "binary", "baseline_rate": 2.4}
        if item == "payment_error_rate" else item
        for item in guardrails
    ]
    return {**payload, "metrics": {**metrics, "guardrail_metrics": migrated}}
