"""Data models for RiskSignal."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import List, Optional


@dataclass(frozen=True)
class Transaction:
    event_id: str
    account_id: str
    amount: float  # dollars, > 0
    timestamp: float  # epoch seconds (UTC)
    payee_id: str
    device_id: str
    lat: Optional[float] = None
    lon: Optional[float] = None

    def __post_init__(self):
        if self.amount <= 0:
            raise ValueError("amount must be positive")
        if not self.account_id or not self.payee_id:
            raise ValueError("account_id and payee_id are required")

    @classmethod
    def from_dict(cls, d: dict) -> "Transaction":
        return cls(
            event_id=str(d["event_id"]),
            account_id=str(d["account_id"]),
            amount=float(d["amount"]),
            timestamp=float(d["timestamp"]),
            payee_id=str(d["payee_id"]),
            device_id=str(d.get("device_id", "unknown")),
            lat=float(d["lat"]) if d.get("lat") is not None else None,
            lon=float(d["lon"]) if d.get("lon") is not None else None,
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SignalContribution:
    code: str
    points: float
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Decision:
    event_id: str
    account_id: str
    score: float
    band: str  # approve | review | block
    reason_codes: List[str] = field(default_factory=list)
    contributions: List[SignalContribution] = field(default_factory=list)
    model_scores: dict = field(default_factory=dict)
    policy_version: str = "v1"
    offset: Optional[int] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d
