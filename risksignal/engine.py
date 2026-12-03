"""Risk engine + append-only event log (Kafka-style offsets + replay)."""
from __future__ import annotations
from typing import List, Optional
from .models import Transaction, Decision
from .context import AccountContext
from .policy import PolicyConfig
from .scoring import RuleModel, StatisticalModel
from .store import InMemoryStore


class RiskEngine:
    def __init__(self, policy: Optional[PolicyConfig] = None, store=None, models=None):
        self.policy = policy or PolicyConfig()
        self.store = store or InMemoryStore()
        self.models = models if models is not None else [RuleModel(), StatisticalModel()]
        # Append-only log: index == offset. Never mutated after append.
        self.log: List[Transaction] = []
        self._history = {}  # account_id -> [Transaction] in offset order
        self.decisions: List[Decision] = []

    # ---- scoring (pure w.r.t. current history; no mutation) ----
    def score(self, txn: Transaction) -> Decision:
        ctx = AccountContext(self._history.get(txn.account_id, []))
        total = 0.0
        contributions = []
        model_scores = {}
        for model in self.models:
            pts, contrib = model.score(txn, ctx, self.policy)
            model_scores[model.name] = round(pts, 2)
            total += pts
            contributions.extend(contrib)
        score = max(0.0, min(100.0, round(total, 2)))
        band = self.policy.band_for(score)
        return Decision(
            event_id=txn.event_id, account_id=txn.account_id, score=score, band=band,
            reason_codes=[c.code for c in contributions],
            contributions=contributions, model_scores=model_scores,
            policy_version=self.policy.version)

    # ---- event intake (Kafka-style) ----
    def process_event(self, txn: Transaction) -> Decision:
        offset = len(self.log)
        self.log.append(txn)
        decision = self.score(txn)  # scored on history BEFORE this event
        decision.offset = offset
        # Only after scoring does the event join the account history.
        self._history.setdefault(txn.account_id, []).append(txn)
        self.decisions.append(decision)
        self.store.save(decision)
        return decision

    def process_many(self, txns) -> List[Decision]:
        return [self.process_event(t) for t in txns]

    # ---- replay ----
    def replay(self, from_offset: int = 0) -> List[Decision]:
        """Reproduce decisions from `from_offset` on a fresh engine.

        Events before from_offset are processed to rebuild history (their
        decisions discarded); events from from_offset onward are re-scored.
        Because scoring is deterministic and history is prior-events-only,
        replayed decisions match the originals for those offsets exactly.
        """
        fresh = RiskEngine(policy=self.policy, models=list(self.models))
        for txn in self.log[:from_offset]:
            fresh.process_event(txn)
        return [fresh.process_event(txn) for txn in self.log[from_offset:]]
