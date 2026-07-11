from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

from agec.demo import build_scenarios, main, run_demo


ROOT = Path(__file__).resolve().parents[1]


def test_build_scenarios_cover_all_decision_statuses() -> None:
    decisions = run_demo(stream=NoneWriter())
    assert [decision.status for decision in decisions] == [
        "proceed",
        "review",
        "suspend",
        "halt",
        "reauthorize",
    ]
    assert len(build_scenarios()) == 5


def test_main_writes_audit_file(tmp_path: Path) -> None:
    audit_file = tmp_path / "agec-demo-audit.jsonl"

    exit_code = main(["--audit-file", str(audit_file)])

    assert exit_code == 0
    audit_events = [json.loads(line) for line in audit_file.read_text().splitlines()]
    assert len(audit_events) == 5
    assert {event["event_type"] for event in audit_events} == {
        "validation.proceed",
        "validation.review",
        "validation.suspend",
        "validation.halt",
        "validation.reauthorize",
    }


def test_agec_demo_console_script_is_declared() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["scripts"]["agec-demo"] == "agec.demo:main"


def test_module_demo_runs_from_command_line() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agec.demo"],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "AGEC SDK demo" in result.stdout
    assert "Valid sales campaign: proceed" in result.stdout
    assert "Unknown execution path: reauthorize" in result.stdout


class NoneWriter:
    def write(self, value: str) -> int:
        return len(value)

    def flush(self) -> None:
        return None
