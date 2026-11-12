from __future__ import annotations

import datetime as dt
import math
import random

from sqlalchemy.orm import Session

from app.models import CropSeason, Farm, SatObservation, SensorReading, WeatherDaily
from app.services import context as C
from app.services.catalog import get_crop, get_region
from app.services.crop_check import expected_ndvi
from app.services.et0 import hargreaves_et0

MONTH_RAIN_SHARE = [0.18, 0.15, 0.13, 0.07, 0.03, 0, 0, 0, 0.01, 0.05, 0.14, 0.20]
_TOT = sum(MONTH_RAIN_SHARE)


def _weather_day(rng: random.Random, region: dict, lat: float, d: dt.date) -> dict:
    j = d.timetuple().tm_yday
    lo, hi = region["winter_tmin_c"] + 8, region["summer_tmax_c"]
    season = -math.cos(2 * math.pi * (j - 15) / 365)
    tmax = (hi + lo) / 2 + (hi - lo) / 2 * season + rng.gauss(0, 2.0)
    tmin = tmax - (11 + 3 * season) + rng.gauss(0, 1.0)
    share = MONTH_RAIN_SHARE[d.month - 1] / _TOT
    month_days = 30.4
    p_wet = min(0.6, share * region["annual_rain_mm"] / 8.0 / month_days)
    rain = round(rng.expovariate(1 / 8.0), 1) if rng.random() < p_wet else 0.0
    return {"tmax": tmax, "tmin": tmin, "rain": rain, "et0": hargreaves_et0(tmax, tmin, lat, d) * rng.uniform(0.95, 1.05)}


def populate(db: Session, farm: Farm, planting: dt.date, crop_key: str, seed: int | None = None,
             stress_dip: bool = False, with_sensor: bool = False) -> None:
    rng = random.Random(seed if seed is not None else farm.id)
    region = get_region(farm.governorate) or {"annual_rain_mm": 350, "summer_tmax_c": 37, "winter_tmin_c": 1}
    crop = get_crop(crop_key)
    today = dt.date.today()
    d = planting - dt.timedelta(days=5)
    while d <= today + dt.timedelta(days=7):
        w = _weather_day(rng, region, farm.centroid_lat, d)
        db.add(WeatherDaily(farm_id=farm.id, day=d, tmax_c=round(w["tmax"], 1), tmin_c=round(w["tmin"], 1),
                            rain_mm=w["rain"], et0_mm=round(w["et0"], 2), is_forecast=d > today, source="synthetic"))
        d += dt.timedelta(days=1)
    if crop.kind == "field":
        d = planting + dt.timedelta(days=2)
        while d <= today:
            if rng.random() > 0.35:
                t = (d - planting).days
                v = expected_ndvi(crop, t) + rng.gauss(0, 0.04)
                if stress_dip and (today - d).days <= 14:
                    v -= 0.12
                v = max(0.05, min(0.95, v))
                db.add(SatObservation(farm_id=farm.id, obs_date=d, ndvi=round(v, 3),
                                      ndmi=round(0.45 * v - 0.02 + rng.gauss(0, 0.02) - (0.08 if stress_dip and (today - d).days <= 14 else 0), 3),
                                      valid_fraction=round(rng.uniform(0.6, 1.0), 2), source="synthetic"))
            d += dt.timedelta(days=rng.choice([4, 5, 5, 6]))
    db.commit()
    if with_sensor:
        _sensor_series(db, farm, crop, planting, rng)


def _sensor_series(db: Session, farm: Farm, crop, planting, rng, days: int = 25) -> None:
    ctx = C.load_context(db, farm.id)
    ctx.season = CropSeason(farm_id=farm.id, crop=crop.key, planting_date=planting)
    ctx.crop = crop
    bal = C.water_state(ctx, use_sensors=False)
    if not bal:
        return
    today = dt.date.today()
    for r in bal["rows"]:
        if not r["is_forecast"] and (today - r["day"]).days < days:
            theta = max(0.03, min(0.6, r["theta"] + rng.gauss(0, 0.015)))
            db.add(SensorReading(device_id="demo-node-01", farm_id=farm.id,
                                 ts=dt.datetime.combine(r["day"], dt.time(10, 0)), soil_moisture=round(theta, 3),
                                 air_temp_c=None, humidity_pct=None, rain_mm=None, source="synthetic"))
    db.commit()
