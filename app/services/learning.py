"""Stores farmer feedback as pending samples; only independently verified labels may train production models."""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Farm, PlanSnapshot, TrainingSample

log = logging.getLogger("agripilot.learning")


def _safe(fn, *a, **kw):
    """ML bookkeeping must never break the user-facing request."""
    try:
        return fn(*a, **kw)
    except Exception:
        log.exception("ML learning step failed (ignored)")
        return None


def record_crop_confirmation(db: Session, farm: Farm, crop: str, obs: list[tuple], source: str = "farmer") -> int:
    s = TrainingSample(kind="crop", farm_id=farm.id, governorate=farm.governorate, source=source, label={"crop": crop},
                       features={"obs": [[d.isoformat(), v, m] for d, v, m in obs]})
    db.add(s)
    db.commit()
    return s.id


def record_stress_feedback(db: Session, farm: Farm, features: dict, cause: str, source: str = "farmer") -> int:
    s = TrainingSample(kind="stress", farm_id=farm.id, governorate=farm.governorate, source=source, features=features,
                       label={"cause": cause})
    db.add(s)
    db.commit()
    return s.id


def record_harvest(db: Session, farm: Farm, season_id: int, estimate: dict, actual_t_ha: float) -> int | None:
    verified = db.scalar(select(PlanSnapshot.id).where(
        PlanSnapshot.farm_id == farm.id,
        PlanSnapshot.season_id == season_id,
        PlanSnapshot.actual_t_ha >= actual_t_ha - 1e-6,
        PlanSnapshot.actual_t_ha <= actual_t_ha + 1e-6,
        PlanSnapshot.harvest_verified_at.is_not(None),
        PlanSnapshot.label_type == "observed_verified",
        PlanSnapshot.training_eligible.is_(True),
    ).limit(1))
    if verified is None:
        log.info("harvest for farm %s season %s remains user-reported; skipping training update", farm.id, season_id)
        return None
    feats = (estimate.get("details") or {}).get("ml_features")
    pred = estimate.get("yield_t_ha")
    if not feats or not pred:
        return None
    ceiling = (estimate.get("details") or {}).get("ceiling_t_ha") or 0
    if actual_t_ha <= 0 or (ceiling and actual_t_ha > 1.6 * ceiling):
        log.warning("harvest %.2f t/ha rejected as implausible (ceiling %.2f)", actual_t_ha, ceiling)
        return None
    s = TrainingSample(kind="yield", farm_id=farm.id, governorate=farm.governorate, source="observed_verified", features=feats,
                       label={"y": actual_t_ha, "predicted": pred, "progress": feats.get("progress", 1.0)})
    db.add(s)
    db.commit()
    from ml import online
    _safe(online.learn_yield_outcome, pred, actual_t_ha, float(feats.get("progress", 1.0)), farm.governorate, int(feats["crop"]))
    return s.id


def mark_used(db: Session, ids: list[int]) -> None:
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    for s in db.query(TrainingSample).filter(TrainingSample.id.in_(ids)):
        s.used_at = now
    db.commit()
