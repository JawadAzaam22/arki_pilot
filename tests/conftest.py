import importlib
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DEVICE_API_KEY"] = "test-key"
os.environ["AGRIPILOT_ARTIFACTS"] = tempfile.mkdtemp()
os.environ["AGRIPILOT_DISABLE_ML"] = "1"

write_fixture = importlib.import_module("tests.fixtures.weather_fixture").write_fixture

_wx = Path(tempfile.mkdtemp(prefix="agripilot_test_weather_"))
write_fixture(_wx)
os.environ["AGRIPILOT_WEATHER_DIR"] = str(_wx)

init_db = importlib.import_module("app.db").init_db
init_db()


@pytest.fixture
def yield_admin_stub(monkeypatch):
    """Replace the local-dataset boundary of the yield admin model with deterministic test values.

    Planner and API unit tests exercise scheduling/physics, not the private MoA extracts;
    tests that assert facts about the real extracts are marked integration and skipped when absent.
    """
    from ml import yield_admin

    def interval(crop: str, irrigated: bool) -> dict | None:
        if crop == "cotton" and not irrigated:
            return None
        return {"kind": "additive", "lo": -0.5, "hi": 0.5, "n": 40, "crossfit_coverage": 0.8}

    def history(crop: str, gov: str, irrigated: bool) -> dict:
        del crop, gov, irrigated
        return {"available": True, "series": [{"year": 2020, "t_ha": 1.5}], "median_t_ha": 1.5,
                "min_t_ha": 1.2, "max_t_ha": 1.8}

    monkeypatch.setattr(yield_admin, "interval", interval)
    monkeypatch.setattr(yield_admin, "history", history)


@pytest.fixture
def centroids_stub(monkeypatch):
    """Provide the five operational coordinates without reading the local centroid CSV."""
    from ml import data_sources, scope

    coords = {"hasakah": (36.5, 40.7), "aleppo": (36.2, 37.2), "hama": (35.1, 36.8),
              "suwayda": (32.7, 36.6), "tartus": (34.9, 35.9)}
    monkeypatch.setattr(data_sources, "centroids", lambda: coords)
    monkeypatch.setattr(scope, "centroids", lambda: coords)
