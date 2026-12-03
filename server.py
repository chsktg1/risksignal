#!/usr/bin/env python3
"""Run the RiskSignal REST API:  python3 server.py [port]"""
import sys
from risksignal.api import create_server
from risksignal.engine import RiskEngine
from risksignal.store import SQLiteStore

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    engine = RiskEngine(store=SQLiteStore(":memory:"))
    server = create_server(port, engine)
    print(f"RiskSignal listening on 127.0.0.1:{port} policy={engine.policy.version}")
    server.serve_forever()
