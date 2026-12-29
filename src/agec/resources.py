"""Resource access parameters (patent element 34, claims 2(iv), 4, 14(i)).

An intent is allowed to touch only the resources, actions and scopes declared
for it. Anything else is blocked before execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase


@dataclass(slots=True, frozen=True)
class ResourceAccess:
    """One resource the next execution will access."""

    resource: str          # e.g. "crm.customers"
    action: str            # e.g. "read", "write", "delete", "send"
    scope: str = "*"       # e.g. "tenant:acme", "segment:vip"

    def key(self) -> str:
        return f"{self.resource}|{self.action}|{self.scope}"


@dataclass(slots=True)
class ResourceGrant:
    """A permission: resource pattern, allowed actions and scope pattern."""

    resource: str
    actions: frozenset[str]
    scope: str = "*"

    def allows(self, access: ResourceAccess) -> bool:
        return (
            fnmatchcase(access.resource, self.resource)
            and (access.action in self.actions or "*" in self.actions)
            and fnmatchcase(access.scope, self.scope)
        )


@dataclass
class ResourcePolicy:
    """Grants per intent type."""

    grants: dict[str, list[ResourceGrant]] = field(default_factory=dict)

    def allow(self, intent_type: str, resource: str, actions: list[str] | str, scope: str = "*") -> "ResourcePolicy":
        acts = frozenset([actions] if isinstance(actions, str) else actions)
        self.grants.setdefault(intent_type, []).append(ResourceGrant(resource, acts, scope))
        return self

    def evaluate(self, intent_type: str, accesses: list[ResourceAccess] | None) -> tuple[str, float | None, str]:
        """Return ``(status, score, reason)`` for the resource access stage."""
        if not accesses:
            return "proceed", None, "No resource access declared."
        grants = self.grants.get(intent_type)
        if grants is None:
            return "reauthorize", 0.0, f"No resource grants for intent '{intent_type}'."
        denied = [a for a in accesses if not any(g.allows(a) for g in grants)]
        if denied:
            first = denied[0]
            return "halt", 1.0 - len(denied) / len(accesses), (
                f"Resource access not permitted: {first.action} {first.resource} ({first.scope})."
            )
        return "proceed", 1.0, "Resource access validated."
