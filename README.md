# RiskSignal

A real-time payment transaction risk scoring engine, built for the
PayPal/Venmo Senior Software Engineer, Venmo Risk Platform problem space:
streaming event intake, deterministic risk scoring, configurable guardrails,
and a model interface where an ML model plugs in beside rules.

Python 3 standard library only. No dependencies, no network calls in the core.

## What it does

Each transaction is scored 0–100 from signals computed against that account's
prior transactions only:

| Signal | Reason codes | Idea |
|---|---|---|
| Amount vs account history | `AMOUNT_VS_HISTORY_ELEVATED` / `_HIGH`, `LARGE_AMOUNT` | Amount relative to the rolling mean, plus absolute size |
| Velocity (10 min) | `VELOCITY_10M_ELEVATED` / `_BURST`, `VELOCITY_10M_SUM_HIGH` | Count and sum of prior txns in the last 10 minutes |
| Velocity (1 hour) | `VELOCITY_1H_ELEVATED` / `_BURST` | Count/sum over 1 hour (skipped when the 10m signal already fired) |
| New payee | `NEW_PAYEE` | Payee never seen for this account |
| Device change | `DEVICE_CHANGE` | Device differs from the last transaction's device |
| Geo distance | `GEO_DISTANCE_ELEVATED` / `_HIGH` | Haversine distance from the last transaction's location |
| Time of day | `UNUSUAL_HOUR` | 00:00–04:59 UTC |
| Statistical model | `AMOUNT_Z_SCORE_OUTLIER` | Z-score of amount vs rolling mean/stdev |

Scores map to three decision bands via a **versioned policy config**
(`PolicyConfig`, default `v1`: approve < 30, review 30–69, block ≥ 70).
Changing the thresholds changes bands without changing scores — the
guardrail knob a risk team actually turns.

Every decision carries per-signal contributions (code, points, human-readable
detail), so every non-approve decision is explainable.

## Model interface (rules + ML, side by side)

Both models implement the same interface:

```python
model.score(txn, account_context, policy) -> (points, [SignalContribution])
```

- `RuleModel` — the deterministic weighted rules above.
- `StatisticalModel` — a stub standing in for a trained ML model: a z-score
  test on amount. A trained model (logistic regression, gradient boosting,
  an LLM-API-based scorer, a RAG/MCP-enriched feature service) would be
  registered the same way in `RiskEngine(models=[...])`, contribute points
  and reason codes, and be versioned through the policy config.

## Event intake, offsets, replay (Kafka-style)

`RiskEngine.process_event()` appends each transaction to an append-only log;
the log index is the event's **offset**. Scoring uses only events already in
the log for that account, then the event joins the history. That ordering is
what makes replay exact:

```python
engine.replay(from_offset=0)   # all decisions reproduced identically
engine.replay(from_offset=5)   # history rebuilt from offsets < 5, then 5+ re-scored identically
```

This mirrors a Kafka consumer reprocessing a partition from a saved offset
after a policy change or an incident.

## REST API (http.server)

```bash
python3 server.py 8080
```

| Endpoint | Behaviour |
|---|---|
| `POST /events` | Append an event, return its decision (201, includes `offset`) |
| `POST /score` | Dry-run score against current history; does not append or mutate |
| `GET /decisions/{account}` | All stored decisions for an account |
| `GET /health` | `{"status": "ok", "policy_version": ...}` |

Decisions persist through a store interface with two implementations:
in-memory and SQLite (`sqlite3`, stdlib).

Transaction JSON: `event_id`, `account_id`, `amount`, `timestamp` (epoch
seconds), `payee_id`, `device_id`, optional `lat` / `lon`.

## Run the tests

```bash
cd risksignal
python3 -m unittest discover -s tests -v
```

9 tests: normal approval, velocity burst escalation, new-payee + large-amount
escalation, replay from offset reproducing identical decisions, reason codes
on every non-approve decision, threshold config changing the band, the
statistical model firing on an amount outlier, SQLite store round-trip, and
the REST endpoints end to end.

## Layout

```
risksignal/
  models.py    Transaction, Decision, SignalContribution
  context.py   Per-account rolling stats, velocity windows, haversine geo
  scoring.py   RuleModel + StatisticalModel behind one interface
  policy.py    Versioned PolicyConfig: thresholds + weights -> bands
  engine.py    Append-only log, offsets, scoring, replay
  store.py     InMemoryStore + SQLiteStore
  api.py       http.server REST API
server.py      Entry point
tests/         unittest suite
```

## Honest limits

- **Not a trained ML model.** The "statistical model" is a closed-form
  z-score, and the rule weights/thresholds are hand-set, not learned or
  calibrated on labelled fraud data. It demonstrates the plug-in interface,
  not production model quality.
- **Synthetic data only.** All tests and examples use invented transactions;
  no real payment data, no fraud labels, no measured precision/recall.
- **Single node, in-process.** The "Kafka-style" log is a Python list and the
  SQLite store defaults to in-memory. There is no real Kafka, no partitioning,
  no consumer groups, no exactly-once delivery across processes.
- **Features are intentionally simple.** Geo is distance-from-last only (no
  impossible-travel velocity check beyond that), time-of-day is UTC only
  (no per-account timezone/habit profile), and there is no payee/device
  reputation graph, no case management, and no human-review workflow —
  `review` is just a band.
- **No LLM/RAG/MCP integration is actually called.** The model interface is
  where such a scorer would plug in; nothing here makes external API calls.
