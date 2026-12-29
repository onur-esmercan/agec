"""Decision objects returned by AGEC validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

DecisionStatus = Literal["proceed", "review", "suspend", "halt", "reauthorize"]


@dataclass(slots=True)
class GovernanceDecision:
    """Structured pre-execution governance decision."""

    agec_id: str
    status: DecisionStatus
    intent_score: float
    context_score: float
    path_score: float
    reason: str
    audit_id: str
    # v0.3: four-stage validation details (patent claim 4)
    semantic_score: float | None = None
    resource_score: float | None = None
    failed_stage: str | None = None      # "intent" | "semantic" | "path" | "resource" | None
    path_hash: str | None = None
    decision_hash: str | None = None     # SHA-256 of inputs + outcome; identical inputs -> identical hash

    def to_dict(self) -> dict[str, object]:
        """Return the decision as a JSON-serializable dictionary."""
        return asdict(self)
