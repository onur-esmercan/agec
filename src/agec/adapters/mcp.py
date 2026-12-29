"""MCP adapter: expose AGEC as MCP-callable tool functions.

This module does not start an MCP server. It returns plain callables (JSON in,
JSON out) that can be registered as tools in any MCP server implementation,
so an agent can ask AGEC for a pre-execution decision.

Ported from the June 2026 prototype and updated for the v0.3 API
(semantic context text/vector and resource access parameters).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..client import AGEC
from ..models import Context, ExecutionPath, Intent
from ..resources import ResourceAccess


def create_mcp_tools(agec: AGEC) -> dict[str, Callable[..., dict[str, Any]]]:
    """Return ``{"agec.validate_action": fn, "agec.verify_audit": fn}``."""

    def validate_action(
        *,
        intent: dict[str, Any],
        execution_path: list[str] | dict[str, Any],
        context: dict[str, Any] | None = None,
        resources: list[dict[str, Any]] | None = None,
        approved_path_id: str | None = None,
    ) -> dict[str, Any]:
        ctx = context or {}
        if isinstance(execution_path, dict):
            steps = execution_path.get("steps", [])
            path_id = execution_path.get("approved_path_id", approved_path_id)
        else:
            steps, path_id = execution_path, approved_path_id
        decision = agec.validate(
            Intent(type=str(intent.get("type", "")), source=str(intent.get("source", "")),
                   confidence=float(intent.get("confidence", 0.0))),
            Context(facts=dict(ctx.get("facts", {})), text=ctx.get("text"),
                    context_vector=ctx.get("context_vector")),
            ExecutionPath(steps=[str(s) for s in steps], approved_path_id=path_id),
            resources=[ResourceAccess(**r) for r in resources] if resources else None,
        )
        return decision.to_dict()

    def verify_audit() -> dict[str, Any]:
        ok, bad = agec.audit_log.verify()
        return {"ok": ok, "first_bad_index": bad}

    return {"agec.validate_action": validate_action, "agec.verify_audit": verify_audit}
