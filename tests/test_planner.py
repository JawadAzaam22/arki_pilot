"""Season-ahead planning engine and SoilGrids parsing (pure python: no DB, no network)."""
import datetime as dt

import numpy as np
import pytest

from ml import planner
from pipeline import soilgrids

PLANT = dt.date(2026, 11, 15)

pytestmark = pytest.mark.usefixtures("yield_admin_stub")


def _plan(gov="hasakah", crop="wheat", soil="clay_loam", irrigated=False, planting=PLANT):
    return planner.plan_season(gov=gov, crop_key=crop, soil=soil, irrigated=irrigated, planting=planting)


def test_plan_has_all_outputs_and_scenarios():
    p = _plan()
    assert set(p["scenarios"]) == {"dry", "average", "wet"}
    assert p["yield"]["p10"] <= p["yield"]["expected_t_ha"] <= p["yield"]["p90"]
    assert {"ini", "dev", "mid", "late"} <= set(p["stage_risk"])
    assert p["season"]["days"] > 100 and p["basis"]["n_analog_years"] >= 8
    assert len(p["scenarios"]["average"]["calendar"]["months"]) == 12


def test_rainfed_yield_follows_seasonal_rain():
    """Dry seasons must give clearly lower rainfed yields than wet ones (water balance + Ky are the backbone)."""
    p = _plan()
    s = p["scenarios"]
    assert s["dry"]["season_rain_mm"] < s["average"]["season_rain_mm"] < s["wet"]["season_rain_mm"]
    assert s["dry"]["yield_physics_t_ha"] < s["wet"]["yield_physics_t_ha"]


def test_rainfed_has_no_irrigation_and_irrigated_does():
    assert _plan(irrigated=False)["irrigation"]["mean_mm"] == 0
    assert _plan(crop="cotton", irrigated=True, planting=dt.date(2027, 4, 20), gov="hama")["irrigation"]["mean_mm"] > 200


def test_future_planting_dates_are_supported():
    p = _plan(planting=dt.date.today() + dt.timedelta(days=300))
    assert p["season"]["planting"] > str(dt.date.today())


def test_unsupported_inputs_rejected():
    with pytest.raises(ValueError):
        _plan(crop="unknown_crop")
    with pytest.raises(ValueError):
        _plan(gov="nowhere")


def test_planner_uses_no_satellite_features():
    from ml.features import PLAN_FEATURES
    assert not [f for f in PLAN_FEATURES if f.startswith("ndvi") or f.startswith("ndmi") or f == "n_obs"]


def test_climate_map_covers_all_governorates():
    m = planner.climate_map()
    assert set(m["governorates"]) == {"hasakah", "aleppo", "hama", "suwayda", "tartus"}
    g = m["governorates"]["hasakah"]
    assert len(g["rain"]) == 12 and g["dryness"][-1] > 0.9
    assert max(m["governorates"]["tartus"]["rain"]) > max(g["rain"])


def test_soilgrids_texture_classes_and_parser():
    assert soilgrids.usda_class(20, 20, 60) == "clay"
    assert soilgrids.usda_class(40, 40, 20) == "loam"
    assert soilgrids.usda_class(90, 5, 5) == "sand"
    payload = {"properties": {"layers": [
        {"name": n, "unit_measure": {"d_factor": 10}, "depths": [{"label": "5-15cm", "values": {"mean": v}}]}
        for n, v in (("sand", 300), ("silt", 300), ("clay", 400))]}}
    r = soilgrids.parse_texture(payload)
    assert r["soil_texture"] == "clay" and abs(r["sand_pct"] + r["silt_pct"] + r["clay_pct"] - 100) < 0.5
    with pytest.raises(soilgrids.SoilLookupError):
        soilgrids.parse_texture({"properties": {"layers": []}})


def test_yield_never_exceeds_cap():
    from ml.common import crops
    p = _plan(gov="aleppo", crop="maize", irrigated=True, planting=dt.date(2027, 5, 10))
    cap = crops()["maize"].max_yield * 1.1
    assert all(v["yield_t_ha"] <= cap for v in p["scenarios"].values())
    assert np.isfinite(p["yield"]["expected_t_ha"])
