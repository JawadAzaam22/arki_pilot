from __future__ import annotations

import datetime as dt
import logging
import os
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CropSeason, Farm, WeatherDaily

log = logging.getLogger("pipeline.weather")
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration"
ARCHIVE_LAG_DAYS = 6
ARCHIVE_MODEL = os.getenv("OPEN_METEO_ARCHIVE_MODEL", "era5_land")


def parse_daily(payload: dict, lat: Optional[float] = None) -> list[dict]:
    """Parse an Open-Meteo daily payload. If ET0 is missing for a day (some models do not provide it) and `lat` is given,
    fall back to Hargreaves from tmax/tmin and flag the row (`et0_src`), so it is never silently mixed with API values."""
    d = payload["daily"]
    out = []
    for i, day in enumerate(d["time"]):
        tmax, tmin = d["temperature_2m_max"][i], d["temperature_2m_min"][i]
        if tmax is None or tmin is None:
            continue
        et0, et0_src = d["et0_fao_evapotranspiration"][i], "api"
        if et0 is None and lat is not None:
            from app.services.et0 import hargreaves_et0
            et0, et0_src = hargreaves_et0(tmax, tmin, lat, dt.date.fromisoformat(day)), "hargreaves"
        out.append({"day": dt.date.fromisoformat(day), "tmax_c": tmax, "tmin_c": tmin,
                    "rain_mm": d["precipitation_sum"][i] or 0.0, "et0_mm": et0, "et0_src": et0_src})
    return out


def fetch_range(lat: float, lon: float, start: dt.date, end: dt.date, today: Optional[dt.date] = None,
                client: Optional[httpx.Client] = None) -> list[dict]:
    today = today or dt.date.today()
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        rows: dict[dt.date, dict] = {}
        arch_end = today - dt.timedelta(days=ARCHIVE_LAG_DAYS)
        if start <= arch_end:
            params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(),
                      "end_date": min(end, arch_end).isoformat(), "daily": DAILY, "timezone": "auto"}
            if ARCHIVE_MODEL:
                params["models"] = ARCHIVE_MODEL
            r = client.get(ARCHIVE, params=params)
            r.raise_for_status()
            tag = f"open-meteo:{ARCHIVE_MODEL or 'best_match'}"
            rows.update({x["day"]: {**x, "src": tag} for x in parse_daily(r.json(), lat)})
        if end > arch_end:
            recent_start = max(start, arch_end + dt.timedelta(days=1))
            past = min(92, max(0, (today - recent_start).days))
            fdays = max(1, min(16, (end - today).days + 1))
            r = client.get(FORECAST, params={"latitude": lat, "longitude": lon, "daily": DAILY, "past_days": past,
                                             "forecast_days": fdays, "timezone": "auto"})
            r.raise_for_status()
            rows.update({x["day"]: {**x, "src": "open-meteo:forecast"} for x in parse_daily(r.json(), lat) if recent_start <= x["day"] <= end})
        return [rows[k] for k in sorted(rows)]
    finally:
        if own:
            client.close()


def upsert(db: Session, farm_id: int, rows: list[dict], today: dt.date, source: str = "open-meteo") -> int:
    existing = {w.day: w for w in db.scalars(select(WeatherDaily).where(WeatherDaily.farm_id == farm_id))}
    for r in rows:
        w = existing.get(r["day"]) or WeatherDaily(farm_id=farm_id, day=r["day"])
        w.tmax_c, w.tmin_c, w.rain_mm, w.et0_mm = r["tmax_c"], r["tmin_c"], r["rain_mm"], r["et0_mm"]
        src = r.get("src", source)
        if r.get("et0_src") == "hargreaves":
            src += "+et0-hargreaves"
        w.is_forecast, w.source = r["day"] > today, src[:40]
        if w.id is None:
            db.add(w)
    db.commit()
    return len(rows)


def refresh_farm(db: Session, farm: Farm, days_back: Optional[int] = None) -> int:
    today = dt.date.today()
    season = db.scalars(select(CropSeason).where(CropSeason.farm_id == farm.id, CropSeason.status == "active")).first()
    if days_back is not None:
        start = today - dt.timedelta(days=days_back)
    elif season and season.planting_date:
        start = season.planting_date - dt.timedelta(days=5)
    else:
        start = today - dt.timedelta(days=90)
    rows = fetch_range(farm.centroid_lat, farm.centroid_lon, start, today + dt.timedelta(days=7), today)
    log.info("farm %s: %d weather rows", farm.id, len(rows))
    return upsert(db, farm.id, rows, today)
