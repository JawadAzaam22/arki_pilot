"""Runtime regressions: import cycle on ml.scope, weather-anomaly day-of-year, satellite refresh failures."""
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.ensemble import IsolationForest

from app.main import app
from app.routers.ml import anomaly_day_of_year
from data_hub import build as hub_build
from data_hub import policy as hub_policy
from ml import common, data_sources, scope
from ml.weather_anomaly import _doy

ROOT = Path(__file__).resolve().parents[1]
SQUARE = {"type": "Polygon", "coordinates": [[[40.75, 36.5], [40.753, 36.5], [40.753, 36.503], [40.75, 36.503], [40.75, 36.5]]]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("code", ["import ml.scope", "import ml.yield_admin; import ml.scope", "import ml.model_status; import ml.scope"])
def test_ml_scope_imports_in_a_fresh_interpreter(code):
    """/ml/scope returned 500 when it was the first ML module imported (circular import scope <-> yield_admin)."""
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-400:]


def test_governorate_lists_agree_and_app_govs_is_defined_once():
    assert scope.APP_GOVS is data_sources.APP_GOVS
    reference = set(common.GOVERNORATES)
    for other in (data_sources.APP_GOVS, hub_build.GOVERNORATES, hub_policy.SCOPE_GOVERNORATES):
        assert set(other) == reference


def test_anomaly_day_of_year_matches_the_training_calendar():
    for year in (2023, 2024):
        days = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        expected = _doy(pd.Series(days))
        got = [anomaly_day_of_year(d.date()) for d in days]
        assert got == expected.tolist(), year


def _write_anomaly_artifact(root, gov="hama"):
    folder = root / "experimental" / "weather_anomaly"
    folder.mkdir(parents=True)
    rng = np.random.default_rng(0)
    model = IsolationForest(random_state=0).fit(rng.normal(size=(200, 4)))
    joblib.dump({"centers": np.zeros((365, 4)), "scales": np.ones((365, 4)), "model": model, "threshold": -0.6}, folder / f"weather_anomaly_{gov}.joblib")


def test_weather_anomaly_works_after_february_and_rejects_bad_dates(client, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ARTIFACTS", tmp_path)
    _write_anomaly_artifact(tmp_path)
    body = {"governorate": "hama", "tmax_c": 30, "tmin_c": 15, "rain_mm": 0, "et0_mm": 5}
    for day in ("2025-01-15", "2024-02-29", "2025-03-01", "2025-07-15", "2024-12-31"):  # 'is_leap' broke every day after Feb 29
        r = client.post("/ml/experimental/weather-anomaly", json={**body, "day": day})
        assert r.status_code == 200, (day, r.text)
        assert r.json()["artifact_loaded"] is True
    assert client.post("/ml/experimental/weather-anomaly", json={**body, "day": "not-a-date"}).status_code == 422


def test_refresh_satellite_upstream_failure_is_502_not_500(client, monkeypatch):
    class APIError(Exception):  # stands in for pystac_client.exceptions.APIError, which is not an OSError
        pass

    def boom(db, farm):
        raise APIError("planetarycomputer unreachable")

    import pipeline.sentinel_pc as sentinel
    monkeypatch.setattr(sentinel, "refresh_farm_sat", boom)
    fid = client.post("/farms", json={"name": "sat", "geometry": SQUARE, "governorate": "hama"}).json()["id"]
    r = client.post(f"/farms/{fid}/refresh-satellite")
    assert r.status_code == 502 and "Sentinel" in r.json()["detail"]
