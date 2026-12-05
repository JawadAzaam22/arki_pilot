"""Feature builders shared by the simulator (training) and the live services (inference).

Keeping ONE implementation guarantees training/serving consistency: the simulator produces the same
plain structures (water-balance rows, weather rows, satellite observations) that the app builds from the DB.
"""
from __future__ import annotations

import datetime as dt

import numpy as np

from .common import ALL_CROPS, SOIL_WATER, agri_day, crops, regions

STAGES = ["ini", "dev", "mid", "late", "finished", "dormancy", "budbreak", "flowering", "fruit_set",
          "pit_hardening", "fruit_growth", "oil_accumulation", "harvest"]
STRESS_CLASSES = ["none", "water", "heat", "frost"]


def crop_code(key: str) -> int:
    return ALL_CROPS.index(key)


def stage_code(stage: str) -> int:
    return STAGES.index(stage) if stage in STAGES else -1


def geo_features(gov: str | None, lat: float | None = None, lon: float | None = None, annual_rain: float | None = None) -> dict:
    """Continuous location descriptors instead of a governorate one-hot, so the 'national' model can
    generalise to governorates it never saw during training."""
    r = regions().get(gov or "", {})
    return {"lat": lat if lat is not None else r.get("lat", np.nan), "lon": lon if lon is not None else r.get("lon", np.nan),
            "annual_rain": annual_rain if annual_rain is not None else r.get("annual_rain_mm", np.nan)}


def _ndvi_summary(sat: list[tuple], cutoff: dt.date) -> dict:
    pts = [(d, v) for d, v, *_ in sat if v is not None and d <= cutoff]
    if not pts:
        return {"ndvi_max": np.nan, "ndvi_mean": np.nan, "ndvi_last": np.nan, "ndvi_auc": np.nan, "n_obs": 0}
    pts.sort()
    v = np.array([p[1] for p in pts])
    x = np.array([(p[0] - pts[0][0]).days for p in pts], dtype=float)
    auc = float(np.trapezoid(v, x)) if len(v) > 1 and hasattr(np, "trapezoid") else float(np.trapz(v, x)) if len(v) > 1 else 0.0
    return {"ndvi_max": float(v.max()), "ndvi_mean": float(v.mean()), "ndvi_last": float(v[-1]), "ndvi_auc": auc, "n_obs": len(v)}


def season_features(*, crop_key: str, rows: list[dict], weather: list[dict], sat: list[tuple], cutoff: dt.date,
                    gov: str | None, irrigated: bool, soil: str, lat=None, lon=None, annual_rain=None) -> dict:
    """Yield-model features at `cutoff`.

    rows: water-balance rows (app.services.water_balance.run_balance output) for the season;
    weather: [{"day","tmax_c","tmin_c","rain_mm"}]; sat: [(date, ndvi, ndmi)].
    """
    crop = crops()[crop_key]
    done = [r for r in rows if r["day"] <= cutoff]
    etc = sum(r["etc"] for r in done)
    eta = sum(r["eta"] for r in done)
    last30 = done[-30:]
    etc30, eta30 = sum(r["etc"] for r in last30), sum(r["eta"] for r in last30)
    wdone = [w for w in weather if w["day"] <= cutoff and (not done or w["day"] >= done[0]["day"])]
    heat_days = sum(1 for w in wdone if w["tmax_c"] >= crop.heat_c)
    frost_days = sum(1 for w in wdone if w["tmin_c"] <= crop.frost_c)
    w30 = wdone[-30:]
    fc, wp = SOIL_WATER.get(soil, SOIL_WATER["loam"])
    mid = [r for r in done if r["stage"] == "mid"]
    mid_etc, mid_eta = sum(r["etc"] for r in mid), sum(r["eta"] for r in mid)
    total = crop.total_days
    progress = min(1.0, len(done) / total) if crop.kind == "field" else min(1.0, cutoff.timetuple().tm_yday / 365)
    f = {
        "crop": crop_code(crop_key), "irrigated": int(irrigated), "soil_awc": fc - wp, "progress": progress,
        "rain_to_date": sum(w["rain_mm"] for w in wdone), "etc_to_date": etc, "eta_to_date": eta,
        "eta_etc": eta / etc if etc > 0 else 1.0, "eta_etc_30d": eta30 / etc30 if etc30 > 0 else 1.0,
        "heat_days": heat_days, "frost_days": frost_days,
        "tmax_mean_30d": float(np.mean([w["tmax_c"] for w in w30])) if w30 else np.nan,
        "irrigation_mm": sum(r["irrigation"] for r in done),
        "eta_etc_mid": mid_eta / mid_etc if mid_etc > 0 else 1.0,
    }
    f.update(_ndvi_summary(sat, cutoff))
    f.update(geo_features(gov, lat, lon, annual_rain))
    return f


YIELD_FEATURES = ["crop", "irrigated", "soil_awc", "progress", "rain_to_date", "etc_to_date", "eta_to_date", "eta_etc",
                  "eta_etc_30d", "heat_days", "frost_days", "tmax_mean_30d", "irrigation_mm", "ndvi_max", "ndvi_mean",
                  "ndvi_last", "ndvi_auc", "n_obs", "lat", "lon", "annual_rain"]


PLAN_FEATURES = ["crop", "irrigated", "soil_awc", "progress", "rain_to_date", "etc_to_date", "eta_to_date", "eta_etc",
                 "eta_etc_mid", "heat_days", "frost_days", "tmax_mean_30d", "irrigation_mm", "lat", "lon", "annual_rain"]


def stress_features(*, crop_key: str, rows: list[dict], weather: list[dict], sat: list[tuple], day: dt.date) -> dict | None:
    """Features for stress classification on `day`. Returns None when there is no water-balance row yet."""
    crop = crops()[crop_key]
    done = [r for r in rows if r["day"] <= day]
    if not done:
        return None
    now = done[-1]
    last3 = done[-3:]
    w = [x for x in weather if x["day"] <= day][-7:]
    w5, w3 = w[-5:], w[-3:]
    sens = (now["stage"] in crop.sensitive_stages) if crop.kind == "field" else (day.month in crop.sensitive_months)
    pts = [(d, v, m) for d, v, m in sat if v is not None and d <= day]
    pts.sort()
    drop = ndmi_drop = np.nan
    if len(pts) >= 2:
        prev = pts[-4:-1]
        drop = max(p[1] for p in prev) - pts[-1][1]
        pm = [p[2] for p in prev if p[2] is not None]
        if pts[-1][2] is not None and pm:
            ndmi_drop = float(np.mean(pm)) - pts[-1][2]
    gap = (pts[-1][0] - pts[-2][0]).days if len(pts) >= 2 else np.nan
    age = (day - pts[-1][0]).days if pts else np.nan
    return {
        "crop": crop_code(crop_key), "stage": stage_code(now["stage"]), "sensitive": int(sens),
        "ks": float(np.mean([r["ks"] for r in last3])), "dr_frac": now["dr"] / now["taw"] if now["taw"] else 0.0,
        "tmax_mean5": float(np.mean([x["tmax_c"] for x in w5])) if w5 else np.nan,
        "hot_days5": sum(1 for x in w5 if x["tmax_c"] >= crop.heat_c), "hot_margin": (max((x["tmax_c"] for x in w5), default=np.nan) - crop.heat_c),
        "tmin_min3": float(min((x["tmin_c"] for x in w3), default=np.nan)),
        "frost_margin": float(min((x["tmin_c"] for x in w3), default=np.nan)) - crop.frost_c if w3 else np.nan,
        "rain7": sum(x["rain_mm"] for x in w), "ndvi_drop": drop, "ndmi_drop": ndmi_drop,
        "sat_gap_days": gap, "sat_age_days": age, "ndvi_last": pts[-1][1] if pts else np.nan,
    }


STRESS_FEATURES = ["crop", "stage", "sensitive", "ks", "dr_frac", "tmax_mean5", "hot_days5", "hot_margin", "tmin_min3",
                   "frost_margin", "rain7", "ndvi_drop", "ndmi_drop", "sat_gap_days", "sat_age_days", "ndvi_last"]


def agri_grid(step_days: int = 10) -> np.ndarray:
    """Day axis (days since 1 Sep) used for DTW signatures."""
    return np.arange(0, 365, step_days, dtype=float)


def series_on_agri_grid(obs: list[tuple], step_days: int = 10) -> tuple[np.ndarray, int]:
    """Resample [(date, ndvi, ...)] onto the Sep-1 grid. Returns (values with NaN where unobserved, last_valid_index).

    Uses GPR smoothing inside the observed span only (never extrapolates), so partial seasons are supported.
    """
    from .cleaning import gpr_smooth
    pts = sorted((agri_day(o[0]), o[1]) for o in obs if o[1] is not None)
    grid = agri_grid(step_days)
    out = np.full(len(grid), np.nan)
    if len(pts) < 3:
        return out, -1
    x = np.array([p[0] for p in pts], dtype=float)
    y = np.array([p[1] for p in pts], dtype=float)
    inside = (grid >= x.min()) & (grid <= x.max())
    if not inside.any():
        return out, -1
    out[inside] = gpr_smooth(x, y, grid[inside])["mean"]
    last = int(np.where(inside)[0].max())
    return out, last


def series_on_agri_grid_multivariate(obs: list[tuple], step_days: int = 10) -> tuple[np.ndarray, int]:
    """Resample (date, NDVI, NDMI, ...) to a two-channel seasonal grid.

    NDVI is mandatory for crop-phenology matching. NDMI is retained when available;
    each channel is smoothed only within its observed span and is never extrapolated.
    """
    from .cleaning import gpr_smooth
    grid = agri_grid(step_days)
    out = np.full((len(grid), 2), np.nan, dtype=float)
    last_ndvi = -1
    for col, obs_idx in ((0, 1), (1, 2)):
        pts = []
        for item in obs:
            if len(item) > obs_idx and item[obs_idx] is not None:
                try:
                    value = float(item[obs_idx])
                except (TypeError, ValueError):
                    continue
                if np.isfinite(value):
                    pts.append((agri_day(item[0]), value))
        pts.sort()
        if len(pts) < 3:
            continue
        x = np.asarray([p[0] for p in pts], dtype=float)
        y = np.asarray([p[1] for p in pts], dtype=float)
        inside = (grid >= x.min()) & (grid <= x.max())
        if inside.any():
            out[inside, col] = gpr_smooth(x, y, grid[inside])["mean"]
            if col == 0:
                last_ndvi = int(np.where(inside)[0].max())
    return out, last_ndvi


def month_features(obs: list[tuple]) -> dict:
    """obs: [(date, ndvi)] -> monthly mean NDVI (12, gaps of <= 3 months interpolated) + peak statistics."""
    from collections import defaultdict

    import numpy as np
    import pandas as pd
    by_m = defaultdict(list)
    for d, v in obs:
        by_m[d.month].append(v)
    s = pd.Series({m: np.mean(v) for m, v in by_m.items()}).reindex(range(1, 13))
    s = s.interpolate(limit_direction="both", limit=3)
    feats = {f"ndvi_m{m}": s.get(m, np.nan) for m in range(1, 13)}
    valid = s.dropna()
    feats["ndvi_max"] = valid.max() if len(valid) else np.nan
    feats["ndvi_argmax_m"] = float(valid.idxmax()) if len(valid) else np.nan
    feats["ndvi_amp"] = (valid.max() - valid.min()) if len(valid) else np.nan
    return feats
