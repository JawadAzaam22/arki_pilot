import argparse
import calendar
import datetime as dt
import math
import random
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import ROOT, settings
from app.db import SessionLocal, init_db
from app.models import (
    CropSeason,
    Farm,
    IrrigationEvent,
    PlanSnapshot,
    Prediction,
    SatObservation,
    SensorReading,
    TrainingSample,
    WeatherDaily,
    YieldRecord,
)
from app.services.catalog import get_crop, get_region
from app.services.crop_check import expected_ndvi
from app.services.et0 import hargreaves_et0
from app.services.geo import polygon_stats

MONTH_RAIN_SHARE = [0.18, 0.15, 0.13, 0.07, 0.03, 0.0, 0.0, 0.0, 0.01, 0.05, 0.14, 0.20]

EXAMPLES = (
    {"name": "DEMO-01 | قمح | حماة", "governorate": "hama", "crop": "wheat", "soil": "clay_loam", "irrigated": False},
    {"name": "DEMO-02 | شعير | حلب", "governorate": "aleppo", "crop": "barley", "soil": "loam", "irrigated": False},
    {"name": "DEMO-03 | قطن | الحسكة", "governorate": "hasakah", "crop": "cotton", "soil": "clay_loam", "irrigated": True},
    {"name": "DEMO-04 | ذرة | السويداء", "governorate": "suwayda", "crop": "maize", "soil": "loam", "irrigated": True},
)

DELETE_ORDER = (
    TrainingSample,
    PlanSnapshot,
    YieldRecord,
    Prediction,
    IrrigationEvent,
    SensorReading,
    SatObservation,
    WeatherDaily,
    CropSeason,
    Farm,
)


def _next_planting(crop_key: str, today: dt.date) -> tuple[dt.date | None, str]:
    crop = get_crop(crop_key)
    if crop is None:
        raise ValueError(f"Unknown demo crop: {crop_key}")
    if crop.kind == "tree":
        return None, "active"
    if crop.stage_days is None or not crop.planting_months:
        raise ValueError(f"Demo crop has no field-season calendar: {crop_key}")

    candidates = []
    for year in (today.year - 1, today.year, today.year + 1):
        for month in crop.planting_months:
            day = min(15, calendar.monthrange(year, month)[1])
            candidates.append(dt.date(year, month, day))
    past = [date for date in candidates if date <= today]
    if past:
        latest = max(past)
        if (today - latest).days <= crop.stage_days.total:
            return latest, "active"
    return min(date for date in candidates if date > today), "planned"


def _weather_values(seed: int, region: dict, latitude: float, day: dt.date) -> tuple[float, float, float, float]:
    rng = random.Random(seed * 1_000_000 + day.toordinal())
    phase = -math.cos(2 * math.pi * (day.timetuple().tm_yday - 15) / 365)
    low, high = region["winter_tmin_c"] + 8, region["summer_tmax_c"]
    tmax = (high + low) / 2 + (high - low) / 2 * phase + rng.gauss(0, 1.5)
    tmin = tmax - (11 + 3 * phase) + rng.gauss(0, 0.8)
    rain_chance = min(0.6, MONTH_RAIN_SHARE[day.month - 1] * region["annual_rain_mm"] / 8 / 30.4)
    rain = round(rng.expovariate(1 / 8), 1) if rng.random() < rain_chance else 0.0
    return tmax, tmin, rain, hargreaves_et0(tmax, tmin, latitude, day)


def _geometry(latitude: float, longitude: float) -> dict:
    delta = 0.003
    return {
        "type": "Polygon",
        "coordinates": [[
            [longitude - delta, latitude - delta],
            [longitude + delta, latitude - delta],
            [longitude + delta, latitude + delta],
            [longitude - delta, latitude + delta],
            [longitude - delta, latitude - delta],
        ]],
    }


def _insert_observations(db: Session, farm: Farm, crop_key: str, planting: dt.date | None, status: str, index: int, today: dt.date) -> None:
    if status != "active":
        return
    crop = get_crop(crop_key)
    region = get_region(farm.governorate)
    start = max(planting - dt.timedelta(days=5), today - dt.timedelta(days=90)) if planting else today - dt.timedelta(days=90)
    day = start
    while day <= today + dt.timedelta(days=7):
        tmax, tmin, rain, et0 = _weather_values(index, region, farm.centroid_lat, day)
        db.add(WeatherDaily(
            farm_id=farm.id,
            day=day,
            tmax_c=round(tmax, 1),
            tmin_c=round(tmin, 1),
            rain_mm=rain,
            et0_mm=round(et0, 2),
            is_forecast=day > today,
            source="synthetic-demo",
        ))
        day += dt.timedelta(days=1)

    if crop.kind == "field" and planting:
        day = planting + dt.timedelta(days=3)
        while day <= today:
            progress = (day - planting).days
            ndvi = max(0.05, min(0.95, expected_ndvi(crop, progress) + 0.025 * math.sin(progress / 8)))
            db.add(SatObservation(
                farm_id=farm.id,
                obs_date=day,
                ndvi=round(ndvi, 3),
                ndmi=round(0.45 * ndvi - 0.02, 3),
                valid_fraction=0.85,
                source="synthetic-demo",
            ))
            day += dt.timedelta(days=5)

    if farm.is_irrigated:
        for offset in (2, 6, 10):
            db.add(SensorReading(
                device_id=f"demo-node-{index:02}",
                farm_id=farm.id,
                ts=dt.datetime.combine(today - dt.timedelta(days=offset), dt.time(9)),
                soil_moisture=round(0.23 + 0.015 * math.sin(index + offset), 3),
                source="synthetic-demo",
            ))
        for offset, amount in ((3, 12.0), (11, 9.0), (19, 14.0)):
            db.add(IrrigationEvent(farm_id=farm.id, day=today - dt.timedelta(days=offset), mm=amount))


def reset_and_seed(db: Session, today: dt.date | None = None) -> None:
    today = today or dt.date.today()
    for model in DELETE_ORDER:
        db.execute(delete(model))
    db.flush()

    for index, example in enumerate(EXAMPLES, start=1):
        region = get_region(example["governorate"])
        geometry = _geometry(region["lat"], region["lon"])
        stats = polygon_stats(geometry)
        farm = Farm(
            name=example["name"],
            geometry=geometry,
            centroid_lat=stats["centroid_lat"],
            centroid_lon=stats["centroid_lon"],
            area_ha=stats["area_ha"],
            is_irrigated=example["irrigated"],
            governorate=example["governorate"],
            soil_texture=example["soil"],
        )
        db.add(farm)
        db.flush()

        planting, status = _next_planting(example["crop"], today)
        db.add(CropSeason(farm_id=farm.id, crop=example["crop"], planting_date=planting, status=status))
        _insert_observations(db, farm, example["crop"], planting, status, index, today)
    db.flush()


def _check_database_target() -> None:
    url = make_url(settings.database_url)
    expected = (ROOT / "agripilot.db").resolve()
    actual = Path(url.database).resolve() if url.get_backend_name() == "sqlite" and url.database else None
    if actual != expected:
        raise RuntimeError(f"Refusing to reset database outside the project SQLite file: expected {expected.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Replace the project SQLite data with ordered synthetic demo farms.")
    parser.add_argument("--reset", action="store_true", help="Delete all existing app records before creating demo farms.")
    args = parser.parse_args()
    if not args.reset:
        parser.error("Pass --reset to explicitly replace all application data.")

    _check_database_target()
    init_db()
    with SessionLocal.begin() as db:
        reset_and_seed(db)

    print(f"Seeded {len(EXAMPLES)} ordered synthetic demo farms in agripilot.db.")
    print("Demo weather, satellite, and sensor records are marked synthetic-demo and are not training labels.")


if __name__ == "__main__":
    main()
