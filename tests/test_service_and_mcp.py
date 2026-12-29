"""HTTP service and MCP adapter tests (real local socket, no external network)."""

from __future__ import annotations

import json
import threading
import urllib.request

import pytest

from agec import AGEC, HashingEncoder
from agec.adapters import create_mcp_tools
from agec.service import AGECService, serve

BODY = {
    "intent": {"type": "send_price_list", "source": "user_request", "confidence": 0.9},
    "context": {"facts": {"price_list_status": "current"}, "text": "send price list to vip"},
    "execution_path": {"steps": ["crm.read_customers", "pricing.get_latest_list", "crm.filter_segment",
                                 "email.send_campaign"], "approved_path_id": "price_campaign_v1"},
}


@pytest.fixture()
def base_url():
    server = serve("127.0.0.1", 0, AGECService(AGEC(encoder=HashingEncoder())))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _call(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_service_end_to_end(base_url: str) -> None:
    assert _call(base_url + "/health")[1]["status"] == "ok"
    status, out = _call(base_url + "/v1/validate", BODY)
    assert status == 200 and out["decision"]["status"] == "proceed"
    _call(base_url + "/v1/grants", {"intent_type": "send_price_list", "resource": "crm.customers",
                                    "actions": ["read"], "scope": "tenant:acme"})
    blocked = dict(BODY, resources=[{"resource": "crm.customers", "action": "delete", "scope": "tenant:acme"}])
    assert _call(base_url + "/v1/validate", blocked)[1]["decision"]["status"] == "halt"
    digest = _call(base_url + "/v1/paths", {"path_id": "p", "steps": ["a"]})[1]["sha256"]
    assert len(digest) == 64
    assert _call(base_url + "/v1/audit/verify")[1] == {"ok": True, "first_bad_index": None}
    assert len(_call(base_url + "/v1/audit")[1]["audit_events"]) == 2


def test_service_rejects_bad_requests(base_url: str) -> None:
    assert _call(base_url + "/v1/validate", {"intent": {}})[0] == 400
    assert _call(base_url + "/nope")[0] == 404


def test_mcp_tools() -> None:
    tools = create_mcp_tools(AGEC(encoder=HashingEncoder()))
    out = tools["agec.validate_action"](intent=BODY["intent"], context=BODY["context"],
                                        execution_path=BODY["execution_path"])
    assert out["status"] == "proceed"
    assert tools["agec.verify_audit"]() == {"ok": True, "first_bad_index": None}
