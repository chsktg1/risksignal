"""Model interface: RuleModel + StatisticalModel combined by policy.

A real ML model would implement the same interface:
    model.score(txn, context, policy) -> (points, [SignalContribution])
and be registered in the engine's model list, versioned via PolicyConfig.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import List, Tuple
from .models import Transaction, SignalContribution
from .context import AccountContext
from .policy import PolicyConfig


class RuleModel:
    name = "rule_model"

    def score(self, txn: Transaction, ctx: AccountContext,
              policy: PolicyConfig) -> Tuple[float, List[SignalContribution]]:
        contrib: List[SignalContribution] = []
        w = policy.weights

        # --- Amount vs account history (rolling stats) + absolute size ---
        if ctx.count >= 1 and ctx.mean_amount > 0:
            ratio = txn.amount / ctx.mean_amount
            if ratio >= 5.0:
                contrib.append(SignalContribution(
                    "AMOUNT_VS_HISTORY_HIGH", 25.0,
                    f"amount {txn.amount:.2f} is {ratio:.1f}x rolling mean {ctx.mean_amount:.2f}"))
            elif ratio >= 3.0:
                contrib.append(SignalContribution(
                    "AMOUNT_VS_HISTORY_ELEVATED", 15.0,
                    f"amount {txn.amount:.2f} is {ratio:.1f}x rolling mean {ctx.mean_amount:.2f}"))
        if txn.amount >= 5000:
            contrib.append(SignalContribution("LARGE_AMOUNT", 20.0, f"amount {txn.amount:.2f} >= 5000"))
        elif txn.amount >= 1000:
            contrib.append(SignalContribution("LARGE_AMOUNT", 10.0, f"amount {txn.amount:.2f} >= 1000"))

        # --- Velocity: 10-minute and 1-hour windows (prior events only) ---
        c10, s10 = ctx.velocity(txn, 600)
        if c10 >= 5:
            contrib.append(SignalContribution("VELOCITY_10M_BURST", 35.0, f"{c10} prior txns in 10m, sum {s10:.2f}"))
        elif c10 >= 3:
            contrib.append(SignalContribution("VELOCITY_10M_ELEVATED", 20.0, f"{c10} prior txns in 10m, sum {s10:.2f}"))
        if s10 >= 2000 and c10 >= 3:
            contrib.append(SignalContribution("VELOCITY_10M_SUM_HIGH", 10.0, f"10m prior sum {s10:.2f}"))

        c60, s60 = ctx.velocity(txn, 3600)
        # Only add 1h signal beyond what 10m already captured, to avoid double-counting a burst.
        if c10 < 3 and c60 >= 8:
            contrib.append(SignalContribution("VELOCITY_1H_BURST", 25.0, f"{c60} prior txns in 1h, sum {s60:.2f}"))
        elif c10 < 3 and c60 >= 5:
            contrib.append(SignalContribution("VELOCITY_1H_ELEVATED", 12.0, f"{c60} prior txns in 1h, sum {s60:.2f}"))

        # --- New payee ---
        if ctx.count >= 1 and txn.payee_id not in ctx.known_payees:
            contrib.append(SignalContribution("NEW_PAYEE", float(w["new_payee"]), f"payee {txn.payee_id} not seen before"))

        # --- Device change ---
        last = ctx.last
        if last is not None and txn.device_id != last.device_id:
            contrib.append(SignalContribution("DEVICE_CHANGE", float(w["device_change"]),
                                              f"device {txn.device_id} != last {last.device_id}"))

        # --- Geo distance from last transaction ---
        dist = ctx.geo_distance_from_last_km(txn)
        if dist >= 1000:
            contrib.append(SignalContribution("GEO_DISTANCE_HIGH", 25.0, f"{dist:.0f} km from last txn"))
        elif dist >= 100:
            contrib.append(SignalContribution("GEO_DISTANCE_ELEVATED", 15.0, f"{dist:.0f} km from last txn"))

        # --- Time of day (UTC hour) ---
        hour = datetime.fromtimestamp(txn.timestamp, tz=timezone.utc).hour
        if 0 <= hour < 5:
            contrib.append(SignalContribution("UNUSUAL_HOUR", float(w["unusual_hour"]), f"hour {hour:02d} UTC"))

        points = sum(c.points for c in contrib)
        return points, contrib


class StatisticalModel:
    """Stub statistical model: z-score on amount vs rolling history.

    Stands in for a trained ML model behind the same interface. It is NOT
    trained; it is a closed-form statistic, documented as such in the README.
    """
    name = "statistical_model"

    def score(self, txn: Transaction, ctx: AccountContext,
              policy: PolicyConfig) -> Tuple[float, List[SignalContribution]]:
        contrib: List[SignalContribution] = []
        if ctx.count < 3:
            return 0.0, contrib
        mean, sd = ctx.mean_amount, ctx.stdev_amount
        if sd > 0:
            z = (txn.amount - mean) / sd
        elif txn.amount > mean:
            # Zero variance history and a larger amount is maximally surprising.
            z = 10.0 if txn.amount >= mean * 2 else 0.0
        else:
            z = 0.0
        if z >= 3.0:
            points = min(25.0, 10.0 + (z - 3.0) * 5.0)
            contrib.append(SignalContribution(
                "AMOUNT_Z_SCORE_OUTLIER", round(points, 2),
                f"z={z:.2f} mean={mean:.2f} stdev={sd:.2f}"))
        return sum(c.points for c in contrib), contrib
