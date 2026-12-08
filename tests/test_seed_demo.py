import datetime as dt

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import CropSeason, Farm, SatObservation, SensorReading, TrainingSample, WeatherDaily
from app.services.catalog import all_crops
from app.services.geo import polygon_stats
from scripts.seed_demo import EXAMPLES, _check_database_target, _geometry, describe_records, reset_and_seed


def test_reset_and_seed_replaces_rows_with_tagged_demo_data():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        reset_and_seed(db, dt.date(2026, 6, 15))
        reset_and_seed(db, dt.date(2026, 6, 15))

        farms = db.scalars(select(Farm).order_by(Farm.name)).all()
        seasons = db.scalars(select(CropSeason)).all()
        weather = db.scalars(select(WeatherDaily)).all()
        observations = db.scalars(select(SatObservation)).all()
        readings = db.scalars(select(SensorReading)).all()

        assert [farm.name for farm in farms] == sorted(example["name"] for example in EXAMPLES)
        assert len(seasons) == len(EXAMPLES)
        assert weather and all(row.source == "synthetic-demo" for row in weather)
        assert observations and all(row.source == "synthetic-demo" for row in observations)
        assert readings and all(row.source == "synthetic-demo" for row in readings)
        assert db.scalar(select(func.count()).select_from(TrainingSample)) == 0


def test_examples_use_current_crops_only():
    supported = set(all_crops())
    crops = {example["crop"] for example in EXAMPLES}
    assert crops == {"wheat", "barley", "cotton", "maize"}
    assert crops <= supported


def test_example_geometries_are_valid_field_polygons():
    for example in EXAMPLES:
        geometry = _geometry(example["points"])
        ring = geometry["coordinates"][0]
        assert ring[0] == ring[-1]
        stats = polygon_stats(geometry)
        assert 0.1 <= stats["area_ha"] <= 5000


def _farm(name: str) -> Farm:
    return Farm(name=name, geometry={"type": "Polygon", "coordinates": []},
                centroid_lat=35.0, centroid_lon=36.0, area_ha=1.0, soil_texture="loam")


def test_describe_records_flags_retired_crops():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        legacy = _farm("legacy olive")
        current = _farm("current wheat")
        db.add_all([legacy, current])
        db.flush()
        db.add_all([
            CropSeason(farm_id=legacy.id, crop="olive", status="active"),
            CropSeason(farm_id=current.id, crop="wheat", status="active"),
        ])
        db.commit()

        rows, retired = describe_records(db)

    assert retired == 1
    assert {row[2] for row in rows} == {"olive", "wheat"}


def test_refuses_non_sqlite_target_without_explicit_flag():
    remote = "postgresql://agripilot:secret@db:5432/agripilot"
    with pytest.raises(RuntimeError, match="allow-remote"):
        _check_database_target(database_url=remote)
    assert _check_database_target(allow_remote=True, database_url=remote).startswith("postgresql://")


def test_refuses_other_sqlite_files():
    with pytest.raises(RuntimeError, match="project SQLite"):
        _check_database_target(database_url="sqlite:///C:/somewhere/other.db")
