"""Prediction log: store every season plan as an independent record and link the real harvest to it afterwards."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CropSeason, Farm, PlanSnapshot, _now

PROCESSING_VERSION = "plan-v1"
DEDUP_HOURS = 24


def log_plan(db: Session, farm: Farm, crop: str, planting: dt.date, result: dict) -> PlanSnapshot | None:
    plan = result["plan"]
    avg = plan["scenarios"]["average"]
    season = db.scalars(select(CropSeason).where(CropSeason.farm_id == farm.id, CropSeason.crop == crop, CropSeason.planting_date == planting)
                        .order_by(CropSeason.id.desc())).first()
    since = _now() - dt.timedelta(hours=DEDUP_HOURS)
    recent = db.scalars(select(PlanSnapshot).where(PlanSnapshot.farm_id == farm.id, PlanSnapshot.crop == crop, PlanSnapshot.planting_date == planting,
                                                   PlanSnapshot.issued_at >= since, PlanSnapshot.yield_expected == plan["yield"]["expected_t_ha"])).first()
    if recent:
        return None
    snap = PlanSnapshot(
        farm_id=farm.id, season_id=season.id if season else None, crop=crop, governorate=farm.governorate, is_irrigated=bool(farm.is_irrigated),
        planting_date=planting, processing_version=PROCESSING_VERSION, model_version=plan["basis"]["model_version"], weather_source=plan["basis"]["weather_source"],
        yield_expected=plan["yield"]["expected_t_ha"], yield_lo=avg.get("yield_lo"), yield_hi=avg.get("yield_hi"),
        features={"soil": farm.soil_texture, "area_ha": farm.area_ha, "n_analog_years": plan["basis"]["n_analog_years"],
                  "season_rain_mm": {k: v["season_rain_mm"] for k, v in plan["scenarios"].items()},
                  "seed_rate_kg_ha": plan["inputs"].get("seed_rate_kg_ha"),
                  "irrigation_mm": plan["irrigation"].get("mean_mm"), "interval_source": plan["basis"].get("interval_source"),
                  "stage_risk": plan["stage_risk"]})
    db.add(snap)
    db.commit()
    return snap


def link_harvest(db: Session, season: CropSeason, actual_t_ha: float, verified: bool = False) -> int:
    """Attach the actual yield to every earlier prediction of this season. Farmer-reported values are stored but NOT training-eligible
    until verified (label_type stays user_reported)."""
    snaps = db.scalars(select(PlanSnapshot).where(PlanSnapshot.farm_id == season.farm_id, PlanSnapshot.crop == season.crop,
                                                  PlanSnapshot.planting_date == season.planting_date)).all()
    for s in snaps:
        s.season_id = season.id
        s.actual_t_ha = actual_t_ha
        s.harvest_verified_at = _now() if verified else None
        s.label_type = "observed_verified" if verified else "user_reported"
        s.training_eligible = bool(verified)
    db.commit()
    return len(snaps)
