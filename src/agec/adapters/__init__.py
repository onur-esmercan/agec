"""Optional framework adapters for AGEC.

Adapters keep AGEC outside the agent framework itself. They validate the
planned execution immediately before a framework/tool callable runs.
"""

from .base import AGECExecutionBlocked, require_proceed
from .langgraph import wrap_langgraph_node
from .mcp import create_mcp_tools
from .openai import wrap_openai_call, wrap_openai_tool

__all__ = [
    "AGECExecutionBlocked",
    "create_mcp_tools",
    "require_proceed",
    "wrap_langgraph_node",
    "wrap_openai_call",
    "wrap_openai_tool",
]
