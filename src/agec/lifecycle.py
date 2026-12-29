"""AGEC lifecycle state machine and runtime monitoring (patent claims 6, 13, 14(l)).

States: INACTIVE, PENDING_VALIDATION, ACTIVE, EXECUTING, SUSPENDED, CANCELLED,
REAUTHORIZATION. An execution may run only while the AGEC is ACTIVE/EXECUTING.
While it runs, :meth:`AGECSession.monitor` re-checks TTL, intent change,
semantic context freshness and resource access, and moves the AGEC to
SUSPENDED, CANCELLED or REAUTHORIZATION automatically.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from .models import Context, ExecutionPath, Intent
from .resources import ResourceAccess

if TYPE_CHECKING:  # pragma: no cover
    from .client import AGEC
    from .decisions import GovernanceDecision


class AGECState(str, Enum):
    INACTIVE = "inactive"                    # 200
    PENDING_VALIDATION = "pending_validation"  # 201
    ACTIVE = "active"                        # 202
    EXECUTING = "executing"                  # 203
    SUSPENDED = "suspended"                  # 204
    CANCELLED = "cancelled"                  # 205
    REAUTHORIZATION = "reauthorization"      # 206


S = AGECState
TRANSITIONS: dict[AGECState, frozenset[AGECState]] = {
    S.INACTIVE: frozenset({S.PENDING_VALIDATION, S.CANCELLED}),
    S.PENDING_VALIDATION: frozenset({S.ACTIVE, S.SUSPENDED, S.CANCELLED, S.REAUTHORIZATION}),
    S.ACTIVE: frozenset({S.EXECUTING, S.SUSPENDED, S.CANCELLED, S.REAUTHORIZATION, S.INACTIVE}),
    S.EXECUTING: frozenset({S.ACTIVE, S.SUSPENDED, S.CANCELLED, S.REAUTHORIZATION}),
    S.SUSPENDED: frozenset({S.PENDING_VALIDATION, S.CANCELLED, S.REAUTHORIZATION}),
    S.REAUTHORIZATION: frozenset({S.PENDING_VALIDATION, S.CANCELLED}),
    S.CANCELLED: frozenset(),
}

_STATUS_TO_STATE = {
    "proceed": S.ACTIVE,
    "review": S.SUSPENDED,
    "suspend": S.SUSPENDED,
    "reauthorize": S.REAUTHORIZATION,
    "halt": S.CANCELLED,
}


class InvalidTransition(RuntimeError):
    """Raised when a lifecycle transition is not allowed."""


@dataclass
class AGECSession:
    """One authorized execution context with a lifecycle and a TTL."""

    agec: "AGEC"
    intent: Intent
    context: Context
    execution_path: ExecutionPath
    resources: list[ResourceAccess] | None = None
    ttl_seconds: float | None = 300.0
    clock: Callable[[], float] = time.monotonic
    state: AGECState = S.INACTIVE
    history: list[tuple[AGECState, AGECState, str]] = field(default_factory=list)
    decision: "GovernanceDecision | None" = None
    activated_at: float | None = None

    def transition(self, new: AGECState, reason: str = "") -> None:
        if new not in TRANSITIONS[self.state]:
            raise InvalidTransition(f"{self.state.value} -> {new.value} is not allowed")
        self.history.append((self.state, new, reason))
        agec_id = self.decision.agec_id if self.decision else "session"
        self.agec.audit_log.record(agec_id, "lifecycle.transition", reason,
                                   {"from": self.state.value, "to": new.value})
        self.state = new
        if new is S.ACTIVE:
            self.activated_at = self.clock()

    def validate(self) -> "GovernanceDecision":
        """Run AGEC validation and move to the state the decision implies."""
        self.transition(S.PENDING_VALIDATION, "validation requested")
        self.decision = self.agec.validate(self.intent, self.context, self.execution_path, resources=self.resources)
        self.transition(_STATUS_TO_STATE[self.decision.status], self.decision.reason)
        return self.decision

    def expired(self) -> bool:
        return (self.ttl_seconds is not None and self.activated_at is not None
                and self.clock() - self.activated_at > self.ttl_seconds)

    def can_execute(self) -> bool:
        return self.state in (S.ACTIVE, S.EXECUTING) and not self.expired()

    def begin(self) -> None:
        """Mark the start of execution; refuses unless the AGEC is valid."""
        self.monitor()
        if self.state is not S.ACTIVE:
            raise InvalidTransition(f"cannot execute in state {self.state.value}")
        self.transition(S.EXECUTING, "execution started")

    def end(self) -> None:
        if self.state is S.EXECUTING:
            self.transition(S.ACTIVE, "execution finished")

    def monitor(
        self,
        *,
        intent: Intent | None = None,
        context: Context | None = None,
        resources: list[ResourceAccess] | None = None,
    ) -> AGECState:
        """Re-check validity during execution (TTL, intent change, context, resources)."""
        if self.state not in (S.ACTIVE, S.EXECUTING):
            return self.state
        if self.expired():
            self.transition(S.SUSPENDED, "AGEC TTL expired")
            return self.state
        if intent is not None and (intent.type != self.intent.type or intent.source != self.intent.source):
            self.transition(S.REAUTHORIZATION, f"intent changed: {self.intent.type} -> {intent.type}")
            return self.state
        if resources is not None:
            status, _, reason = self.agec.validator.resource_policy.evaluate(self.intent.type, resources)
            if status != "proceed":
                self.transition(S.CANCELLED if status == "halt" else S.REAUTHORIZATION, reason)
                return self.state
        if context is not None:
            decision = self.agec.validator.check_semantic(self.intent, context, self.execution_path)
            if decision[0] != "proceed":
                self.transition(S.SUSPENDED, decision[2])
        return self.state
