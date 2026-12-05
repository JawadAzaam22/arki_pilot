"""Continual learning from real outcomes.

Fast path (no re-fit, instant): bias correction per governorate + conformal pool updates + few-shot DTW references.
Slow path: none here. A model is (re)trained only from verified/real tables by ml.pipeline, and only when coverage and test gates pass.
"""
from __future__ import annotations

import datetime as dt

from . import registry
from .common import ARTIFACTS, load_json, save_json

_STATE = ARTIFACTS / "online_state.json"


def _touch(kind: str, n: int = 1) -> None:
    st = load_json(_STATE, {}) or {}
    k = st.setdefault(kind, {"n": 0})
    k["n"] += n
    k["last"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    save_json(_STATE, st)


def learn_yield_outcome(predicted_t_ha: float | None, actual_t_ha: float, progress: float, gov: str | None,
                        crop: int | None = None) -> bool:
    ym = registry.yield_model()
    if ym is None or not predicted_t_ha:
        return False
    ym.observe_outcome(predicted_t_ha, actual_t_ha, progress, gov, crop)
    ym.save()
    registry.invalidate()
    _touch("yield_outcomes")
    return True


def learn_moisture_outcome(predicted_theta: float, observed_theta: float, gov: str | None) -> bool:
    mm = registry.moisture_model()
    if mm is None:
        return False
    mm.observe_outcome(predicted_theta, observed_theta, gov)
    mm.save()
    registry.invalidate()
    _touch("moisture_outcomes")
    return True


def add_crop_reference(crop: str, obs: list[tuple], source: str = "field") -> bool:
    """Add only an independently field-verified signature; farmer self-reports remain pending."""
    if source != "observed_verified":
        return False
    clf = registry.dtw()
    if clf is None or not clf.add_reference(crop, obs, source):
        return False
    clf.save()
    registry.invalidate()
    _touch("crop_references")
    return True


__all__ = ["learn_yield_outcome", "learn_moisture_outcome", "add_crop_reference"]
