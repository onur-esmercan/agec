"""Audit logging for AGEC governance decisions.

Records every validation proceed/deny event with a timestamp and
structured metadata. Events can be persisted to and loaded from
JSON files for replay and compliance auditing.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class AuditEvent:
    """A single governance decision recorded by AGEC.

    Attributes:
        agec_id: UUID of the AGEC context that produced this event.
        event_type: Dot-separated event type, e.g. ``validation.proceed``.
        message: Human-readable description of the outcome.
        metadata: Arbitrary structured data attached to the event.
        timestamp: ISO-8601 UTC timestamp of when the event was recorded.
    """

    audit_id: str
    agec_id: str
    event_type: str
    message: str
    metadata: dict[str, Any]
    timestamp: str
    # v0.3 hash chain (patent claim 17 audit record + tamper evidence):
    # event_hash = SHA-256 of this event (without event_hash) including prev_hash.
    prev_hash: str = ""
    event_hash: str = ""


GENESIS = "0" * 64


def _event_digest(event: AuditEvent) -> str:
    data = asdict(event)
    data.pop("event_hash", None)
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuditLog:
    """Append-only log of :class:`AuditEvent` records.

    Events are stored in memory and can optionally be persisted to a
    newline-delimited JSON file (one JSON object per line) for replay
    and compliance use-cases.

    Example::

        log = AuditLog()
        log.record("abc-123", "validation.proceed", "Passed.", {"intent": "send_email"})
        log.save_json("audit.jsonl")
        restored = AuditLog.load_json("audit.jsonl")
    """

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def record(
        self,
        agec_id: str,
        event_type: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Append a new event to the log.

        Args:
            agec_id: UUID of the originating AGEC context.
            event_type: Dot-separated event identifier.
            message: Human-readable outcome description.
            metadata: Optional structured data to attach.
        """
        audit_id = f"audit_{uuid.uuid4().hex[:12]}"
        event = AuditEvent(
            audit_id=audit_id,
            agec_id=agec_id,
            event_type=event_type,
            message=message,
            metadata=metadata or {},
            timestamp=datetime.now(timezone.utc).isoformat(),
            prev_hash=self.events[-1].event_hash if self.events and self.events[-1].event_hash else GENESIS,
        )
        event.event_hash = _event_digest(event)
        self.events.append(event)
        return audit_id

    def verify(self) -> tuple[bool, int | None]:
        """Check the hash chain. Returns ``(True, None)`` or ``(False, index_of_first_bad_event)``.

        Events written before v0.3 (no hashes) are reported as unverifiable at their index.
        """
        prev = GENESIS
        for i, event in enumerate(self.events):
            if not event.event_hash or event.prev_hash != prev or _event_digest(event) != event.event_hash:
                return False, i
            prev = event.event_hash
        return True, None

    def to_list(self) -> list[dict[str, Any]]:
        """Return all events as a list of plain dicts."""
        return [asdict(event) for event in self.events]

    def save_json(self, path: str | Path, *, append: bool = False) -> None:
        """Persist events to a newline-delimited JSON file.

        Args:
            path: File path to write to.
            append: If ``True``, append to an existing file instead of
                overwriting it. Useful for long-running processes.
        """
        mode = "a" if append else "w"
        with open(path, mode, encoding="utf-8") as fh:
            for event in self.events:
                fh.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")

    @classmethod
    def load_json(cls, path: str | Path) -> "AuditLog":
        """Load events from a previously saved newline-delimited JSON file.

        Args:
            path: File path to read from.

        Returns:
            A new :class:`AuditLog` pre-populated with the stored events.
        """
        log = cls()
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                if "audit_id" not in data:
                    data["audit_id"] = f"audit_{uuid.uuid4().hex[:12]}"
                log.events.append(AuditEvent(**data))
        return log
