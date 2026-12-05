import datetime as dt

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Farm, SensorReading
from ..schemas import SensorIn

router = APIRouter()


@router.post("/ingest")
def ingest(payload: SensorIn, x_device_key: str = Header(default=""), db: Session = Depends(get_db)):
    if x_device_key != settings.device_api_key:
        raise HTTPException(401, "مفتاح الجهاز غير صحيح")
    if not db.get(Farm, payload.farm_id):
        raise HTTPException(404, "الأرض غير موجودة")
    ts = payload.ts
    if ts.tzinfo is not None:
        ts = ts.astimezone(dt.timezone.utc).replace(tzinfo=None)
    if ts > dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(minutes=10):
        raise HTTPException(422, "الوقت في المستقبل — تحقق من ساعة الجهاز")
    db.add(SensorReading(device_id=payload.device_id, farm_id=payload.farm_id, ts=ts,
                         soil_moisture=payload.soil_moisture, air_temp_c=payload.air_temp_c,
                         humidity_pct=payload.humidity_pct, rain_mm=payload.rain_mm))
    db.commit()
    return {"ok": True}


@router.get("/{farm_id}/latest")
def latest(farm_id: int, limit: int = 50, x_device_key: str = Header(default=""), db: Session = Depends(get_db)):
    if x_device_key != settings.device_api_key:
        raise HTTPException(401, "مفتاح غير صحيح")
    rows = db.scalars(select(SensorReading).where(SensorReading.farm_id == farm_id)
                      .order_by(SensorReading.ts.desc()).limit(min(limit, 500))).all()
    return [{"device_id": r.device_id, "ts": r.ts.isoformat(), "soil_moisture": r.soil_moisture,
             "air_temp_c": r.air_temp_c, "humidity_pct": r.humidity_pct, "rain_mm": r.rain_mm} for r in rows]
