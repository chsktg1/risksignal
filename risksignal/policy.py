"""Versioned policy / guardrail configuration."""
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PolicyConfig:
    """Guardrail thresholds and signal weights.

    Bands:
      score < approve_below               -> approve
      approve_below <= score < block_at   -> review
      score >= block_at                   -> block
    Changing approve_below / block_at changes bands without changing scores,
    which is exactly the guardrail behaviour a risk platform needs.
    """
    version: str = "v1"
    approve_below: float = 30.0
    block_at: float = 70.0
    weights: dict = field(default_factory=lambda: {
        "new_payee": 15.0,
        "device_change": 15.0,
        "unusual_hour": 10.0,
    })

    def band_for(self, score: float) -> str:
        if score >= self.block_at:
            return "block"
        if score >= self.approve_below:
            return "review"
        return "approve"
