"""Per-account rolling context derived from prior transactions only."""
from __future__ import annotations
import math
import statistics
from typing import List, Optional
from .models import Transaction


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    if None in (lat1, lon1, lat2, lon2):
        return 0.0
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class AccountContext:
    """Rolling stats + velocity windows computed from history (prior events)."""

    def __init__(self, history: List[Transaction]):
        # History must be in processing (offset) order for determinism.
        self.history = list(history)

    @property
    def count(self) -> int:
        return len(self.history)

    @property
    def amounts(self) -> List[float]:
        return [t.amount for t in self.history]

    @property
    def mean_amount(self) -> float:
        return statistics.fmean(self.amounts) if self.amounts else 0.0

    @property
    def stdev_amount(self) -> float:
        if len(self.amounts) < 2:
            return 0.0
        return statistics.pstdev(self.amounts)

    @property
    def known_payees(self) -> set:
        return {t.payee_id for t in self.history}

    @property
    def last(self) -> Optional[Transaction]:
        return self.history[-1] if self.history else None

    def velocity(self, txn: Transaction, window_seconds: float):
        """(count, sum) of prior txns in (txn.ts - window, txn.ts]."""
        lo = txn.timestamp - window_seconds
        in_window = [t for t in self.history if lo < t.timestamp <= txn.timestamp]
        return len(in_window), sum(t.amount for t in in_window)

    def geo_distance_from_last_km(self, txn: Transaction) -> float:
        last = self.last
        if last is None:
            return 0.0
        return haversine_km(last.lat, last.lon, txn.lat, txn.lon)
