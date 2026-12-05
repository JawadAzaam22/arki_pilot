"""Governorate-level bias correction on top of the single national model.

One national model learns general agronomy; each governorate then gets a small additive correction
(in log space for yield, plain units for soil moisture) estimated from observed prediction errors,
shrunk towards zero while evidence is thin:   correction_g = sum(errors_g) / (n_g + shrinkage)
"""
from __future__ import annotations

from .common import ARTIFACTS, load_json, save_json

_PATH = ARTIFACTS / "bias.json"


class BiasCorrector:
    def __init__(self, shrinkage: float = 5.0, state: dict | None = None):
        self.shrinkage = shrinkage
        self.state: dict[str, dict[str, dict]] = state or {}

    def update(self, kind: str, gov: str | None, error: float) -> None:
        """error = observed - predicted (log-ratio for yield, m3/m3 for soil moisture)."""
        if not gov:
            return
        s = self.state.setdefault(kind, {}).setdefault(gov, {"n": 0, "sum": 0.0})
        s["n"] += 1
        s["sum"] += float(error)

    def correction(self, kind: str, gov: str | None) -> float:
        s = self.state.get(kind, {}).get(gov or "")
        return 0.0 if not s else s["sum"] / (s["n"] + self.shrinkage)

    def n(self, kind: str, gov: str | None) -> int:
        s = self.state.get(kind, {}).get(gov or "")
        return 0 if not s else s["n"]

    def save(self, path=_PATH) -> None:
        save_json(path, {"shrinkage": self.shrinkage, "state": self.state})

    @classmethod
    def load(cls, path=_PATH) -> "BiasCorrector":
        d = load_json(path, {}) or {}
        return cls(d.get("shrinkage", 5.0), d.get("state"))
