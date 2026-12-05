"""Season card (R2): everything the system knows about one farm's current season, on one screen.

Pure aggregation: it reads what the other services already stored (context, predictions, irrigation, yield records); it never
computes a new model output, so the card cannot disagree with the individual tabs.
"""
from __future__ import annotations

import datetime as dt

from ml import eligibility
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import CropSeason, Farm, IrrigationEvent, Prediction, YieldRecord
from . import context as C
from . import soils
from .catalog import STAGE_AR, all_regions

KIND_AR = {"suitability": "ملاءمة المحاصيل", "crop": "فحص المحصول", "stress": "كشف الإجهاد", "irrigation": "إرشاد الري",
           "yield": "تقدير الإنتاج", "validation": "التحقق"}


def _latest_predictions(db: Session, farm_id: int) -> dict:
    out: dict = {}
    for p in db.scalars(select(Prediction).where(Prediction.farm_id == farm_id).order_by(Prediction.id.desc()).limit(60)):
        if p.kind in out:
            continue
        pl = p.payload or {}
        out[p.kind] = {"kind_ar": KIND_AR.get(p.kind, p.kind), "day": str(p.day), "prediction_id": p.id, "action": pl.get("action"),
                       "confidence_label": pl.get("confidence_label"), "available": pl.get("available", True),
                       "alert": bool(pl.get("alert")), "model_version": p.model_version}
    return out


def build(db: Session, farm_id: int) -> dict | None:
    ctx = C.load_context(db, farm_id)
    if ctx is None:
        return None
    farm, season, crop = ctx.farm, ctx.season, ctx.crop
    bal = C.water_state(ctx) if season and crop else None
    q = C.quality(ctx, bal)
    soil_name, _hint = soils.SOIL_INFO.get(farm.soil_texture, (farm.soil_texture, ""))
    notes = [soils.SOIL_FEATURES.get(k, k) for k in (farm.soil_notes or "").split(",") if k]
    card: dict = {
        "farm": {"id": farm.id, "name": farm.name, "area_ha": farm.area_ha, "governorate": farm.governorate,
                 "governorate_ar": (all_regions().get(farm.governorate or "") or {}).get("name_ar"),
                 "irrigated": bool(farm.is_irrigated), "soil_ar": soil_name, "soil_features_ar": notes},
        "season": None, "eligibility": None, "water": None, "irrigation": None, "predictions": _latest_predictions(db, farm_id),
        "data": {"last_weather": str(q["last_weather"]) if q["last_weather"] else None, "last_sat": str(q["last_sat"]) if q["last_sat"] else None,
                 "last_sensor": str(q["last_sensor"]) if q["last_sensor"] else None, "weather_fresh": q["weather_fresh"],
                 "sat_fresh": q["sat_fresh"], "sensor_fresh": q["sensor_fresh"], "synthetic": q["synthetic"],
                 "weather_source": sorted({w.source for w in ctx.weather if not w.is_forecast})[:3]},
        "gaps": [], "history": [],
    }
    if q["synthetic"]:
        card["gaps"].append("⚠️ البيانات تجريبية (synthetic) — لأغراض العرض فقط")
    if not q["sat_fresh"]:
        card["gaps"].append("لا قراءة قمر صناعي حديثة (آخر 15 يوماً)")
    if not q["weather_fresh"]:
        card["gaps"].append("الطقس غير محدَّث (آخر 3 أيام)")
    if season and crop:
        days = (ctx.today - season.planting_date).days if season.planting_date else None
        now = next((r for r in reversed(bal["rows"]) if not r["is_forecast"] and r["day"] <= ctx.today), None) if bal else None
        card["season"] = {"id": season.id, "crop": crop.key, "crop_ar": crop.name_ar, "kind": crop.kind, "status": season.status,
                          "planting_date": str(season.planting_date) if season.planting_date else None, "days_since_planting": days,
                          "stage_ar": STAGE_AR.get(now["stage"]) if now else None}
        e = eligibility.evaluate(crop.key, farm.governorate, bool(farm.is_irrigated))
        card["eligibility"] = {"status": e["status"], "status_ar": e["status_ar"], "reason_ar": e["reason_ar"]}
        if now:
            card["water"] = {"depletion_mm": round(now["dr"], 1), "taw_mm": round(now["taw"], 1), "raw_mm": round(now["raw"], 1),
                             "ks": round(now["ks"], 2), "moisture_m3m3": round(now["theta"], 3), "stressed": now["dr"] >= now["raw"],
                             "season_rain_mm": round(sum(r["rain_eff"] for r in bal["rows"] if not r["is_forecast"]), 1),
                             "season_etc_mm": round(sum(r["etc"] for r in bal["rows"] if not r["is_forecast"]), 1)}
        if not q["irrigation_logged"] and farm.is_irrigated:
            card["gaps"].append("أرض مروية بلا سجل ري: التقديرات قد تبالغ في العطش")
        if not q["sensor_fresh"]:
            card["gaps"].append("لا قراءة حساس حديثة: الميزان المائي نظري فقط")
    ev = db.scalars(select(IrrigationEvent).where(IrrigationEvent.farm_id == farm_id).order_by(IrrigationEvent.day.desc()).limit(5)).all()
    total = db.scalar(select(func.coalesce(func.sum(IrrigationEvent.mm), 0.0)).where(IrrigationEvent.farm_id == farm_id))
    card["irrigation"] = {"total_mm": round(float(total or 0), 1), "last_events": [{"day": str(x.day), "mm": x.mm} for x in ev]}
    for s in db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id).order_by(CropSeason.id.desc()).limit(8)):
        yr = db.scalars(select(YieldRecord).where(YieldRecord.season_id == s.id).order_by(YieldRecord.id.desc())).first()
        card["history"].append({"season_id": s.id, "crop": s.crop, "status": s.status,
                                "planting_date": str(s.planting_date) if s.planting_date else None,
                                "harvest_date": str(s.harvest_date) if s.harvest_date else None,
                                "predicted_t_ha": yr.predicted_t_ha if yr else None, "actual_t_ha": yr.actual_t_ha if yr else None})
    return card


def overview(db: Session) -> dict:
    """Counts across all registered lands: how many lands, how much area, which crops are active."""
    farms = db.scalars(select(Farm)).all()
    by_crop: dict = {}
    for s in db.scalars(select(CropSeason).where(CropSeason.status == "active")):
        f = db.get(Farm, s.farm_id)
        c = by_crop.setdefault(s.crop, {"lands": 0, "area_ha": 0.0})
        c["lands"] += 1
        c["area_ha"] = round(c["area_ha"] + (f.area_ha if f else 0.0), 2)
    harvested = db.scalar(select(func.count()).select_from(CropSeason).where(CropSeason.status == "harvested"))
    return {"lands": len(farms), "area_ha": round(sum(f.area_ha for f in farms), 2), "active_crops": by_crop,
            "harvested_seasons": int(harvested or 0), "as_of": str(dt.date.today())}
