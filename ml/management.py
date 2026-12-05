"""Management modifiers for the season plan: seeding rate and sowing delay (DRAFT, assumption-based).

WHY a separate layer: the data we can obtain (FAO/WFP governorate yields, FAOSTAT) are aggregated, so a model cannot LEARN
the effect of seeding rate or sowing date from them. These effects therefore enter as explicit, documented response
curves that multiply the water-balance yield. Every number below is an ASSUMPTION to be replaced by values from
published trials (see docs/DATA_NEEDS.md, list M1-M3) -- each carries `assumption: True` in the output.

* seed_factor: 1.0 at the optimum rate, lower for too little (poor stand) and for too much (competition for water; the
  penalty is larger under rainfed conditions). No input -> factor 1.0 (behaviour unchanged).
* sowing_delay_factor: 1.0 inside the usual planting window, then a linear loss per day of delay (capped). The water
  balance already captures weather effects of a later sowing; this term represents the part not modelled (shorter
  effective season, later heading) and must be calibrated so that the two do not double count.
"""
from __future__ import annotations

import datetime as dt

WHEAT_SEED = {"irrigated": 250.0, "zone1": 200.0, "zone2": 150.0}
BARLEY_SEED = 128.0
COTTON_SEED = 50.0
MAIZE_SEED = 27.5
SEED_SOURCES = {"wheat": "S13 Table 31", "maize": "S14 section 8-3", "barley": "S19 derived (seed need / planned area)", "cotton": "S18 section 5-2"}
SEED_K_LOW = 0.60
SEED_K_HIGH = {False: 0.80, True: 0.40}
SEED_FLOOR = 0.50
SEED_RATE_BOUNDS = (0.25, 3.0)

DELAY_LOSS_PER_DAY = 0.004
DELAY_CAP = 0.50
MAX_DELAY_DAYS = 150


def _zone_of(gov: str | None) -> int | None:
    try:
        from . import eligibility
        zi = eligibility.zone_info(gov)
        return int(zi["primary"]) if zi and zi.get("primary") else None
    except Exception:
        return None


def seed_optimum(crop_key: str, irrigated: bool, gov: str | None = None) -> float | None:
    if crop_key == "wheat":
        if irrigated:
            return WHEAT_SEED["irrigated"]
        z = _zone_of(gov)
        return WHEAT_SEED["zone1"] if z is not None and z <= 1 else WHEAT_SEED["zone2"]
    if crop_key == "maize":
        return MAIZE_SEED if irrigated else None
    if crop_key == "barley":
        return BARLEY_SEED
    if crop_key == "cotton":
        return COTTON_SEED if irrigated else None
    return None


def seed_rate_valid(crop_key: str, irrigated: bool, rate: float, gov: str | None = None) -> bool:
    opt = seed_optimum(crop_key, irrigated, gov)
    if opt is None:
        return True
    lo, hi = SEED_RATE_BOUNDS
    return lo * opt <= rate <= hi * opt


def seed_factor(crop_key: str, irrigated: bool, rate_kg_ha: float | None, gov: str | None = None) -> dict:
    opt = seed_optimum(crop_key, irrigated, gov)
    if rate_kg_ha is None:
        return {"factor": 1.0, "rate_kg_ha": None, "optimum_kg_ha": opt, "status": "not_provided", "assumption": True}
    if opt is None:
        return {"factor": 1.0, "rate_kg_ha": round(rate_kg_ha, 1), "optimum_kg_ha": None, "status": "not_modelled_for_crop",
                "assumption": True}
    x = (rate_kg_ha - opt) / opt
    k = SEED_K_LOW if x < 0 else SEED_K_HIGH[bool(irrigated)]
    f = max(SEED_FLOOR, 1.0 - k * x * x)
    status = "near_optimum" if abs(x) <= 0.15 else "below_optimum" if x < 0 else "above_optimum"
    return {"factor": round(f, 4), "rate_kg_ha": round(rate_kg_ha, 1), "optimum_kg_ha": opt, "status": status,
            "optimum_source": SEED_SOURCES.get(crop_key), "assumption": True}


def days_after_window(planting: dt.date, planting_months: list[int]) -> int:
    """Days since the usual planting window closed. 0 inside the window, and 0 when the date is closer to the NEXT window
    opening than to the last closing (i.e. it is 'early', not 'late'). The window is the set of calendar months in
    `planting_months` (it may wrap the year end)."""
    months = set(planting_months)
    if planting.month in months:
        return 0
    late = early = None
    for k in range(1, 367):
        if late is None and (planting - dt.timedelta(days=k)).month in months:
            late = k
        if early is None and (planting + dt.timedelta(days=k)).month in months:
            early = k
        if late is not None and early is not None:
            break
    if late is None:
        return 0
    if early is not None and early < late:
        return 0
    return late


def sowing_delay_factor(planting: dt.date, planting_months: list[int]) -> dict:
    late = days_after_window(planting, planting_months)
    if late <= 0 or late > MAX_DELAY_DAYS:
        return {"factor": 1.0, "days_after_window": max(late, 0), "assumption": True}
    f = max(1.0 - DELAY_CAP, 1.0 - DELAY_LOSS_PER_DAY * late)
    return {"factor": round(f, 4), "days_after_window": late, "assumption": True}


def management(crop_key: str, irrigated: bool, planting: dt.date, planting_months: list[int], seed_rate_kg_ha: float | None,
               gov: str | None = None) -> dict:
    s = seed_factor(crop_key, irrigated, seed_rate_kg_ha, gov)
    d = sowing_delay_factor(planting, planting_months)
    return {"seed": s, "sowing_delay": d, "combined_factor": round(s["factor"] * d["factor"], 4)}
