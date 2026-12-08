import argparse
import calendar
import datetime as dt
import math
import random
import sys
from pathlib import Path

from sqlalchemy import delete, select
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
from app.services.catalog import all_crops, get_crop, get_region
from app.services.crop_check import expected_ndvi
from app.services.et0 import hargreaves_et0
from app.services.geo import polygon_stats

MONTH_RAIN_SHARE = [0.18, 0.15, 0.13, 0.07, 0.03, 0.0, 0.0, 0.0, 0.01, 0.05, 0.14, 0.20]

EXAMPLES = (
    {
        "name": "DEMO-01 | قمح | حماة",
        "governorate": "hama",
        "crop": "wheat",
        "soil": "clay_loam",
        "irrigated": False,
        "points": (
            (35.1696371, 36.7095585),
            (35.1665594, 36.7076397),
            (35.1665501, 36.7077195),
            (35.1666548, 36.7096762),
        ),
    },
    {
        "name": "DEMO-02 | شعير | حلب",
        "governorate": "aleppo",
        "crop": "barley",
        "soil": "loam",
        "irrigated": False,
        "points": (
            (36.1483030, 37.1233727),
            (36.1482837, 37.1239313),
            (36.1492568, 37.1239259),
            (36.1493715, 37.1233070),
        ),
    },
    {
        "name": "DEMO-03 | قطن | الحسكة",
        "governorate": "hasakah",
        "crop": "cotton",
        "soil": "clay_loam",
        "irrigated": True,
        "points": (
            (36.5824925, 40.6822057),
            (36.5817468, 40.6839153),
            (36.5845217, 40.6844303),
            (36.5849179, 40.6828431),
        ),
    },
    {
        "name": "DEMO-04 | ذرة | السويداء",
        "governorate": "suwayda",
        "crop": "maize",
        "soil": "loam",
        "irrigated": True,
        "points": (
            (32.7618066, 36.5495801),
            (32.7608725, 36.5497414),
            (32.7610781, 36.5461358),
        ),
    },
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


def _geometry(points: list[tuple[float, float]] | tuple[tuple[float, float], ...]) -> dict:
    """Build a closed GeoJSON Polygon from 3 or more (lat, lon) coordinates."""
    ring = [[float(lon), float(lat)] for lat, lon in points]
    if len(ring) >= 2 and ring[0] == ring[-1]:
        ring = ring[:-1]
    if len(ring) < 3:
        raise ValueError(f"A polygon requires at least 3 distinct points, got {len(ring)}.")
    ring.append(list(ring[0]))
    return {
        "type": "Polygon",
        "coordinates": [ring],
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
        geometry = _geometry(example["points"])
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


def _check_database_target(allow_remote: bool = False, database_url: str | None = None) -> str:
    """Return a short description of the target database, refusing unsafe targets.

    The project SQLite file is always allowed. Non-SQLite targets (the Docker
    PostgreSQL/PostGIS service) are only allowed when the caller opts in with
    ``--allow-remote``; this keeps an accidental ``--reset`` from wiping an
    unrelated database.
    """
    url = make_url(database_url or settings.database_url)
    if url.get_backend_name() == "sqlite":
        expected = (ROOT / "agripilot.db").resolve()
        actual = Path(url.database).resolve() if url.database else None
        if actual != expected:
            raise RuntimeError(f"Refusing to reset database outside the project SQLite file: expected {expected.name}")
        return expected.name
    if not allow_remote:
        raise RuntimeError(
            "Refusing to reset a non-SQLite database. Re-run with --allow-remote "
            "to target the Docker/PostgreSQL instance on purpose."
        )
    return f"{url.get_backend_name()}://{url.host or ''}:{url.port or ''}/{url.database or ''}"


def describe_records(db: Session) -> tuple[list[tuple[int, str, str, str]], int]:
    """Return ``(farm_id, farm_name, crop, status)`` rows and the count of retired crops.

    A retired crop is one that no longer exists in the current project crop
    catalog (for example ``olive``, which was removed with the tree crops).
    """
    supported = set(all_crops())
    seasons: dict[int, CropSeason] = {}
    for season in db.scalars(select(CropSeason).order_by(CropSeason.id)):
        seasons[season.farm_id] = season
    rows: list[tuple[int, str, str, str]] = []
    retired = 0
    for farm in db.scalars(select(Farm).order_by(Farm.id)):
        season = seasons.get(farm.id)
        crop = season.crop if season else "-"
        status = season.status if season else "-"
        if season and crop not in supported:
            retired += 1
        rows.append((farm.id, farm.name, crop, status))
    return rows, retired


def _print_report(db: Session) -> int:
    supported = set(all_crops())
    rows, retired = describe_records(db)
    for farm_id, name, crop, status in rows:
        mark = "  <-- retired/unknown crop" if crop != "-" and crop not in supported else ""
        print(f"{farm_id:>3} | {name} | {crop} | {status}{mark}")
    print(f"Farms: {len(rows)} | retired/unknown crops: {retired}")
    return retired


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect or replace the project data with ordered synthetic demo farms.")
    parser.add_argument("--reset", action="store_true", help="Delete all existing app records before creating demo farms.")
    parser.add_argument("--check", action="store_true", help="Only list farms/crops and flag retired crops such as olive; never resets rows.")
    parser.add_argument("--allow-remote", action="store_true",
                        help="Permit a non-SQLite target such as the Docker PostgreSQL database.")
    args = parser.parse_args()
    if not args.reset and not args.check:
        parser.error("Pass --check to inspect, or --reset to explicitly replace all application data.")

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    target = _check_database_target(allow_remote=args.allow_remote)
    init_db()
    if args.check:
        with SessionLocal() as db:
            retired = _print_report(db)
        sys.exit(1 if retired else 0)

    with SessionLocal.begin() as db:
        reset_and_seed(db)

    print(f"Seeded {len(EXAMPLES)} ordered synthetic demo farms in {target}.")
    print("Demo weather, satellite, and sensor records are marked synthetic-demo and are not training labels.")


if __name__ == "__main__":
    main()