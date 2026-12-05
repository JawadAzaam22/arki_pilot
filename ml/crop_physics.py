"""Deterministic FAO-33 style yield response (no randomness, no training data).

yield = attainable x (1 - Ky x stage-weighted water deficit) x heat/frost penalty x soil factor x management factor

The stage weights, penalty slopes and the management factors are DRAFT agronomic assumptions awaiting agronomist review.
The absolute level is anchored afterwards on observed governorate yields (data/calibration/attainment.yaml), so the model
supplies the *shape* of the response (dry vs wet season, hot vs mild) and the statistics supply the *level*.
"""
from __future__ import annotations

from .priors import ATTAINABLE_YIELD, SOIL_PREF

STAGE_W = {"ini": 0.3, "dev": 0.8, "mid": 1.6, "late": 0.4}
MGMT_FACTOR = {True: 0.875, False: 0.625}


def field_crop_yield(crop, rows: list[dict], weather: list[dict], irrigated: bool, soil: str) -> float:
    """t/ha for a field crop from the daily water-balance rows and daily weather of one season."""
    att = ATTAINABLE_YIELD[crop.key] * MGMT_FACTOR[irrigated]
    tot_etc = sum(r["etc"] for r in rows) or 1.0
    deficit = 0.0
    for st, w in STAGE_W.items():
        rs = [r for r in rows if r["stage"] == st]
        if rs:
            e = sum(r["etc"] for r in rs)
            deficit += w * (1 - sum(r["eta"] for r in rs) / e if e > 0 else 0) * (e / tot_etc)
    rel = max(0.05, 1 - crop.ky * deficit)
    mid_days = {r["day"] for r in rows if r["stage"] == "mid"}
    heat = sum(1 for w in weather if w["day"] in mid_days and w["tmax_c"] >= crop.heat_c)
    stage_of = {r["day"]: r["stage"] for r in rows}
    hardy = crop.frost_c < 0
    frost = sum(1 for w in weather if (stage_of.get(w["day"]) == "mid" and w["tmin_c"] <= crop.frost_c)
                or (stage_of.get(w["day"]) == "dev" and w["tmin_c"] <= crop.frost_c - (8 if hardy else 0)))
    pen = (1 - min(0.3, 0.012 * heat)) * (1 - min(0.4, 0.10 * frost))
    soil_f = 0.7 + 0.3 * SOIL_PREF[crop.key][soil]
    return float(max(0.05, att * rel * pen * soil_f))
