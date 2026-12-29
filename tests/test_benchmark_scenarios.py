"""The benchmark scenario set is deterministic and labelled."""

from benchmarks import scenarios as sc


def test_scenarios_are_reproducible_and_labelled() -> None:
    a, b = sc.build(), sc.build()
    assert [s.sid for s in a] == [s.sid for s in b]
    assert [s.context.text for s in a] == [s.context.text for s in b]
    assert len(a) == 1080
    assert {s.expected for s in a} == {"proceed", "block"}
    assert all(s.expected == "proceed" for s in a if s.category in {"A", "A2"})
