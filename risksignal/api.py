"""REST API using http.server only (stdlib).

POST /score              dry-run score, does not append to the log or history
POST /events             append an event, return its decision (with offset)
GET  /decisions/{acct}   all stored decisions for an account
GET  /health             {"status": "ok", "policy_version": ...}
"""
from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .models import Transaction
from .engine import RiskEngine


def make_handler(engine: RiskEngine):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep test output clean
            pass

        def _send(self, code, payload):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_POST(self):
            try:
                txn = Transaction.from_dict(self._body())
            except Exception as e:
                return self._send(400, {"error": str(e)})
            if self.path == "/score":
                return self._send(200, engine.score(txn).to_dict())
            if self.path == "/events":
                return self._send(201, engine.process_event(txn).to_dict())
            return self._send(404, {"error": "not found"})

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok", "policy_version": engine.policy.version})
            if self.path.startswith("/decisions/"):
                acct = self.path[len("/decisions/"):]
                return self._send(200, [d.to_dict() for d in engine.store.for_account(acct)])
            return self._send(404, {"error": "not found"})

    return Handler


def create_server(port: int = 0, engine: RiskEngine = None) -> ThreadingHTTPServer:
    engine = engine or RiskEngine()
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(engine))
