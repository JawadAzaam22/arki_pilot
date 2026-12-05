import sqlite3

from sqlalchemy import create_engine, inspect

from app.config import settings
from app.db import init_db


def test_upgrade_adds_training_samples_to_existing_farms_and_seasons(tmp_path, monkeypatch):
    database = tmp_path / "legacy.db"
    url = f"sqlite:///{database.as_posix()}"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE farms (id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL);
        CREATE TABLE crop_seasons (
            id INTEGER PRIMARY KEY,
            farm_id INTEGER NOT NULL REFERENCES farms(id),
            crop VARCHAR(30) NOT NULL
        );
        CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
        INSERT INTO farms (id, name) VALUES (41, 'Legacy farm');
        INSERT INTO crop_seasons (id, farm_id, crop) VALUES (51, 41, 'wheat');
        INSERT INTO alembic_version (version_num) VALUES ('0003');
        """
    )
    connection.close()

    monkeypatch.setattr(settings, "database_url", url)
    init_db()

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        assert "training_samples" in inspector.get_table_names()
        assert {column["name"] for column in inspector.get_columns("training_samples")} == {
            "id", "kind", "farm_id", "governorate", "features", "label", "source", "created_at", "used_at",
        }
        with engine.connect() as db:
            assert db.exec_driver_sql("SELECT name FROM farms WHERE id = 41").scalar_one() == "Legacy farm"
            assert db.exec_driver_sql("SELECT crop FROM crop_seasons WHERE id = 51").scalar_one() == "wheat"
            assert db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0005"
            assert {"seed_quantity", "seed_unit"} <= {
                column["name"] for column in inspect(engine).get_columns("crop_seasons")
            }
    finally:
        engine.dispose()
