import datetime as dt

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import CropSeason, Farm, SatObservation, SensorReading, TrainingSample, WeatherDaily
from scripts.seed_demo import EXAMPLES, reset_and_seed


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
