"""AGEC SDK client."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from .audit import AuditLog
from .decisions import GovernanceDecision
from .models import Context, ExecutionPath, Intent
from .lifecycle import AGECSession
from .path import ApprovedPathRegistry
from .resources import ResourceAccess, ResourcePolicy
from .semantic import DEFAULT_THRESHOLD, ContextEncoder, SemanticStateStore
from .validator import AGECValidator

F = TypeVar("F", bound=Callable[..., Any])


class AGEC:
    """Pre-execution governance client.

    AGEC is not an agent framework. It validates intent, context, and the
    planned execution path immediately before tool execution.
    """

    def __init__(
        self,
        *,
        approved_paths: dict[str, list[str]] | None = None,
        audit_log: AuditLog | None = None,
        minimum_intent_confidence: float = 0.70,
        semantic_store: SemanticStateStore | None = None,
        encoder: ContextEncoder | None = None,
        similarity_threshold: float = DEFAULT_THRESHOLD,
        require_reference: bool = False,
        learn: bool = True,
        resource_policy: ResourcePolicy | None = None,
    ) -> None:
        self.audit_log = audit_log or AuditLog()
        self.validator = AGECValidator(
            path_registry=ApprovedPathRegistry(approved_paths),
            audit_log=self.audit_log,
            minimum_intent_confidence=minimum_intent_confidence,
            semantic_store=semantic_store,
            encoder=encoder,
            similarity_threshold=similarity_threshold,
            require_reference=require_reference,
            learn=learn,
            resource_policy=resource_policy,
        )

    @property
    def resource_policy(self) -> ResourcePolicy:
        return self.validator.resource_policy

    def register_path(self, path_id: str, steps: list[str]) -> str:
        """Register an approved execution path; returns its SHA-256 digest."""
        return self.validator.path_registry.register(path_id, steps)

    def session(
        self,
        intent: Intent,
        context: Context,
        execution_path: ExecutionPath,
        *,
        resources: list[ResourceAccess] | None = None,
        ttl_seconds: float | None = 300.0,
        **kwargs: Any,
    ) -> AGECSession:
        """Create an AGEC lifecycle session (validate, begin, monitor, end)."""
        return AGECSession(self, intent, context, execution_path, resources=resources,
                           ttl_seconds=ttl_seconds, **kwargs)

    def validate(
        self,
        intent: Intent,
        context: Context,
        execution_path: ExecutionPath,
        *,
        resources: list[ResourceAccess] | None = None,
    ) -> GovernanceDecision:
        """Validate ``Intent + Context + ExecutionPath`` (and resources) before execution."""
        return self.validator.validate(intent, context, execution_path, resources=resources)

    def wrap_callable(
        self,
        func: F,
        *,
        intent: Intent,
        context: Context,
        execution_path: ExecutionPath,
    ) -> Callable[..., Any]:
        """Return a small OpenAI Agents/LangGraph-friendly guarded callable."""

        def guarded(*args: Any, **kwargs: Any) -> Any:
            decision = self.validate(intent, context, execution_path)
            if decision.status != "proceed":
                raise PermissionError(decision.reason)
            return func(*args, **kwargs)

        return guarded

__all__ = ["AGEC"]
