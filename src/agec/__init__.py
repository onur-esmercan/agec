"""AGEC SDK.

AGEC is a pre-execution governance layer for AI agents. It validates
``Intent + Context + ExecutionPath`` immediately before tool execution.
"""

from .audit import AuditEvent, AuditLog
from .adapters import AGECExecutionBlocked, wrap_langgraph_node, wrap_openai_call, wrap_openai_tool
from .client import AGEC
from .decisions import GovernanceDecision
from .lifecycle import AGECSession, AGECState, InvalidTransition
from .models import Context, ExecutionPath, Intent
from .resources import ResourceAccess, ResourceGrant, ResourcePolicy
from .semantic import ContextEncoder, HashingEncoder, SemanticStateStore, cosine
from .validator import AGECValidator, validate

__version__ = "0.3.0"

__all__ = [
    "AGEC",
    "AGECSession",
    "AGECState",
    "ContextEncoder",
    "HashingEncoder",
    "InvalidTransition",
    "ResourceAccess",
    "ResourceGrant",
    "ResourcePolicy",
    "SemanticStateStore",
    "cosine",
    "AGECExecutionBlocked",
    "AGECValidator",
    "AuditEvent",
    "AuditLog",
    "Context",
    "ExecutionPath",
    "GovernanceDecision",
    "Intent",
    "validate",
    "wrap_langgraph_node",
    "wrap_openai_call",
    "wrap_openai_tool",
]
