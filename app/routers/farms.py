import datetime as dt
import csv
import io

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import CropSeason, Farm, IrrigationEvent, Prediction, YieldRecord
from ..schemas import FarmCreate, FarmOut, HarvestIn, IrrigationIn, SeasonCreate, SeasonOut
from ..services import context as C
from ..services.catalog import all_crops, all_regions, get_crop
from ..services import soils
from ..services.geo import polygon_stats
from ..services.water_balance import SOIL_WATER

router = APIRouter()


@router.get("/meta/catalog")
def catalog():
    return {
        "crops": [{"key": c.key, "name_ar": c.name_ar, "kind": c.kind, "planting_months": c.planting_months,
                   "irrigation_required": c.irrigation_required, "heat_threshold_c": c.heat_threshold_c,
                   "frost_threshold_c": c.frost_threshold_c} for c in all_crops().values()],
        "regions": [{"key": k, "name_ar": v["name_ar"], "lat": v["lat"], "lon": v["lon"]} for k, v in all_regions().items()],
        "soils": list(SOIL_WATER),
        "soil_options": soils.soil_options(),
        "soil_features": soils.feature_options(),
    }


class BoundaryIn(BaseModel):
    filename: str = ""
    text: str
    mode: str = "file"


@router.post("/meta/parse-boundary")
def parse_boundary_endpoint(payload: BoundaryIn):
    """Parse an uploaded GeoJSON/KML (or manual coordinates) into a validated polygon + area. Nothing is saved."""
    from ..services import boundary_import as B
    try:
        geom = B.parse_manual_coordinates(payload.text) if payload.mode == "manual" else B.parse_boundary(payload.text.encode("utf-8"), payload.filename)
        return {"geometry": geom, **polygon_stats(geom)}
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, f"تعذّرت قراءة الحدود: {e}") from e
    except Exception as e:
        raise HTTPException(422, f"ملف الحدود غير صالح: {e}") from e


@router.get("/meta/suggest-crops")
def suggest_crops(governorate: str, irrigated: bool = False, soil_texture: str = "loam"):
    """Crop ranking for a land that is not saved yet (used by the 'suggest a crop' button in the add-land flow)."""
    from ml import eligibility, fuzzy
    if governorate not in all_regions():
        raise HTTPException(422, f"محافظة غير مدعومة: {governorate}")
    if soil_texture not in SOIL_WATER:
        raise HTTPException(422, f"قوام تربة غير مدعوم: {soil_texture}")
    ranked = []
    for k, c in all_crops().items():
        if c.kind != "field":
            continue
        f = fuzzy.evaluate(k, governorate, irrigated, soil_texture)
        el = eligibility.evaluate(k, governorate, irrigated)
        ranked.append({"crop": k, "name_ar": c.name_ar, "score": f["score"], "limiting_factor": f["limiting_factor"],
                       "limiting_factor_ar": fuzzy.FACTOR_AR[f["limiting_factor"]], "eligibility": el["status"],
                       "eligibility_ar": el["status_ar"], "planting_months": c.planting_months})
    ranked.sort(key=lambda x: (eligibility.ORDER[x["eligibility"]], -x["score"]))
    return {"ranking": ranked}


@router.get("/meta/yield-history")
def yield_history(crop: str, governorate: str, irrigated: bool = False):
    from ml import yield_admin
    return yield_admin.history(crop, governorate, irrigated)


@router.get("/meta/climate-map")
def climate_map():
    """Monthly climate per governorate (Sep..Aug): data for the regional heat map."""
    from ml import planner
    return planner.climate_map()


@router.get("/meta/soil-lookup")
def soil_lookup(lat: float, lon: float):
    """Soil texture estimate from SoilGrids for a point (needs internet). The farmer can always override it."""
    from pipeline import soilgrids
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(422, "إحداثيات غير صالحة")
    try:
        return soilgrids.fetch_texture(lat, lon)
    except soilgrids.SoilLookupError as e:
        raise HTTPException(502, f"تعذّر جلب التربة من SoilGrids: {e}") from e


@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    """Per-land current season (calendar phase), latest satellite scene and latest sensor reading -- only what exists."""
    from ..services import summary as SM
    return SM.farm_summaries(db)


@router.get("/meta/regional-context")
def regional_context(governorates: str):
    from ..services import summary as SM
    return SM.regional_context([g for g in governorates.split(",") if g])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    from ..services import season_card
    return season_card.overview(db)


@router.get("/{farm_id}/plan")
def season_plan(farm_id: int, crop: str, planting_date: dt.date, seed_kg: float | None = None,
                seed_quantity: float | None = None, seed_unit: str | None = None, db: Session = Depends(get_db)):
    """Phase 1: season-ahead plan (yield, irrigation, stress risk, climate calendar). Needs no observations and no season record;
    the planting date may be in the future."""
    from ..services import season_plan as SP
    farm = db.get(Farm, farm_id)
    if farm is None:
        raise HTTPException(404, "الأرض غير موجودة")
    if not farm.governorate:
        raise HTTPException(422, "حدّد محافظة الأرض أولاً")
    spec = get_crop(crop)
    if spec is None:
        raise HTTPException(422, f"محصول غير مدعوم: {crop}")
    if spec.kind != "field":
        raise HTTPException(422, "التخطيط متاح للمحاصيل الحقلية فقط")
    today = dt.date.today()
    if not (today - dt.timedelta(days=365) <= planting_date <= today + dt.timedelta(days=730)):
        raise HTTPException(422, "تاريخ الزراعة خارج النطاق المسموح (سنة للخلف وسنتان للأمام)")
    quantity = seed_quantity if seed_quantity is not None else seed_kg
    if quantity is not None and quantity <= 0:
        raise HTTPException(422, "كمية البذار يجب أن تكون موجبة")
    if seed_unit not in (None, "kg", "kg/ha"):
        raise HTTPException(422, "وحدة البذار يجب أن تكون kg أو kg/ha")
    unit = seed_unit or ("kg" if seed_kg is not None else None)
    rate = quantity if unit == "kg/ha" else ((quantity / farm.area_ha) if quantity is not None and farm.area_ha else None)
    season = db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id, CropSeason.crop == crop,
                                                CropSeason.planting_date == planting_date)
                        .order_by(CropSeason.id.desc())).first()
    if season is not None and quantity is not None:
        season.seed_quantity = quantity
        season.seed_unit = unit
        db.commit()
    from ml.weather_store import WeatherArchiveMissing
    try:
        result = SP.build(gov=farm.governorate, crop=crop, soil=farm.soil_texture, irrigated=bool(farm.is_irrigated), planting=planting_date,
                          seed_rate_kg_ha=rate)
        from ..services import snapshots
        snapshots.log_plan(db, farm, crop, planting_date, result)
        return result
    except WeatherArchiveMissing as e:
        raise HTTPException(424, {"code": "weather_archive_missing", "gov": e.gov, "message": "أرشيف الطقس الفعلي غير منزَّل لهذه المحافظة"}) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{farm_id}/season-card")
def season_card_endpoint(farm_id: int, db: Session = Depends(get_db)):
    from ..services import season_card
    card = season_card.build(db, farm_id)
    if card is None:
        raise HTTPException(404, "الأرض غير موجودة")
    return card


@router.post("", response_model=FarmOut)
def create_farm(payload: FarmCreate, db: Session = Depends(get_db)):
    if payload.governorate and payload.governorate not in all_regions():
        raise HTTPException(422, f"محافظة غير مدعومة: {payload.governorate}")
    if payload.soil_texture not in SOIL_WATER:
        raise HTTPException(422, f"قوام تربة غير مدعوم: {payload.soil_texture}")
    try:
        st = polygon_stats(payload.geometry)
        st = {k: st[k] for k in ("area_ha", "centroid_lat", "centroid_lon")}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    try:
        notes = soils.clean_features(payload.soil_notes)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    farm = Farm(name=payload.name, geometry=payload.geometry, is_irrigated=payload.is_irrigated,
                governorate=payload.governorate, soil_texture=payload.soil_texture, soil_notes=notes or None, **st)
    db.add(farm)
    db.commit()
    return farm


@router.get("", response_model=list[FarmOut])
def list_farms(db: Session = Depends(get_db)):
    return db.scalars(select(Farm).order_by(Farm.id)).all()


@router.get("/{farm_id}/report.csv")
def export_farm_report(farm_id: int, db: Session = Depends(get_db)):
    """Export a traceable field/season/prediction summary as UTF-8 CSV."""
    farm = db.get(Farm, farm_id)
    if farm is None:
        raise HTTPException(404, "الأرض غير موجودة")
    seasons = db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id).order_by(CropSeason.id)).all()
    predictions = db.scalars(select(Prediction).where(Prediction.farm_id == farm_id).order_by(Prediction.created_at)).all()
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["record_type", "farm_id", "farm_name", "area_ha", "governorate", "soil_texture", "crop", "planting_date", "harvest_date", "status", "prediction_kind", "prediction_date", "action", "reason", "sources", "evidence_strength", "model_version", "limitations"])
    for season in seasons:
        writer.writerow(["season", farm.id, farm.name, farm.area_ha, farm.governorate or "", farm.soil_texture,
                         season.crop, season.planting_date or "", season.harvest_date or "", season.status,
                         "", "", "", "", "", "", "", ""])
    for prediction in predictions:
        payload = prediction.payload or {}
        writer.writerow(["prediction", farm.id, farm.name, farm.area_ha, farm.governorate or "", farm.soil_texture,
                         "", "", "", "", prediction.kind, prediction.day, payload.get("action", ""),
                         payload.get("reason", ""), " | ".join(payload.get("sources", [])), payload.get("confidence", ""),
                         prediction.model_version, " | ".join(payload.get("limitations", []))])
    content = "\ufeff" + buffer.getvalue()
    return StreamingResponse(iter([content.encode("utf-8")]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="agripilot_farm_{farm_id}_report.csv"'})


@router.get("/{farm_id}", response_model=FarmOut)
def get_farm(farm_id: int, db: Session = Depends(get_db)):
    farm = db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "الأرض غير موجودة")
    return farm


@router.post("/{farm_id}/seasons", response_model=SeasonOut)
def create_season(farm_id: int, payload: SeasonCreate, db: Session = Depends(get_db)):
    if not db.get(Farm, farm_id):
        raise HTTPException(404, "الأرض غير موجودة")
    crop = get_crop(payload.crop)
    if not crop:
        raise HTTPException(422, f"محصول غير معروف: {payload.crop}")
    if crop.kind == "field" and payload.planting_date is None:
        raise HTTPException(422, "تاريخ الزراعة مطلوب للمحاصيل الحقلية")
    future = bool(payload.planting_date and payload.planting_date > dt.date.today())
    for old in db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id, CropSeason.status.in_(("active", "planned")))):
        old.status = "closed"
    s = CropSeason(farm_id=farm_id, crop=payload.crop, planting_date=payload.planting_date,
                   status="planned" if future else "active",
                   seed_quantity=payload.seed_quantity,
                   seed_unit=payload.seed_unit)
    db.add(s)
    db.commit()
    return s


@router.get("/{farm_id}/seasons", response_model=list[SeasonOut])
def list_seasons(farm_id: int, db: Session = Depends(get_db)):
    today = dt.date.today()
    for p in db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id, CropSeason.status == "planned")):
        if p.planting_date and p.planting_date <= today:
            p.status = "active"
    db.commit()
    return db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id).order_by(CropSeason.id.desc())).all()


@router.post("/{farm_id}/seasons/{season_id}/harvest")
def record_harvest(farm_id: int, season_id: int, payload: HarvestIn, db: Session = Depends(get_db)):
    s = db.get(CropSeason, season_id)
    if not s or s.farm_id != farm_id:
        raise HTTPException(404, "الموسم غير موجود")
    ctx = C.load_context(db, farm_id)
    from ..services import yield_estimator
    est = yield_estimator.estimate(ctx) if ctx and ctx.season and ctx.season.id == s.id else {}
    db.add(YieldRecord(season_id=s.id, actual_t_ha=payload.actual_t_ha, predicted_t_ha=est.get("yield_t_ha"),
                       predicted_lo=est.get("yield_lo"), predicted_hi=est.get("yield_hi")))
    s.status, s.harvest_date = "harvested", payload.harvest_date or dt.date.today()
    db.commit()
    from ..services import snapshots
    snapshots.link_harvest(db, s, payload.actual_t_ha)
    return {"ok": True, "predicted_t_ha": est.get("yield_t_ha"), "actual_t_ha": payload.actual_t_ha}


@router.post("/{farm_id}/irrigation-events")
def log_irrigation(farm_id: int, payload: IrrigationIn, db: Session = Depends(get_db)):
    if not db.get(Farm, farm_id):
        raise HTTPException(404, "الأرض غير موجودة")
    db.add(IrrigationEvent(farm_id=farm_id, day=payload.day, mm=payload.mm))
    db.commit()
    return {"ok": True}


@router.post("/{farm_id}/refresh-weather")
def refresh_weather(farm_id: int, db: Session = Depends(get_db)):
    farm = db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "الأرض غير موجودة")
    from pipeline.weather import refresh_farm
    try:
        n = refresh_farm(db, farm)
    except Exception as e:
        raise HTTPException(502, f"تعذّر جلب الطقس: {e}") from e
    return {"ok": True, "rows": n}


@router.post("/{farm_id}/refresh-satellite")
def refresh_satellite(farm_id: int, db: Session = Depends(get_db)):
    """Optionally fetch and store cloud-masked Sentinel-2 observations for one farm."""
    farm = db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "الأرض غير موجودة")
    from pipeline.sentinel_pc import refresh_farm_sat
    try:
        n = refresh_farm_sat(db, farm)
    except Exception as e:  # pystac_client.APIError is not an OSError; every upstream failure is a 502
        raise HTTPException(502, f"تعذّر جلب مشاهد Sentinel-2: {e}") from e
    return {"ok": True, "rows": n, "source": "sentinel-2-pc"}
