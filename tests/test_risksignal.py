import json
import sys
import threading
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from risksignal import RiskEngine, Transaction, PolicyConfig, SQLiteStore
from risksignal.api import create_server

# 2026-01-15 15:00 UTC — midday, so UNUSUAL_HOUR never fires unless intended.
BASE = datetime(2026, 1, 15, 15, 0, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
NYC = (40.7128, -74.0060)


def txn(eid, acct="acct-1", amount=50.0, ts=BASE, payee="payee-a",
        device="dev-1", lat=NYC[0], lon=NYC[1]):
    return Transaction(event_id=eid, account_id=acct, amount=amount, timestamp=ts,
                       payee_id=payee, device_id=device, lat=lat, lon=lon)


def seed_history(engine, acct="acct-1", n=5, amount=50.0):
    """Normal history: one txn per day, same payee/device/location."""
    return engine.process_many(
        [txn(f"seed-{acct}-{i}", acct=acct, amount=amount, ts=BASE - (n - i) * DAY)
         for i in range(n)])


class TestRiskSignal(unittest.TestCase):

    def test_normal_transaction_approves(self):
        e = RiskEngine()
        seed_history(e)
        d = e.process_event(txn("normal-1", amount=55.0, ts=BASE))
        self.assertEqual(d.band, "approve")
        self.assertLess(d.score, e.policy.approve_below)

    def test_velocity_burst_triggers_review_or_block(self):
        e = RiskEngine()
        # 7 rapid small payments to the same payee, 1 minute apart, midday.
        decisions = e.process_many(
            [txn(f"burst-{i}", acct="burst-acct", amount=20.0, ts=BASE + i * 60)
             for i in range(7)])
        self.assertEqual(decisions[0].band, "approve")
        last = decisions[-1]
        self.assertIn(last.band, ("review", "block"))
        self.assertTrue(any(c.startswith("VELOCITY") for c in last.reason_codes))

    def test_new_payee_plus_large_amount_escalates(self):
        e = RiskEngine()
        seed_history(e)
        d = e.process_event(txn("esc-1", amount=2000.0, payee="payee-never-seen", ts=BASE))
        self.assertIn(d.band, ("review", "block"))
        self.assertIn("NEW_PAYEE", d.reason_codes)
        self.assertIn("LARGE_AMOUNT", d.reason_codes)

    def test_replay_from_offset_reproduces_identical_decisions(self):
        e = RiskEngine()
        seed_history(e, acct="replay-acct")
        e.process_many([
            txn("r-1", acct="replay-acct", amount=60.0, ts=BASE),
            txn("r-2", acct="replay-acct", amount=3000.0, payee="payee-new",
                device="dev-2", ts=BASE + 3600, lat=34.0522, lon=-118.2437),  # LA
            txn("r-3", acct="replay-acct", amount=45.0, ts=BASE + 7200),
        ])
        original = [(d.offset, d.event_id, d.score, d.band, tuple(d.reason_codes))
                    for d in e.decisions]

        full = [(d.offset if d.offset is not None else i, d.event_id, d.score, d.band,
                 tuple(d.reason_codes))
                for i, d in enumerate(e.replay(0), start=0)]
        # replay() assigns fresh offsets starting at len(prefix)=0, so they line up.
        self.assertEqual(original, full)

        partial = e.replay(from_offset=5)
        expected_tail = original[5:]
        got_tail = [(5 + i, d.event_id, d.score, d.band, tuple(d.reason_codes))
                    for i, d in enumerate(partial)]
        self.assertEqual(expected_tail, got_tail)

    def test_reason_codes_present_for_every_non_approve(self):
        e = RiskEngine()
        seed_history(e, acct="codes-acct")
        e.process_many(
            [txn(f"c-{i}", acct="codes-acct", amount=20.0, ts=BASE + i * 60)
             for i in range(7)])
        e.process_event(txn("c-big", acct="codes-acct", amount=9000.0,
                            payee="payee-x", device="dev-9", ts=BASE + 3600))
        non_approve = [d for d in e.decisions if d.band != "approve"]
        self.assertTrue(non_approve, "scenario must produce non-approve decisions")
        for d in non_approve:
            self.assertTrue(d.reason_codes, f"{d.event_id} ({d.band}) has no reason codes")
            self.assertEqual(len(d.reason_codes), len(d.contributions))

    def test_threshold_config_changes_band(self):
        def run(policy):
            e = RiskEngine(policy=policy)
            # 3 rapid txns prime the 10-minute velocity window; the 4th scores 20.
            ds = e.process_many(
                [txn(f"t-{i}", acct="thresh-acct", amount=20.0, ts=BASE + i * 60)
                 for i in range(4)])
            return ds[-1]

        default = run(PolicyConfig(version="v1"))
        strict = run(PolicyConfig(version="v1-strict", approve_below=5.0, block_at=15.0))
        self.assertEqual(default.score, strict.score)       # same scoring
        self.assertEqual(default.score, 20.0)
        self.assertEqual(default.band, "approve")           # 20 < 30
        self.assertEqual(strict.band, "block")              # 20 >= 15 under strict guardrails
        self.assertNotEqual(default.band, strict.band)

    def test_statistical_model_fires_on_amount_outlier(self):
        e = RiskEngine()
        amounts = [48.0, 52.0, 50.0, 49.0, 51.0, 50.0]
        e.process_many([txn(f"s-{i}", acct="stat-acct", amount=a, ts=BASE - (6 - i) * DAY)
                        for i, a in enumerate(amounts)])
        d = e.process_event(txn("s-outlier", acct="stat-acct", amount=200.0, ts=BASE))
        self.assertIn("AMOUNT_Z_SCORE_OUTLIER", d.reason_codes)
        self.assertGreater(d.model_scores["statistical_model"], 0)

    def test_sqlite_store_round_trip(self):
        store = SQLiteStore(":memory:")
        e = RiskEngine(store=store)
        seed_history(e, acct="db-acct")
        d = e.process_event(txn("db-1", acct="db-acct", amount=55.0, ts=BASE))
        stored = store.for_account("db-acct")
        self.assertEqual(len(stored), 6)
        self.assertEqual(stored[-1].event_id, d.event_id)
        self.assertEqual(stored[-1].score, d.score)
        self.assertEqual(store.for_account("nobody"), [])

    def test_rest_api_endpoints(self):
        engine = RiskEngine(store=SQLiteStore(":memory:"))
        server = create_server(0, engine)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            def post(path, payload):
                req = urllib.request.Request(base + path, data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"},
                                             method="POST")
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())

            payload = txn("api-1", acct="api-acct", amount=25.0, ts=BASE).to_dict()
            status, decision = post("/events", payload)
            self.assertEqual(status, 201)
            self.assertEqual(decision["band"], "approve")
            self.assertEqual(decision["offset"], 0)

            status, scored = post("/score", txn("api-2", acct="api-acct",
                                                amount=25.0, ts=BASE + DAY).to_dict())
            self.assertEqual(status, 200)
            self.assertIn("score", scored)
            # /score is a dry run: it must not have appended to the log.
            self.assertEqual(len(engine.log), 1)

            with urllib.request.urlopen(base + "/decisions/api-acct", timeout=5) as r:
                decisions = json.loads(r.read())
            self.assertEqual(len(decisions), 1)
            self.assertEqual(decisions[0]["event_id"], "api-1")

            with urllib.request.urlopen(base + "/health", timeout=5) as r:
                self.assertEqual(json.loads(r.read())["status"], "ok")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
