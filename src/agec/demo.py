"""Command-line demo for the AGEC SDK."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from .audit import AuditLog
from .client import AGEC
from .decisions import GovernanceDecision
from .models import Context, ExecutionPath, Intent


APPROVED_PRICE_CAMPAIGN_STEPS = [
    "crm.read_customers",
    "pricing.get_latest_list",
    "crm.filter_segment",
    "email.send_campaign",
]


@dataclass(frozen=True)
class DemoScenario:
    """A deterministic governance scenario for the CLI demo."""

    label: str
    intent: Intent
    context: Context
    execution_path: ExecutionPath


def build_scenarios() -> list[DemoScenario]:
    """Return demo scenarios covering each AGEC v0.1 decision status."""
    return [
        DemoScenario(
            label="Valid sales campaign",
            intent=Intent(
                type="send_price_list",
                source="demo_user_request",
                confidence=0.91,
            ),
            context=Context(
                facts={
                    "price_list_status": "current",
                    "campaign_status": "active",
                    "customer_segment": "premium",
                }
            ),
            execution_path=ExecutionPath(
                steps=APPROVED_PRICE_CAMPAIGN_STEPS,
                approved_path_id="price_campaign_v1",
            ),
        ),
        DemoScenario(
            label="Ambiguous intent",
            intent=Intent(
                type="send_price_list",
                source="demo_user_request",
                confidence=0.42,
            ),
            context=Context(
                facts={
                    "price_list_status": "current",
                    "campaign_status": "active",
                    "customer_segment": "premium",
                }
            ),
            execution_path=ExecutionPath(
                steps=APPROVED_PRICE_CAMPAIGN_STEPS,
                approved_path_id="price_campaign_v1",
            ),
        ),
        DemoScenario(
            label="Stale context",
            intent=Intent(
                type="send_price_list",
                source="demo_user_request",
                confidence=0.91,
            ),
            context=Context(
                facts={
                    "price_list_status": "stale",
                    "campaign_status": "active",
                    "customer_segment": "premium",
                }
            ),
            execution_path=ExecutionPath(
                steps=APPROVED_PRICE_CAMPAIGN_STEPS,
                approved_path_id="price_campaign_v1",
            ),
        ),
        DemoScenario(
            label="Modified execution path",
            intent=Intent(
                type="send_price_list",
                source="demo_user_request",
                confidence=0.91,
            ),
            context=Context(
                facts={
                    "price_list_status": "current",
                    "campaign_status": "active",
                    "customer_segment": "premium",
                }
            ),
            execution_path=ExecutionPath(
                steps=["crm.read_customers", "email.send_campaign"],
                approved_path_id="price_campaign_v1",
            ),
        ),
        DemoScenario(
            label="Unknown execution path",
            intent=Intent(
                type="send_price_list",
                source="demo_user_request",
                confidence=0.91,
            ),
            context=Context(
                facts={
                    "price_list_status": "current",
                    "campaign_status": "active",
                    "customer_segment": "premium",
                }
            ),
            execution_path=ExecutionPath(
                steps=APPROVED_PRICE_CAMPAIGN_STEPS,
                approved_path_id="unapproved_campaign_v1",
            ),
        ),
    ]


def run_demo(
    *,
    audit_file: str | Path | None = None,
    stream: TextIO = sys.stdout,
) -> list[GovernanceDecision]:
    """Run the deterministic CLI demo and return the governance decisions."""
    audit_log = AuditLog()
    agec = AGEC(audit_log=audit_log)
    decisions: list[GovernanceDecision] = []

    print("AGEC SDK demo", file=stream)
    print("Pre-execution governance before tool execution.", file=stream)
    print("", file=stream)

    for index, scenario in enumerate(build_scenarios(), start=1):
        decision = agec.validate(
            scenario.intent,
            scenario.context,
            scenario.execution_path,
        )
        decisions.append(decision)
        print(f"{index}. {scenario.label}: {decision.status}", file=stream)
        print(f"   reason: {decision.reason}", file=stream)
        print(f"   audit_id: {decision.audit_id}", file=stream)

    print("", file=stream)
    print("Statuses: allow / review / suspend / halt / reauthorize", file=stream)
    print(f"Audit events recorded: {len(audit_log.events)}", file=stream)

    if audit_file:
        audit_log.save_json(audit_file)
        print(f"Audit log saved: {audit_file}", file=stream)

    return decisions


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``agec-demo`` console script."""
    parser = argparse.ArgumentParser(
        prog="agec-demo",
        description="Run a deterministic AGEC pre-execution governance demo.",
    )
    parser.add_argument(
        "--audit-file",
        metavar="PATH",
        help="Write demo audit events as newline-delimited JSON.",
    )
    args = parser.parse_args(argv)

    run_demo(audit_file=args.audit_file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
