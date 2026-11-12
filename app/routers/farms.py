import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import CropSeason, Farm, IrrigationEvent, YieldRecord
from ..schemas import FarmCreate, FarmOut, HarvestIn, IrrigationIn, SeasonCreate, SeasonOut
from ..services import context as C
from ..services.catalog import all_crops, all_regions, get_crop
from ..services.geo import polygon_stats
from ..services.water_balance import SOIL_WATER

router = APIRouter()


@router.get("/meta/catalog")
def catalog():
    return {
        "crops": [{"key": c.key, "name_ar": c.name_ar, "kind": c.kind, "planting_months": c.planting_months,
                   "irrigation_required": c.irrigation_required} for c in all_crops().values()],
        "regions": [{"key": k, "name_ar": v["name_ar"], "lat": v["lat"], "lon": v["lon"]} for k, v in all_regions().items()],
        "soils": list(SOIL_WATER),
    }


@router.post("", response_model=FarmOut)
def create_farm(payload: FarmCreate, db: Session = Depends(get_db)):
    if payload.governorate and payload.governorate not in all_regions():
        raise HTTPException(422, f"محافظة غير مدعومة: {payload.governorate}")
    if payload.soil_texture not in SOIL_WATER:
        raise HTTPException(422, f"قوام تربة غير مدعوم: {payload.soil_texture}")
    try:
        st = polygon_stats(payload.geometry)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    farm = Farm(name=payload.name, geometry=payload.geometry, is_irrigated=payload.is_irrigated,
                governorate=payload.governorate, soil_texture=payload.soil_texture, **st)
    db.add(farm)
    db.commit()
    return farm


@router.get("", response_model=list[FarmOut])
def list_farms(db: Session = Depends(get_db)):
    return db.scalars(select(Farm).order_by(Farm.id)).all()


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
    if payload.planting_date and payload.planting_date > dt.date.today():
        raise HTTPException(422, "تاريخ الزراعة في المستقبل")
    for old in db.scalars(select(CropSeason).where(CropSeason.farm_id == farm_id, CropSeason.status == "active")):
        old.status = "closed"
    s = CropSeason(farm_id=farm_id, crop=payload.crop, planting_date=payload.planting_date)
    db.add(s)
    db.commit()
    return s


@router.get("/{farm_id}/seasons", response_model=list[SeasonOut])
def list_seasons(farm_id: int, db: Session = Depends(get_db)):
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
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"تعذّر جلب الطقس: {e}") from e
    return {"ok": True, "rows": n}
