"""Adapters: FarmContext (DB objects) -> the plain structures the ml package works on."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from ..models import SatObservation
from .context import FarmContext, water_state


def balance_rows(ctx: FarmContext, use_sensors: bool = True) -> list[dict]:
    bal = water_state(ctx, use_sensors)
    return bal["rows"] if bal else []


def weather_rows(ctx: FarmContext) -> list[dict]:
    """Observed daily weather; days with a missing tmax/tmin are filled by MICE (ml.cleaning) instead of being dropped."""
    obs = [w for w in ctx.weather if not w.is_forecast and w.day <= ctx.today]
    rows = [{"day": w.day, "tmax_c": w.tmax_c, "tmin_c": w.tmin_c, "rain_mm": w.rain_mm or 0.0} for w in obs]
    gaps = sum(1 for r in rows if r["tmax_c"] is None or r["tmin_c"] is None)
    if gaps and len(rows) - gaps >= 10:
        try:
            import pandas as pd

            from ml.cleaning import WEATHER_BOUNDS, mice_impute
            df = mice_impute(pd.DataFrame(rows).drop(columns="day"), ["tmax_c", "tmin_c", "rain_mm"], bounds=WEATHER_BOUNDS)
            for r, (tx, tn) in zip(rows, zip(df["tmax_c"], df["tmin_c"], strict=True), strict=True):
                r["tmax_c"], r["tmin_c"] = float(tx), float(tn)
        except Exception:
            pass
    return [r for r in rows if r["tmax_c"] is not None and r["tmin_c"] is not None]


def sat_tuples(ctx: FarmContext) -> list[tuple]:
    return [(s.obs_date, s.ndvi, s.ndmi) for s in ctx.sat if s.ndvi is not None]


def agri_year_start(today: dt.date) -> dt.date:
    return dt.date(today.year if today.month >= 9 else today.year - 1, 9, 1)


def agri_year_obs(ctx: FarmContext) -> list[tuple]:
    """All clear satellite scenes of the current agricultural year (1 Sep .. today), for DTW crop classification."""
    start = agri_year_start(ctx.today)
    rows = ctx.db.scalars(select(SatObservation).where(SatObservation.farm_id == ctx.farm.id, SatObservation.obs_date >= start,
                                                      SatObservation.obs_date <= ctx.today).order_by(SatObservation.obs_date)).all()
    return [(r.obs_date, r.ndvi, r.ndmi) for r in rows if r.ndvi is not None]
