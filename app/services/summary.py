"""Dashboard summaries and regional context. Only values that exist are returned; nothing is estimated for display."""
from __future__ import annotations

import datetime as dt
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ml.common import SOIL_WATER, crops

from ..models import CropSeason, Farm, SatObservation, SensorReading


def calendar_stage(crop_key: str, planting: dt.date | None, today: dt.date | None = None) -> dict | None:
    """Calendar-based phase from the catalogue's stage durations (not an observation of the crop)."""
    c = crops().get(crop_key)
    if c is None or planting is None:
        return None
    today = today or dt.date.today()
    if today < planting:
        return {"phase": "pre", "days_to_start": (planting - today).days}
    t = (today - planting).days
    acc = 0
    for st, n in (("ini", c.stage_days.ini), ("dev", c.stage_days.dev), ("mid", c.stage_days.mid), ("late", c.stage_days.late)):
        if t < acc + n:
            return {"phase": st, "day_in_season": t, "days_to_harvest": c.total_days - t, "sensitive": st in c.sensitive_stages}
        acc += n
    return {"phase": "done", "day_in_season": t, "days_to_harvest": 0}


def farm_summaries(db: Session) -> list[dict]:
    out = []
    for f in db.scalars(select(Farm).order_by(Farm.id)):
        s = db.scalars(select(CropSeason).where(CropSeason.farm_id == f.id, CropSeason.status.in_(("active", "planned")))
                       .order_by(CropSeason.id.desc())).first()
        sat = db.scalars(select(SatObservation).where(SatObservation.farm_id == f.id, SatObservation.ndvi.is_not(None))
                         .order_by(SatObservation.obs_date.desc())).first()
        sen = db.scalars(select(SensorReading).where(SensorReading.farm_id == f.id).order_by(SensorReading.ts.desc())).first()
        fc, wp = SOIL_WATER.get(f.soil_texture, (None, None))
        out.append({"farm_id": f.id, "soil_fc": fc, "soil_wp": wp,
                    "season": None if s is None else {"id": s.id, "crop": s.crop, "status": s.status, "planting_date": str(s.planting_date) if s.planting_date else None,
                                                      "stage": calendar_stage(s.crop, s.planting_date)},
                    "satellite": None if sat is None else {"date": str(sat.obs_date), "ndvi": sat.ndvi, "ndmi": sat.ndmi, "source": sat.source},
                    "sensor": None if sen is None else {"ts": sen.ts.isoformat(timespec="minutes"), "soil_moisture": sen.soil_moisture, "air_temp_c": sen.air_temp_c,
                                                        "humidity_pct": sen.humidity_pct}})
    return out


_CACHE: dict[str, tuple[float, dict]] = {}
TTL = 3 * 3600
GDD_BASE_C = 5.0


def _gdd(days: list[dict]) -> float:
    return sum(max(0.0, (d["tmax_c"] + d["tmin_c"]) / 2 - GDD_BASE_C) for d in days)


def _archive_stats(gov: str, today: dt.date) -> dict | None:
    from ml import weather_store
    if not weather_store.has_archive(gov):
        return None
    a = weather_store.archive(gov)
    last = max(a)
    y0 = last.year if last.month >= 9 else last.year - 1
    cur = [a[d] for d in sorted(a) if dt.date(y0, 9, 1) <= d <= last]
    if len(cur) < 10:
        return None
    n = len(cur)
    normals = []
    for y in range(y0 - 10, y0):
        days = [a[dt.date(y, 9, 1) + dt.timedelta(days=i)] for i in range(n) if dt.date(y, 9, 1) + dt.timedelta(days=i) in a]
        if len(days) == n:
            normals.append(_gdd(days))
    gdd = _gdd(cur)
    return {"gdd_c_days": round(gdd), "gdd_vs_normal_pct": round((gdd / (sum(normals) / len(normals)) - 1) * 100) if len(normals) >= 3 else None,
            "et0_mean_7d": round(sum(d["et0_mm"] for d in cur[-7:]) / 7, 1), "data_until": str(last)}


def _forecast(lat: float, lon: float) -> dict | None:
    try:
        import httpx
        r = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=6, params={
            "latitude": lat, "longitude": lon, "daily": "precipitation_sum,temperature_2m_min", "forecast_days": 7, "timezone": "auto"})
        r.raise_for_status()
        d = r.json()["daily"]
        rain = [v or 0.0 for v in d["precipitation_sum"]]
        return {"rain_7d_mm": round(sum(rain), 1), "tmin_min_7d": min(v for v in d["temperature_2m_min"] if v is not None)}
    except Exception:
        return None


def regional_context(govs: list[str]) -> dict:
    from ml.data_sources import centroids
    today = dt.date.today()
    cent = centroids()
    out = {}
    for g in govs:
        if g not in cent:
            continue
        hit = _CACHE.get(g)
        if hit and time.time() - hit[0] < TTL:
            out[g] = hit[1]
            continue
        lat, lon = cent[g]
        data = {"archive": _archive_stats(g, today), "forecast": _forecast(lat, lon), "gdd_base_c": GDD_BASE_C}
        _CACHE[g] = (time.time(), data)
        out[g] = data
    return {"as_of": str(today), "governorates": out}
