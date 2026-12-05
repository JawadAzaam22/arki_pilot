"""Static agronomic reference tables (attainable yield, soil preference, climate normals fallback for the suitability map).

IMPORTANT: every number here is an approximate, literature-level assumption. They give the
models a sensible starting point; they are NOT measurements. Each block says what to verify
and against which public source. Replace them with real data as it arrives
(ml.data_sources fetches real weather; ml.online ingests farmer/harvest feedback).
"""
from __future__ import annotations

import math

import numpy as np

from .common import regions

MONTH_RAIN_SHARE = np.array([0.18, 0.15, 0.13, 0.07, 0.03, 0.0, 0.0, 0.0, 0.01, 0.05, 0.14, 0.20])
MONTH_RAIN_SHARE = MONTH_RAIN_SHARE / MONTH_RAIN_SHARE.sum()

def rain_cv(annual_mm: float) -> float:
    return float(np.clip(0.55 - 0.00045 * annual_mm, 0.22, 0.45))


ATTAINABLE_YIELD = {"wheat": 5.0, "barley": 4.0, "maize": 10.0, "cotton": 5.0}

YIELD_SANITY = {
    ("wheat", False): (0.5, 3.0), ("wheat", True): (2.5, 5.5),
    ("barley", False): (0.3, 2.0), ("barley", True): (2.0, 4.5),
    ("maize", True): (4.0, 10.0), ("cotton", True): (2.0, 5.0),
}

SOIL_PREF = {
    "wheat":  {"sand": .35, "sandy_loam": .6, "loam": .9, "silt_loam": 1.0, "clay_loam": 1.0, "clay": .75},
    "barley": {"sand": .45, "sandy_loam": .7, "loam": .95, "silt_loam": 1.0, "clay_loam": .95, "clay": .7},
    "maize":  {"sand": .3, "sandy_loam": .65, "loam": 1.0, "silt_loam": 1.0, "clay_loam": .9, "clay": .6},
    "cotton": {"sand": .3, "sandy_loam": .6, "loam": .95, "silt_loam": 1.0, "clay_loam": 1.0, "clay": .75},
}


def monthly_normals(gov: str) -> dict:
    """Monthly climate normals for a governorate.

    Uses real normals computed from data/external/weather_<gov>.csv when it exists (fetched by
    `python -m ml.pipeline weather`); otherwise the rough static normals in data/regions.yaml (labelled as such; used only for the
    regional suitability map, never to generate weather).
    """
    from . import weather_store
    real = weather_store.path(gov)
    if real.exists():
        import pandas as pd
        df = pd.read_csv(real, parse_dates=["day"])
        g = df.groupby(df["day"].dt.month)
        yrs = max(1, df["day"].dt.year.nunique())
        return {"tmax": g["tmax_c"].mean().reindex(range(1, 13)).to_numpy(),
                "tmin": g["tmin_c"].mean().reindex(range(1, 13)).to_numpy(),
                "rain": (g["rain_mm"].sum() / yrs).reindex(range(1, 13)).to_numpy(),
                "annual_rain": float(df["rain_mm"].sum() / yrs), "source": "open-meteo-archive"}
    r = regions()[gov]
    months = np.arange(1, 13)
    phase = -np.cos(2 * math.pi * ((months - 0.5) * 30.4 - 15) / 365)
    lo, hi = r["winter_tmin_c"] + 8, r["summer_tmax_c"]
    tmax = (hi + lo) / 2 + (hi - lo) / 2 * phase
    tmin = tmax - (11 + 3 * phase)
    return {"tmax": tmax, "tmin": tmin, "rain": MONTH_RAIN_SHARE * r["annual_rain_mm"],
            "annual_rain": float(r["annual_rain_mm"]), "source": "regions.yaml-parametric"}
