"""AGEC validation service: a small HTTP JSON API around the SDK (stdlib only).

Endpoints
    GET  /health                 -> {"status": "ok", "version": ...}
    POST /v1/validate            -> decision for {intent, context, execution_path, resources?}
    POST /v1/paths               -> register {path_id, steps}; returns SHA-256 digest
    POST /v1/grants              -> add {intent_type, resource, actions, scope?}
    GET  /v1/audit               -> audit events (last 1000)
    GET  /v1/audit/verify        -> {"ok": bool, "first_bad_index": int | null}

Run locally: ``agec-serve --port 8787`` (binds to 127.0.0.1 by default).
No authentication: keep it on localhost or behind your own gateway.
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .client import AGEC
from .models import Context, ExecutionPath, Intent
from .resources import ResourceAccess
from .semantic import HashingEncoder

MAX_BODY = 256 * 1024


class AGECService:
    """Holds one AGEC instance; all calls are serialized with a lock."""

    def __init__(self, agec: AGEC | None = None) -> None:
        self.agec = agec or AGEC(encoder=HashingEncoder())
        self.lock = threading.Lock()

    def validate(self, body: dict[str, Any]) -> dict[str, Any]:
        intent = Intent(**body["intent"])
        context = Context(**(body.get("context") or {}))
        path = ExecutionPath(**body["execution_path"])
        resources = [ResourceAccess(**r) for r in body.get("resources") or []] or None
        with self.lock:
            decision = self.agec.validate(intent, context, path, resources=resources)
        return {"decision": decision.to_dict()}

    def register_path(self, body: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            digest = self.agec.register_path(str(body["path_id"]), [str(s) for s in body["steps"]])
        return {"path_id": body["path_id"], "sha256": digest}

    def add_grant(self, body: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.agec.resource_policy.allow(str(body["intent_type"]), str(body["resource"]),
                                            body["actions"], str(body.get("scope", "*")))
        return {"ok": True}

    def audit(self) -> dict[str, Any]:
        with self.lock:
            return {"audit_events": self.agec.audit_log.to_list()[-1000:]}

    def verify(self) -> dict[str, Any]:
        with self.lock:
            ok, bad = self.agec.audit_log.verify()
        return {"ok": ok, "first_bad_index": bad}


def make_handler(service: AGECService) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > MAX_BODY:
                raise ValueError("request body too large")
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if not isinstance(data, dict):
                raise ValueError("JSON object expected")
            return data

        def do_GET(self) -> None:  # noqa: N802
            routes = {"/health": lambda: {"status": "ok", "version": __version__},
                      "/v1/audit": service.audit, "/v1/audit/verify": service.verify}
            fn = routes.get(self.path)
            self._send(200, fn()) if fn else self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            routes = {"/v1/validate": service.validate, "/v1/paths": service.register_path,
                      "/v1/grants": service.add_grant}
            fn = routes.get(self.path)
            if not fn:
                self._send(404, {"error": "not_found"})
                return
            try:
                self._send(200, fn(self._body()))
            except (KeyError, TypeError, ValueError) as exc:
                self._send(400, {"error": "invalid_request", "detail": str(exc)[:200]})

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8787, service: AGECService | None = None) -> ThreadingHTTPServer:
    """Create (but do not start) the HTTP server."""
    return ThreadingHTTPServer((host, port), make_handler(service or AGECService()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agec-serve", description="Run the AGEC validation service.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)
    server = serve(args.host, args.port)
    print(f"AGEC {__version__} service on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
