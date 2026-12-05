"""Season-ahead planning engine (Phase 1): climate scenarios + soil + FAO-56 water balance, calibrated on Ministry of Agriculture yields. No satellite data, no simulator.

Given a governorate, crop, soil, irrigated/rainfed and a (possibly future) planting date, the planner replays the crop
season against complete *analog climate years* from the downloaded Open-Meteo archive
(data/external/weather_<gov>.csv). It refuses to plan when the archive is missing or incomplete; regional monthly
normals are used only by the separate climate-summary view, never as substitute daily weather.

Each analog year gives one possible season. The dry / average / wet scenarios are the 15th / 50th / 85th percentile
of seasonal rainfall. Outputs: yield per scenario (+ spread across climates), advisory irrigation schedule, stress
risk per growth stage, and a monthly climate calendar.

HONESTY: the yield level is anchored on governorate statistics (not field plots); Kc/Ky/thresholds are a draft baseline; analog
years describe climate variability, not a weather forecast.
"""
from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict

import numpy as np
import yaml

from app.services import water_balance as wb
from app.services.et0 import hargreaves_et0

import os
from pathlib import Path

from . import management, yield_admin
from . import crop_physics, weather_store
from .common import GOVERNORATES, agri_year, crops, regions
from .priors import ATTAINABLE_YIELD, SOIL_PREF, monthly_normals

SCENARIO_Q = {"dry": 0.15, "average": 0.50, "wet": 0.85}
SCENARIO_AR = {"dry": "جاف", "average": "متوسط", "wet": "رطب"}
STAGE_AR = {"ini": "الإنبات والتأسيس", "dev": "النمو الخضري", "mid": "الإزهار والامتلاء (المرحلة الحرجة)", "late": "النضج"}
DEEP_DRY = {False: 0.85, True: 0.30}
YIELD_PRIMARY = "physics"
HEAT_DAYS_MIN = 3
FROST_DAYS_MIN = {True: 1, False: 2}
WATER_DEFICIT_MIN = 0.10
DISASTER_FRACTION = 0.5
CALIBRATION_ON = os.environ.get("AGRIPILOT_CALIBRATION", "on").lower() != "off"
_CAL: dict | None = None


def calibration(crop_key: str, gov: str, irrigated: bool) -> dict:
    """Factor applied to the physics yield. 1.0 when switched off or when no data exist for this combination."""
    global _CAL
    if _CAL is None:
        f = Path(__file__).resolve().parents[1] / "data" / "calibration" / "attainment.yaml"
        _CAL = yaml.safe_load(f.read_text(encoding="utf8")) if f.exists() else {}
    if not CALIBRATION_ON:
        return {"factor": 1.0, "status": "off"}
    e = (_CAL.get("factors") or {}).get(crop_key, {}).get("irrigated" if irrigated else "rainfed", {}).get(gov)
    if not e:
        return {"factor": 1.0, "status": "no_data"}
    return {"factor": float(e["factor"]), "status": "empirical", "n_years": e["n"], "actual_median_t_ha": e["actual_median_t_ha"],
            "source": _CAL.get("source")}


MONTHS_AGRI = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]

def analog_years(gov: str) -> tuple[list[int], str]:
    """Open-Meteo archive climate years. Raises when the archive is missing/incomplete; never invents weather."""
    ys = weather_store.analog_years(gov)
    if len(ys) < weather_store.MIN_ANALOG_YEARS:
        raise ValueError(f"weather archive for {gov} has only {len(ys)} complete climate years (need {weather_store.MIN_ANALOG_YEARS})")
    return ys, "open-meteo-archive"


def _wx_year(gov: str, y: int, source: str) -> list[dict]:
    del source
    return weather_store.agri_year_days(gov, y) or []


def _shift(planting: dt.date, y: int, base: int) -> dt.date:
    yr = planting.year + (y - base)
    return dt.date(yr, planting.month, min(planting.day, calendar.monthrange(yr, planting.month)[1]))


def balance_with_schedule(crop, soil: str, planting: dt.date, weather: list[dict], irrigated: bool,
                          min_gap: int = 5, deep_dry: float | None = None) -> tuple[list[dict], dict[dt.date, float]]:
    """FAO-56 daily balance with an advisory irrigation rule: irrigate back to field capacity when the root-zone
    depletion reaches RAW (readily available water), at most once every `min_gap` days. Same maths as run_balance."""
    fc, wpt = wb.SOIL_WATER.get(soil, wb.SOIL_WATER[wb.DEFAULT_SOIL])
    deep_dry = DEEP_DRY[irrigated] if deep_dry is None else deep_dry
    rows, irr, last, dr_prev, zr_prev = [], {}, None, None, None
    for w in weather:
        d = w["day"]
        kc, stage = wb.kc_on(crop, planting, d)
        zr = wb.root_depth(crop, planting, d)
        taw = 1000 * (fc - wpt) * zr
        raw = crop.p * taw
        if dr_prev is None:
            dr_prev = 0.3 * taw
        elif zr > zr_prev:
            dr_prev += deep_dry * 1000 * (fc - wpt) * (zr - zr_prev)
        zr_prev = zr
        dr_start = min(dr_prev, taw)
        ks = 1.0 if dr_start <= raw else max(0.0, (taw - dr_start) / (taw - raw))
        etc = kc * w["et0_mm"]
        eta = ks * etc
        pe = wb.effective_rain(w["rain_mm"])
        mm = 0.0
        if (irrigated and stage != "finished" and dr_start >= raw and (last is None or (d - last).days >= min_gap)):
            mm = round(max(5.0, dr_start - pe), 1)
            irr[d], last = mm, d
        dr = max(0.0, min(taw, dr_start - pe - mm + eta))
        rows.append({"day": d, "stage": stage, "kc": kc, "zr": zr, "et0": w["et0_mm"], "etc": etc, "eta": eta, "ks": ks,
                     "rain": w["rain_mm"], "rain_eff": pe, "irrigation": mm, "dr": dr, "taw": taw, "raw": raw,
                     "theta": wb.theta_from_dr(dr, zr, fc), "anchored": False, "is_forecast": True})
        dr_prev = dr
    return rows, irr


def physics_yield(crop, rows, weather, soil: str, irrigated: bool) -> float:
    """Noise-free FAO-33 style estimate (Ky x stage-weighted deficit, heat/frost penalties, soil factor)."""
    return crop_physics.field_crop_yield(crop, rows, weather, irrigated, soil)


def _stage_stats(crop, rows, weather) -> dict[str, dict]:
    stage_of = {r["day"]: r["stage"] for r in rows}
    hardy = crop.frost_c < 0
    out = {}
    for st in ("ini", "dev", "mid", "late"):
        rs = [r for r in rows if r["stage"] == st]
        if not rs:
            continue
        etc = sum(r["etc"] for r in rs)
        deficit = 1 - sum(r["eta"] for r in rs) / etc if etc > 0 else 0.0
        ws = [w for w in weather if stage_of.get(w["day"]) == st]
        fth = crop.frost_c - (8 if hardy and st in ("ini", "dev") else 0)
        out[st] = {"deficit": float(deficit), "ks_min": float(min(r["ks"] for r in rs)),
                   "heat_days": sum(1 for w in ws if w["tmax_c"] >= crop.heat_c),
                   "frost_days": sum(1 for w in ws if w["tmin_c"] <= fth)}
    return out


def _season_window(crop, planting: dt.date) -> tuple[dt.date, dt.date]:
    return planting - dt.timedelta(days=5), planting + dt.timedelta(days=crop.total_days + 10)


def _run_analog(gov: str, crop, soil: str, irrigated: bool, planting: dt.date, y: int, source: str) -> dict | None:
    base = agri_year(planting)
    by_day = {w["day"]: w for w in _wx_year(gov, y, source) + _wx_year(gov, y + 1, source)}
    pl = _shift(planting, y, base)
    start, end = _season_window(crop, pl)
    wt = [by_day[start + dt.timedelta(days=i)] for i in range((end - start).days + 1) if (start + dt.timedelta(days=i)) in by_day]
    if len(wt) < crop.total_days:
        return None
    rows, irr = balance_with_schedule(crop, soil, pl, wt, irrigated)
    y_phys = physics_yield(crop, rows, wt, soil, irrigated)
    season_days = {r["day"] for r in rows if r["stage"] != "finished"}
    return {"y": y, "planting": pl, "rows": rows, "weather": wt, "irrigation": irr, "yield_phys": y_phys,
            "season_rain": float(sum(w["rain_mm"] for w in wt if w["day"] in season_days)),
            "tmax_mean": float(np.mean([w["tmax_c"] for w in wt if w["day"] in season_days])),
            "stages": _stage_stats(crop, rows, wt)}


def _monthly(weather: list[dict]) -> dict:
    agg: dict[tuple[int, int], list] = defaultdict(list)
    for w in weather:
        agg[(w["day"].year, w["day"].month)].append(w)
    keys = sorted(agg)
    tmax = [float(np.mean([w["tmax_c"] for w in agg[k]])) for k in keys]
    tmin = [float(np.mean([w["tmin_c"] for w in agg[k]])) for k in keys]
    rain = [float(sum(w["rain_mm"] for w in agg[k])) for k in keys]
    et0 = [float(sum(w["et0_mm"] for w in agg[k])) for k in keys]
    dry = [round(1 - min(1.0, r / e), 2) if e > 0 else 0.0 for r, e in zip(rain, et0, strict=True)]
    return {"months": [f"{y}-{m:02d}" for y, m in keys], "tmax": [round(v, 1) for v in tmax], "tmin": [round(v, 1) for v in tmin],
            "rain": [round(v, 1) for v in rain], "et0": [round(v, 1) for v in et0], "dryness": dry}


def _risk_level(p: float) -> str:
    return "high" if p >= 0.5 else "medium" if p >= 0.2 else "low"


def plan_season(*, gov: str, crop_key: str, soil: str, irrigated: bool, planting: dt.date,
                seed_rate_kg_ha: float | None = None) -> dict:
    crop = crops().get(crop_key)
    if crop is None or crop.kind != "field":
        raise ValueError(f"unsupported crop for planning: {crop_key}")
    if gov not in regions():
        raise ValueError(f"unknown governorate: {gov}")
    ri = yield_admin.interval(crop_key, irrigated)
    years, source = analog_years(gov)
    analogs = [a for y in years if (a := _run_analog(gov, crop, soil, irrigated, planting, y, source))]
    if len(analogs) < 8:
        raise ValueError("not enough climate analog years for this governorate")
    mgmt = management.management(crop_key, irrigated, planting, crop.planting_months, seed_rate_kg_ha, gov=gov)
    cal = calibration(crop_key, gov, irrigated)
    mod = mgmt["combined_factor"] * cal["factor"]
    cap = crop.max_yield * 1.1

    def best(a):
        return min(a["yield_phys"] * mod, cap)

    def interval(a):
        """(lo, hi): typical yield x the empirical p10/p90 ratios of real unseen-year errors (None when too little real data)."""
        if not ri:
            return None
        b = best(a)
        if ri["kind"] == "additive":
            return max(0.05, b + ri["lo"]), min(b + ri["hi"], cap)
        return b * ri["lo"], min(b * ri["hi"], cap)
    by_rain = sorted(analogs, key=lambda a: a["season_rain"])
    pick = {k: by_rain[min(len(by_rain) - 1, int(round(q * (len(by_rain) - 1))))] for k, q in SCENARIO_Q.items()}

    ys = np.array([best(a) for a in analogs])
    irr_all = np.array([sum(a["irrigation"].values()) for a in analogs])
    stage_prob = {}
    for st in ("ini", "dev", "mid", "late"):
        ss = [a["stages"][st] for a in analogs if st in a["stages"]]
        if not ss:
            continue
        sens = st in crop.sensitive_stages
        pw = float(np.mean([s["deficit"] >= WATER_DEFICIT_MIN for s in ss]))
        ph = float(np.mean([s["heat_days"] >= HEAT_DAYS_MIN for s in ss]))
        pf = float(np.mean([s["frost_days"] >= FROST_DAYS_MIN[sens] for s in ss]))
        stage_prob[st] = {"stage_ar": STAGE_AR[st], "sensitive": st in crop.sensitive_stages, "p_water": round(pw, 2),
                          "p_heat": round(ph, 2), "p_frost": round(pf, 2), "level": _risk_level(max(pw, ph, pf)),
                          "mean_deficit": round(float(np.mean([s["deficit"] for s in ss])), 3)}

    pl = planting
    scen = {}
    for k, a in pick.items():
        irr_events = [{"day": str(d + dt.timedelta(days=(pl - a["planting"]).days)), "mm": mm} for d, mm in sorted(a["irrigation"].items())]
        iv = interval(a)
        by_stage = {}
        for r in a["rows"]:
            by_stage.setdefault(r["stage"], []).append(r["day"])
        scen[k] = {
            "label_ar": SCENARIO_AR[k], "analog_year": a["y"] if source == "open-meteo-archive" else None,
            "season_rain_mm": round(a["season_rain"], 0), "tmax_mean_c": round(a["tmax_mean"], 1),
            "yield_t_ha": round(best(a), 2), "yield_lo": round(iv[0], 2) if iv else None, "yield_hi": round(iv[1], 2) if iv else None,
            "yield_physics_t_ha": round(a["yield_phys"], 2), "irrigation_total_mm": round(sum(a["irrigation"].values()), 0),
            "irrigation_events": irr_events, "stage_deficit": {s: round(v["deficit"], 3) for s, v in a["stages"].items()},
            "calendar": _monthly(_wx_year(gov, a["y"], source)),
        }
    stages = []
    sd, t0 = crop.stage_days, 0
    for st, n in (("ini", sd.ini), ("dev", sd.dev), ("mid", sd.mid), ("late", sd.late)):
        stages.append({"stage": st, "stage_ar": STAGE_AR[st], "start": str(pl + dt.timedelta(days=t0)),
                       "end": str(pl + dt.timedelta(days=t0 + n - 1)), "days": n, "sensitive": st in crop.sensitive_stages})
        t0 += n
    window_ok = pl.month in crop.planting_months
    soil_pref = SOIL_PREF[crop.key].get(soil, 0.7)
    return {
        "inputs": {"gov": gov, "crop": crop_key, "soil": soil, "irrigated": irrigated, "planting": str(pl),
                   "seed_rate_kg_ha": seed_rate_kg_ha},
        "crop_params": {"ky": crop.ky, "kc": {"ini": crop.kc.ini, "mid": crop.kc.mid, "end": crop.kc.end}, "heat_c": crop.heat_c, "frost_c": crop.frost_c,
                        "stage_days": {"ini": crop.stage_days.ini, "dev": crop.stage_days.dev, "mid": crop.stage_days.mid, "late": crop.stage_days.late},
                        "max_yield_t_ha": crop.max_yield, "p": crop.p, "status": "draft_needs_agronomist_review"},
        "season": {"planting": str(pl), "harvest": str(pl + dt.timedelta(days=crop.total_days)), "days": crop.total_days,
                   "stages": stages, "planting_window_ok": window_ok, "usual_planting_months": crop.planting_months},
        "basis": {"weather_source": source, "n_analog_years": len(analogs),
                  "analog_range": [min(a["y"] for a in analogs), max(a["y"] for a in analogs)] if source == "open-meteo-archive" else None,
                  "yield_model": "fao33-physics+moa-calibration",
                  "yield_primary": "physics",
                  "interval_source": "moa-loyo" if ri else None, "interval_n": ri["n"] if ri else 0,
                  "interval_kind": ri["kind"] if ri else None, "interval_coverage": ri["crossfit_coverage"] if ri else None,
                  "stress_rules": {"heat_days_min": HEAT_DAYS_MIN, "frost_days_min": FROST_DAYS_MIN, "water_deficit_min": WATER_DEFICIT_MIN},
                  "model_version": "fao33-moa-v1", "backend": None},
        "yield": {"expected_t_ha": round(float(np.median(ys)), 2), "p10": round(float(np.percentile(ys, 10)), 2),
                  "p90": round(float(np.percentile(ys, 90)), 2),
                  "disaster_probability": round(float(np.mean(ys < DISASTER_FRACTION * np.median(ys))), 3),
                  "model_interval": [scen["average"]["yield_lo"], scen["average"]["yield_hi"]],
                  "history": yield_admin.history(crop_key, gov, irrigated),
                  "attainable_t_ha": ATTAINABLE_YIELD[crop_key], "soil_preference": soil_pref},
        "management": mgmt,
        "calibration": cal,
        "scenarios": scen, "stage_risk": stage_prob,
        "irrigation": {"required": irrigated, "dry_mm": scen["dry"]["irrigation_total_mm"], "average_mm": scen["average"]["irrigation_total_mm"],
                       "wet_mm": scen["wet"]["irrigation_total_mm"],
                       "mean_mm": round(float(np.mean(irr_all)), 0), "p10_mm": round(float(np.percentile(irr_all, 10)), 0),
                       "p90_mm": round(float(np.percentile(irr_all, 90)), 0)},
    }


def climate_map() -> dict:
    """Monthly climate normals per governorate (Sep..Aug): the data behind the regional heat map."""
    out = {"months": MONTHS_AGRI, "governorates": {}}
    for g in GOVERNORATES:
        n = monthly_normals(g)
        lat = regions()[g]["lat"]
        tmax, tmin, rain, et0 = [], [], [], []
        for m in MONTHS_AGRI:
            tx, tn = float(n["tmax"][m - 1]), float(n["tmin"][m - 1])
            days = calendar.monthrange(2023, m)[1]
            tmax.append(round(tx, 1))
            tmin.append(round(tn, 1))
            rain.append(round(float(n["rain"][m - 1]), 1))
            et0.append(round(hargreaves_et0(tx, tn, lat, dt.date(2023, m, 15)) * days, 1))
        dry = [round(1 - min(1.0, r / e), 2) if e > 0 else 0.0 for r, e in zip(rain, et0, strict=True)]
        out["governorates"][g] = {"name_ar": regions()[g]["name_ar"], "tmax": tmax, "tmin": tmin, "rain": rain, "et0": et0,
                                  "dryness": dry, "annual_rain": round(float(n["annual_rain"]), 0), "source": n["source"]}
    return out


__all__ = ["plan_season", "YIELD_PRIMARY", "climate_map", "balance_with_schedule", "physics_yield"]
