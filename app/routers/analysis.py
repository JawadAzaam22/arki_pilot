import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Farm, Prediction
from ..schemas import FeedbackIn
from ..services import context as C
from ..services import learning
from ..services.ml_bridge import agri_year_obs
from ..services import crop_check, irrigation, stress_detector, suitability, validation, yield_estimator

router = APIRouter()


def _ctx(db, farm_id):
    ctx = C.load_context(db, farm_id)
    if ctx is None:
        raise HTTPException(404, "الأرض غير موجودة")
    return ctx


def _record(db: Session, farm_id: int, kind: str, result: dict) -> dict:
    today = dt.date.today()
    row = db.scalars(select(Prediction).where(Prediction.farm_id == farm_id, Prediction.kind == kind,
                                              Prediction.day == today)).first()
    if row is None:
        row = Prediction(farm_id=farm_id, kind=kind, day=today, model_version=result["model_version"], payload=result)
        db.add(row)
    else:
        row.payload, row.model_version = result, result["model_version"]
    db.commit()
    return {**result, "prediction_id": row.id}


def _endpoint(kind, fn):
    def handler(farm_id: int, db: Session = Depends(get_db)):
        return _record(db, farm_id, kind, fn(_ctx(db, farm_id)))
    return handler


router.get("/{farm_id}/suitability")(_endpoint("suitability", suitability.rank))
router.get("/{farm_id}/crop")(_endpoint("crop", crop_check.check))
router.get("/{farm_id}/stress")(_endpoint("stress", stress_detector.advise))
router.get("/{farm_id}/irrigation")(_endpoint("irrigation", irrigation.advise))
router.get("/{farm_id}/yield")(_endpoint("yield", yield_estimator.estimate))
router.get("/{farm_id}/validation")(_endpoint("validation", validation.validate))


@router.get("/{farm_id}/timeseries")
def timeseries(farm_id: int, db: Session = Depends(get_db)):
    ctx = _ctx(db, farm_id)
    bal = C.water_state(ctx)
    q = C.quality(ctx, bal)
    return {
        "synthetic": q["synthetic"],
        "ndvi": [{"day": str(s.obs_date), "ndvi": s.ndvi, "ndmi": s.ndmi} for s in ctx.sat],
        "weather": [{"day": str(w.day), "tmax": w.tmax_c, "tmin": w.tmin_c, "rain": w.rain_mm, "et0": w.et0_mm,
                     "forecast": w.is_forecast} for w in ctx.weather],
        "balance": [{"day": str(r["day"]), "dr": r["dr"], "raw": r["raw"], "taw": r["taw"], "ks": r["ks"],
                     "theta": r["theta"], "forecast": r["is_forecast"]} for r in (bal["rows"] if bal else [])],
        "sensors": [{"ts": r.ts.isoformat(), "soil_moisture": r.soil_moisture} for r in ctx.sensors],
    }


@router.post("/predictions/{prediction_id}/feedback")
def feedback(prediction_id: int, payload: FeedbackIn, db: Session = Depends(get_db)):
    p = db.get(Prediction, prediction_id)
    if not p:
        raise HTTPException(404, "التوصية غير موجودة")
    if payload.useful is not None:
        p.useful = payload.useful
    if payload.acted is not None:
        p.acted = payload.acted
    p.feedback_note, p.feedback_at = payload.note, C.utcnow()
    db.commit()
    learned = None
    farm = db.get(Farm, p.farm_id)
    if p.kind == "stress" and payload.true_cause:
        feats = ((p.payload or {}).get("details") or {}).get("ml", {}).get("features")
        if feats:
            learned = learning.record_stress_feedback(db, farm, feats, payload.true_cause)
    elif p.kind == "crop" and payload.true_crop:
        ctx = C.load_context(db, p.farm_id)
        obs = agri_year_obs(ctx) if ctx else []
        if len(obs) >= 4:
            learned = learning.record_crop_confirmation(db, farm, payload.true_crop, obs)
    return {"ok": True, "learned_sample_id": learned}
