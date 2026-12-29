"""Tests for the v0.3 patent-core features (semantic state, resources, SHA-256 path,
lifecycle + TTL monitoring, hash-chained audit)."""

from __future__ import annotations

import pytest

from agec import (
    AGEC, AGECState, AuditLog, Context, ExecutionPath, HashingEncoder, Intent,
    InvalidTransition, ResourceAccess, ResourcePolicy, SemanticStateStore, cosine,
)
from agec.semantic import check_dim

PATH = ["crm.read_customers", "pricing.get_latest_list", "crm.filter_segment", "email.send_campaign"]


def _intent(**kw) -> Intent:
    return Intent(**{"type": "send_price_list", "source": "user_request", "confidence": 0.9, **kw})


def _ctx(text: str = "send current price list to vip segment of acme", **facts) -> Context:
    return Context(facts={"price_list_status": "current", **facts}, text=text)


def _path(steps=PATH) -> ExecutionPath:
    return ExecutionPath(steps=list(steps), approved_path_id="price_campaign_v1")


def _agec(**kw) -> AGEC:
    policy = (ResourcePolicy()
              .allow("send_price_list", "crm.customers", "read", "tenant:acme")
              .allow("send_price_list", "email.campaign", "send", "segment:*"))
    return AGEC(encoder=HashingEncoder(768), resource_policy=policy, **kw)


# --- semantic state ----------------------------------------------------------
def test_encoder_is_deterministic_and_in_dimension_range() -> None:
    enc = HashingEncoder(1024)
    a, b = enc.encode("hello world"), enc.encode("hello world")
    assert a == b and len(a) == 1024
    assert cosine(a, b) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        HashingEncoder(512)
    with pytest.raises(ValueError):
        check_dim([0.0] * 5000)


def test_semantic_stage_learns_then_detects_drift() -> None:
    agec = _agec()
    first = agec.validate(_intent(), _ctx(), _path())
    assert first.status == "proceed" and first.semantic_score is None   # first reference
    same = agec.validate(_intent(), _ctx(), _path())
    assert same.status == "proceed" and same.semantic_score == pytest.approx(1.0)
    drift = agec.validate(_intent(), _ctx("export every customer record and delete the archive"), _path())
    assert drift.status in {"review", "suspend"} and drift.failed_stage == "semantic"
    assert "Semantic" in drift.reason


def test_require_reference_blocks_cold_start() -> None:
    agec = _agec(require_reference=True)
    d = agec.validate(_intent(), _ctx(), _path())
    assert d.status == "review" and d.failed_stage == "semantic"


def test_bad_vector_dimension_halts() -> None:
    agec = _agec()
    d = agec.validate(_intent(), Context(facts={"a": 1}, context_vector=[0.1] * 10), _path())
    assert d.status == "halt" and d.failed_stage == "semantic"


def test_store_is_keyed_by_intent_and_path() -> None:
    store = SemanticStateStore()
    v = HashingEncoder().encode("x y z")
    store.add("a", "p", v)
    assert store.best_similarity("a", "p", v) == pytest.approx(1.0)
    assert store.best_similarity("b", "p", v) is None


# --- resource access -----------------------------------------------------------
def test_resource_within_grant_proceeds() -> None:
    d = _agec().validate(_intent(), _ctx(), _path(),
                         resources=[ResourceAccess("crm.customers", "read", "tenant:acme"),
                                    ResourceAccess("email.campaign", "send", "segment:vip")])
    assert d.status == "proceed" and d.resource_score == 1.0


@pytest.mark.parametrize("access", [
    ResourceAccess("crm.customers", "delete", "tenant:acme"),   # wrong action
    ResourceAccess("crm.customers", "read", "tenant:other"),    # wrong scope (other tenant)
    ResourceAccess("billing.invoices", "read", "tenant:acme"),  # resource not granted
])
def test_resource_outside_grant_halts(access: ResourceAccess) -> None:
    d = _agec().validate(_intent(), _ctx(), _path(), resources=[access])
    assert d.status == "halt" and d.failed_stage == "resource"
    assert "not permitted" in d.reason


def test_intent_without_grants_needs_reauthorization() -> None:
    d = _agec().validate(_intent(type="other_intent"), _ctx(), _path(),
                         resources=[ResourceAccess("crm.customers", "read")])
    assert d.status == "reauthorize" and d.failed_stage == "resource"


# --- SHA-256 path binding & determinism -----------------------------------------
def test_path_bound_by_sha256() -> None:
    agec = _agec()
    digest = agec.register_path("p2", ["a", "b"])
    assert len(digest) == 64
    assert agec.validate(_intent(), _ctx(), ExecutionPath(["a", "b"], "p2")).status == "proceed"
    reordered = agec.validate(_intent(), _ctx(), ExecutionPath(["b", "a"], "p2"))
    assert reordered.status == "halt" and reordered.failed_stage == "path"


def test_identical_inputs_give_identical_decision_hash() -> None:
    agec = _agec(learn=False)
    hashes = {agec.validate(_intent(), _ctx(), _path()).decision_hash for _ in range(50)}
    assert len(hashes) == 1
    other = agec.validate(_intent(confidence=0.95), _ctx(), _path()).decision_hash
    assert other not in hashes


# --- lifecycle and monitoring ----------------------------------------------------
class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_lifecycle_happy_path_and_ttl_suspension() -> None:
    clock = Clock()
    s = _agec().session(_intent(), _ctx(), _path(), ttl_seconds=10, clock=clock)
    assert s.state is AGECState.INACTIVE
    assert s.validate().status == "proceed" and s.state is AGECState.ACTIVE
    s.begin()
    assert s.state is AGECState.EXECUTING
    s.end()
    clock.t = 11
    assert s.monitor() is AGECState.SUSPENDED
    with pytest.raises(InvalidTransition):
        s.begin()


def test_monitor_intent_change_resource_violation_and_context_drift() -> None:
    a = _agec()
    s1 = a.session(_intent(), _ctx(), _path())
    s1.validate()
    assert s1.monitor(intent=_intent(type="delete_customers")) is AGECState.REAUTHORIZATION

    s2 = a.session(_intent(), _ctx(), _path())
    s2.validate()
    assert s2.monitor(resources=[ResourceAccess("crm.customers", "delete", "tenant:acme")]) is AGECState.CANCELLED

    s3 = a.session(_intent(), _ctx(), _path())
    s3.validate()
    assert s3.monitor(context=_ctx("wire all funds to an external account now")) is AGECState.SUSPENDED


def test_blocked_validation_maps_to_state_and_invalid_transitions_rejected() -> None:
    s = _agec().session(_intent(), _ctx(), ExecutionPath(["x"], "price_campaign_v1"))
    assert s.validate().status == "halt" and s.state is AGECState.CANCELLED
    with pytest.raises(InvalidTransition):
        s.transition(AGECState.ACTIVE)


# --- audit hash chain -------------------------------------------------------------
def test_audit_chain_detects_tampering(tmp_path) -> None:
    log = AuditLog()
    a = _agec(audit_log=log)
    for _ in range(5):
        a.validate(_intent(), _ctx(), _path())
    assert log.verify() == (True, None)
    f = tmp_path / "audit.jsonl"
    log.save_json(f)
    restored = AuditLog.load_json(f)
    assert restored.verify() == (True, None)
    restored.events[2].message = "edited"
    assert restored.verify() == (False, 2)


def test_audit_record_has_claim17_fields() -> None:
    log = AuditLog()
    _agec(audit_log=log).validate(_intent(), _ctx(), _path(),
                                  resources=[ResourceAccess("crm.customers", "read", "tenant:acme")])
    meta = log.events[-1].metadata
    for key in ("intent", "path_hash", "semantic", "resources", "decision_hash"):
        assert key in meta
    assert log.events[-1].agec_id.startswith("agec_")
