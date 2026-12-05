from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CropSeason, Farm, IrrigationEvent, SatObservation, SensorReading, WeatherDaily
from . import water_balance as wb
from .catalog import CropSpec, get_crop
from .et0 import hargreaves_et0


@dataclass
class FarmContext:
    db: Session
    farm: Farm
    today: dt.date
    season: Optional[CropSeason]
    crop: Optional[CropSpec]
    weather: list[WeatherDaily]
    sat: list[SatObservation]
    sensors: list[SensorReading]
    irrigation: list[IrrigationEvent]
    _cache: dict = field(default_factory=dict)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def load_context(db: Session, farm_id: int, today: Optional[dt.date] = None) -> Optional[FarmContext]:
    farm = db.get(Farm, farm_id)
    if not farm:
        return None
    today = today or dt.date.today()
    season = db.scalars(
        select(CropSeason).where(CropSeason.farm_id == farm_id, CropSeason.status == "active")
        .order_by(CropSeason.id.desc())
    ).first()
    crop = get_crop(season.crop) if season else None
    start = (season.planting_date if season and season.planting_date else today - dt.timedelta(days=120))
    start = start - dt.timedelta(days=5)
    def q(model, column):
        return db.scalars(select(model).where(model.farm_id == farm_id, column >= start).order_by(column)).all()
    return FarmContext(
        db=db, farm=farm, today=today, season=season, crop=crop,
        weather=q(WeatherDaily, WeatherDaily.day),
        sat=q(SatObservation, SatObservation.obs_date),
        sensors=db.scalars(
            select(SensorReading).where(SensorReading.farm_id == farm_id,
                                        SensorReading.ts >= dt.datetime.combine(start, dt.time()))
            .order_by(SensorReading.ts)).all(),
        irrigation=q(IrrigationEvent, IrrigationEvent.day),
    )


def _days(ctx: FarmContext, start: dt.date) -> tuple[list[wb.Day], int]:
    by_day = {w.day: w for w in ctx.weather if w.day >= start and w.tmax_c is not None and w.tmin_c is not None}
    if not by_day:
        return [], 0
    out, gaps, prev = [], 0, None
    d, last = min(by_day), max(by_day)
    while d <= last:
        w = by_day.get(d)
        if w is None:
            gaps += 1
            cur = wb.Day(d, prev.et0, 0.0, d > ctx.today)
        else:
            et0 = w.et0_mm if w.et0_mm is not None else hargreaves_et0(w.tmax_c, w.tmin_c, ctx.farm.centroid_lat, d)
            cur = wb.Day(d, et0, w.rain_mm or 0.0, bool(w.is_forecast) or d > ctx.today)
        out.append(cur)
        prev = cur
        d += dt.timedelta(days=1)
    return out, gaps


def sensor_anchors(ctx: FarmContext) -> dict[dt.date, float]:
    daily: dict[dt.date, float] = {}
    for r in ctx.sensors:
        if r.soil_moisture is not None and 0.02 < r.soil_moisture <= 0.65:
            daily[r.ts.date()] = r.soil_moisture
    return daily


def water_state(ctx: FarmContext, use_sensors: bool = True) -> Optional[dict]:
    key = ("wb", use_sensors)
    if key in ctx._cache:
        return ctx._cache[key]
    res = None
    if ctx.season and ctx.crop:
        planting = ctx.season.planting_date
        field_crop = ctx.crop.kind == "field"
        if not (field_crop and planting is None):
            start = planting if field_crop else ctx.today - dt.timedelta(days=90)
            days, gaps = _days(ctx, start)
            if field_crop:
                days = [d for d in days if d.day >= planting]
            if days:
                partial = field_crop and days[0].day > planting + dt.timedelta(days=2)
                anchors = sensor_anchors(ctx) if use_sensors else {}
                irr = {}
                for e in ctx.irrigation:
                    irr[e.day] = irr.get(e.day, 0.0) + e.mm
                rows = wb.run_balance(ctx.crop, ctx.farm.soil_texture, planting, days, irr, anchors)
                res = {"rows": rows, "gaps": gaps, "partial": partial, "anchors_used": sum(r["anchored"] for r in rows)}
    ctx._cache[key] = res
    return res


def quality(ctx: FarmContext, bal: Optional[dict]) -> dict:
    obs_w = [w for w in ctx.weather if not w.is_forecast and w.day <= ctx.today]
    last_w = max((w.day for w in obs_w), default=None)
    last_sat = max((s.obs_date for s in ctx.sat if s.ndvi is not None), default=None)
    last_sensor = max((r.ts for r in ctx.sensors if r.soil_moisture is not None), default=None)
    sources = set()
    if obs_w:
        sources |= {w.source for w in obs_w}
    sources |= {s.source for s in ctx.sat}
    sources |= {r.source for r in ctx.sensors if r.source != "device"}
    return {
        "weather_fresh": bool(last_w and (ctx.today - last_w).days <= 3),
        "sat_fresh": bool(last_sat and (ctx.today - last_sat).days <= 15),
        "sensor_fresh": bool(last_sensor and (utcnow() - last_sensor).total_seconds() <= 48 * 3600),
        "irrigation_logged": bool(ctx.irrigation),
        "last_weather": last_w, "last_sat": last_sat, "last_sensor": last_sensor,
        "gaps": bal["gaps"] if bal else 0, "partial": bal["partial"] if bal else False,
        "synthetic": any("synthetic" in s for s in sources),
    }


def data_as_of(q: dict) -> str:
    parts = []
    if q["last_weather"]:
        parts.append(f"طقس: {q['last_weather']}")
    if q["last_sat"]:
        parts.append(f"قمر صناعي: {q['last_sat']}")
    if q["last_sensor"]:
        parts.append(f"حساس: {q['last_sensor']:%Y-%m-%d %H:%M} UTC")
    return " | ".join(parts) or "لا بيانات"
