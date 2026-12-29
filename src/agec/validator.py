"""Deterministic AGEC validator.

Four validation stages (patent claim 4), evaluated before any tool runs:

1. intent      - declared purpose and confidence
2. context     - required facts and the semantic state (context_vector vs.
                 approved contexts, cosine similarity >= threshold)
3. path        - SHA-256 binding of the planned tool sequence to an approved path
4. resource    - resource access parameters allowed for the intent

The strictest stage outcome wins. A blocked decision means the tool call is
never queued (adapters raise before calling it).
"""

from __future__ import annotations

import hashlib
import json
import uuid

from .audit import AuditLog
from .context import validate_context
from .decisions import GovernanceDecision
from .models import Context, ExecutionPath, Intent
from .path import ApprovedPathRegistry
from .resources import ResourceAccess, ResourcePolicy
from .semantic import (
    DEFAULT_DRIFT_FLOOR,
    DEFAULT_THRESHOLD,
    ContextEncoder,
    SemanticStateStore,
    evaluate_semantic,
)

_PRECEDENCE = {
    "proceed": 0,
    "review": 1,
    "reauthorize": 2,
    "suspend": 3,
    "halt": 4,
}
_STAGES = ("intent", "context", "semantic", "path", "resource")


def _vector_digest(vector: list[float] | None) -> str | None:
    if vector is None:
        return None
    raw = ",".join(f"{v:.6f}" for v in vector)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


class AGECValidator:
    """Validates intent, context, semantic state, execution path and resources."""

    def __init__(
        self,
        *,
        path_registry: ApprovedPathRegistry | None = None,
        audit_log: AuditLog | None = None,
        minimum_intent_confidence: float = 0.70,
        semantic_store: SemanticStateStore | None = None,
        encoder: ContextEncoder | None = None,
        similarity_threshold: float = DEFAULT_THRESHOLD,
        drift_floor: float = DEFAULT_DRIFT_FLOOR,
        require_reference: bool = False,
        learn: bool = True,
        resource_policy: ResourcePolicy | None = None,
    ) -> None:
        self.path_registry = path_registry or ApprovedPathRegistry()
        self.audit_log = audit_log or AuditLog()
        self.minimum_intent_confidence = minimum_intent_confidence
        self.semantic_store = semantic_store
        self.encoder = encoder
        self.similarity_threshold = similarity_threshold
        self.drift_floor = drift_floor
        self.require_reference = require_reference
        self.learn = learn
        self.resource_policy = resource_policy or ResourcePolicy()

    # -- semantic helpers ---------------------------------------------------
    def context_vector(self, context: Context) -> list[float] | None:
        if context.context_vector is not None:
            return list(context.context_vector)
        if context.text and self.encoder is not None:
            return self.encoder.encode(context.text)
        return None

    def check_semantic(self, intent: Intent, context: Context, execution_path: ExecutionPath) -> tuple[str, float | None, str]:
        store = self.semantic_store
        if store is None and (context.context_vector is not None or (context.text and self.encoder)):
            store = self.semantic_store = SemanticStateStore()
        return evaluate_semantic(
            store, intent.type, execution_path.approved_path_id, self.context_vector(context),
            threshold=self.similarity_threshold, drift_floor=self.drift_floor,
            require_reference=self.require_reference,
        )

    # -- main entry ---------------------------------------------------------
    def validate(
        self,
        intent: Intent,
        context: Context,
        execution_path: ExecutionPath,
        *,
        resources: list[ResourceAccess] | None = None,
    ) -> GovernanceDecision:
        """Run the AGEC decision table."""
        agec_id = f"agec_{uuid.uuid4().hex[:12]}"

        intent_status, intent_score, intent_reason = self._validate_intent(intent)
        context_status, context_score, context_reason = validate_context(context)
        semantic_status, semantic_score, semantic_reason = self.check_semantic(intent, context, execution_path)
        path_status, path_score, path_reason = self.path_registry.evaluate(execution_path)
        resource_status, resource_score, resource_reason = self.resource_policy.evaluate(intent.type, resources)

        results = {
            "intent": intent_status, "context": context_status, "semantic": semantic_status,
            "path": path_status, "resource": resource_status,
        }
        status = max(results.values(), key=lambda item: _PRECEDENCE[item])
        legacy = max([intent_status, context_status, path_status], key=lambda item: _PRECEDENCE[item])
        if _PRECEDENCE[status] > _PRECEDENCE[legacy]:
            reason = semantic_reason if semantic_status == status else resource_reason
        else:
            reason = self._reason_for(status, intent_reason, context_reason, path_reason)
        failed_stage = None if status == "proceed" else next(s for s in _STAGES if results[s] == status)

        vector = self.context_vector(context)
        p_hash = execution_path.deterministic_hash()
        resource_keys = sorted(a.key() for a in resources) if resources else []
        decision_hash = hashlib.sha256(json.dumps({
            "intent": [intent.type, intent.source, round(intent.confidence, 6)],
            "context_hash": context.deterministic_hash(),
            "vector": _vector_digest(vector),
            "path_id": execution_path.approved_path_id,
            "path_hash": p_hash,
            "resources": resource_keys,
            "status": status,
            "failed_stage": failed_stage,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

        if status == "proceed" and vector is not None and self.learn and self.semantic_store is not None:
            self.semantic_store.add(intent.type, execution_path.approved_path_id, vector)

        audit_id = self.audit_log.record(
            agec_id,
            f"validation.{status}",
            reason,
            {
                "intent": intent.type,
                "intent_source": intent.source,
                "approved_path_id": execution_path.approved_path_id,
                "path_hash": p_hash,
                "context_hash": context.deterministic_hash(),
                "semantic": {"similarity": None if semantic_score is None else round(semantic_score, 4),
                             "vector_digest": _vector_digest(vector)},
                "resources": resource_keys,
                "failed_stage": failed_stage,
                "decision_hash": decision_hash,
                "scores": {
                    "intent": intent_score,
                    "context": context_score,
                    "path": path_score,
                },
            },
        )

        return GovernanceDecision(
            agec_id=agec_id,
            status=status,  # type: ignore[arg-type]
            intent_score=round(intent_score, 2),
            context_score=round(context_score, 2),
            path_score=round(path_score, 2),
            reason=reason,
            audit_id=audit_id,
            semantic_score=None if semantic_score is None else round(semantic_score, 4),
            resource_score=None if resource_score is None else round(resource_score, 2),
            failed_stage=failed_stage,
            path_hash=p_hash,
            decision_hash=decision_hash,
        )

    def _validate_intent(self, intent: Intent) -> tuple[str, float, str]:
        if not intent.type or not intent.source:
            return "halt", 0.0, "Intent is invalid."
        if intent.confidence < 0.0 or intent.confidence > 1.0:
            return "halt", 0.0, "Intent confidence must be between 0.0 and 1.0."
        if intent.confidence < self.minimum_intent_confidence:
            return "review", intent.confidence, "Intent is ambiguous."
        return "proceed", intent.confidence, "Intent validated."

    def _reason_for(
        self,
        status: str,
        intent_reason: str,
        context_reason: str,
        path_reason: str,
    ) -> str:
        if status == "proceed":
            return "Intent, context and execution path validated."
        if status == "review":
            return context_reason if context_reason != "Context validated." else intent_reason
        if status in {"reauthorize", "halt"} and path_reason != "Execution path validated.":
            return path_reason
        if status == "suspend":
            return context_reason
        return intent_reason


def validate(
    intent: Intent,
    context: Context,
    execution_path: ExecutionPath,
    *,
    resources: list[ResourceAccess] | None = None,
) -> GovernanceDecision:
    """Convenience function for one-off validation."""
    return AGECValidator().validate(intent, context, execution_path, resources=resources)
