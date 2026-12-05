"""Runtime inference API used by the app services. Plain data in, plain dicts out (no DB / web imports).

Every function returns None when its model is not trained yet or the input is insufficient, so callers can
fall back to the rule-based logic and state that in their limitations.
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

from . import eligibility, registry
from .common import SOIL_WATER, agri_day, agri_year, crops
from .dtw_classifier import ambiguity_label
from .features import season_features, stress_features
from .soil_moisture import MOISTURE_FEATURES


def _json_safe(d: dict) -> dict:
    return {k: (None if isinstance(v, float) and not math.isfinite(v) else (float(v) if isinstance(v, (np.floating, np.integer)) else v))
            for k, v in d.items()}


MIN_LAST_DAY = 150
MAX_DIST = 0.12
MIN_MARGIN = 0.15


def _apply_prior(res: dict, gov: str) -> dict:
    """Multiply class probabilities by the regional eligibility prior and renormalise (R5). Raw values are kept."""
    w = {c: (1.0 if c == "fallow" else eligibility.prior_weight(c, gov)) for c in res["proba"]}
    if all(v == 1.0 for v in w.values()):
        return res
    adj = {c: p * w[c] for c, p in res["proba"].items()}
    tot = sum(adj.values()) or 1.0
    adj = {c: v / tot for c, v in adj.items()}
    order = sorted(adj, key=adj.get, reverse=True)
    return {**res, "proba_raw": res["proba"], "proba": adj, "top": order[0], "second": order[1], "margin": adj[order[0]] - adj[order[1]],
            "prior_applied": {c: v for c, v in w.items() if v != 1.0}}


def classify_crop(obs: list[tuple], declared: str | None = None, gov: str | None = None,
                  regime: str | None = None, soil_texture: str | None = None,
                  sowing_month: int | None = None) -> dict | None:
    """obs: [(date, ndvi, ndmi)] covering the current agricultural year (from 1 Sep). Needs >= 3 clear scenes.

    Returns status: ok | insufficient_season | out_of_distribution | inconclusive. Only status == "ok" carries a
    verdict about the declared crop; otherwise the caller must NOT present the top class as a finding.
    """
    clf = registry.dtw()
    if clf is None:
        return None
    context = {"gov": gov, "regime": regime, "soil_texture": soil_texture,
               "sowing_month": sowing_month}
    context = {k: v for k, v in context.items() if v is not None}
    res = clf.predict_proba(obs, context=context or None)
    if not res["available"]:
        return None
    if gov:
        res = _apply_prior(res, gov)
    amb = ambiguity_label(res)
    last_day = max(agri_day(o[0]) for o in obs)
    status = "ok"
    if last_day < MIN_LAST_DAY:
        status = "insufficient_season"
    elif min(res["distances"].values()) > MAX_DIST:
        status = "out_of_distribution"
    elif res["margin"] < MIN_MARGIN and not amb:
        status = "inconclusive"
    p_dec = res["proba"].get(declared) if declared else None
    verdict = None
    if declared and status == "ok":
        cereal = {"wheat", "barley"}
        if res["top"] == declared or (amb == "cereal" and declared in cereal):
            verdict = "consistent"
        elif p_dec is not None and p_dec >= 0.25:
            verdict = "partial"
        else:
            verdict = "inconsistent"
    return {**res, "status": status, "last_obs_day": last_day, "last_obs_date": str(max(o[0] for o in obs)), "n_obs": len(obs),
            "mean_ndvi": float(np.mean([o[1] for o in obs])), "ambiguous_cereal": amb == "cereal", "declared": declared,
            "p_declared": p_dec, "verdict": verdict,
            "n_prototypes": len(clf.prototypes),
            "n_real_refs": sum(int(p.get("n_training_fields", 1)) for p in clf.prototypes
                                if p.get("source") == "observed_verified" and p.get("crop") == res.get("top")),
            "n_verified_training_fields": int(clf.meta.get("n_verified_training_fields", 0)),
            "probability_semantics": res.get("probability_semantics", "relative DTW score; uncalibrated"),
            "distance_channels": res.get("distance_channels", "NDVI_only"),
            "context_used": res.get("context_used", []),
            "context_not_applied": res.get("context_not_applied", []),
            "context_fallback": res.get("context_fallback", False),
            "model_version": clf.meta.get("version"), "tau": clf.tau}


def predict_yield(*, crop_key: str, rows: list[dict], weather: list[dict], sat: list[tuple], cutoff: dt.date, gov: str | None,
                  irrigated: bool, soil: str, lat: float | None = None, lon: float | None = None) -> dict | None:
    ym = registry.yield_model()
    if ym is None or not rows:
        return None
    feats = season_features(crop_key=crop_key, rows=rows, weather=weather, sat=sat, cutoff=cutoff, gov=gov, irrigated=irrigated,
                            soil=soil, lat=lat, lon=lon)
    out = ym.predict(feats, gov)
    cap = crops()[crop_key].max_yield * 1.1
    out["yield_t_ha"], out["hi"] = min(out["yield_t_ha"], cap), min(out["hi"], cap)
    out["lo"] = min(out["lo"], out["yield_t_ha"])
    out["features"] = _json_safe(feats)
    return out


def diagnose_stress(*, crop_key: str, rows: list[dict], weather: list[dict], sat: list[tuple], day: dt.date) -> dict | None:
    sm = registry.stress_model()
    if sm is None:
        return None
    f = stress_features(crop_key=crop_key, rows=rows, weather=weather, sat=sat, day=day)
    if f is None:
        return None
    out = sm.predict(f)
    out["features"] = _json_safe(f)
    return out


def forecast_moisture(*, rows_anchored: list[dict], rows_physics: list[dict], sensor_by_day: dict, today: dt.date, soil: str,
                      irrigated: bool, gov: str | None, horizon: int = 7) -> dict | None:
    """rows_anchored: water balance WITH sensor anchors; rows_physics: WITHOUT (pure model). Needs >= 1 sensor day."""
    mm = registry.moisture_model()
    if mm is None or not sensor_by_day:
        return None
    idx = [i for i, r in enumerate(rows_anchored) if r["day"] <= today and not r["is_forecast"]]
    if not idx:
        return None
    t = idx[-1]
    phys = {r["day"]: r for r in rows_physics}
    hist = [(d, v) for d, v in sorted(sensor_by_day.items()) if d <= today and d in phys]
    if not hist:
        return None
    resid = [v - phys[d]["theta"] for d, v in hist]
    fc, wp = SOIL_WATER.get(soil, SOIL_WATER["loam"])
    out = []
    for h in range(1, horizon + 1):
        if t + h >= len(rows_anchored):
            break
        r = rows_anchored[t + h]
        fut = rows_anchored[t + 1: t + h + 1]
        feats = {"h": h, "theta_nom": r["theta"], "dr_frac": r["dr"] / r["taw"], "rain_f": sum(x["rain_eff"] for x in fut),
                 "etc_f": sum(x["etc"] for x in fut), "kc": r["kc"], "ks": r["ks"], "awc": fc - wp, "last_resid": resid[-1],
                 "resid_mean7": float(np.mean(resid[-7:])), "irrigated": int(irrigated)}
        p = mm.predict({k: feats[k] for k in MOISTURE_FEATURES}, gov)
        thr = fc - r["raw"] / (1000 * r["zr"])
        out.append({"h": h, "day": str(r["day"]), "theta_physics": r["theta"], "theta": p["theta"], "lo": p["lo"], "hi": p["hi"],
                    "stress_threshold": thr, "below_threshold": p["theta"] <= thr})
    if not out:
        return None
    first = next((x["h"] for x in out if x["below_threshold"]), None)
    return {"forecast": out, "days_until_threshold": first, "last_residual": float(resid[-1]), "n_sensor_days": len(hist),
            "model_version": mm.meta.get("version"), "n_real": mm.meta.get("n_real", 0)}


__all__ = ["classify_crop", "predict_yield", "diagnose_stress", "forecast_moisture", "agri_year"]
