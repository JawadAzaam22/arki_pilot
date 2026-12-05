import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.main import app
from ml import planner, scope, yield_admin
from tests.fixtures.local_data import requires_local_yield_admin_data

client = TestClient(app)


@pytest.mark.integration
@requires_local_yield_admin_data
def test_observations_are_observed_only_and_labelled():
    d = yield_admin.observations()
    assert (d["y"] > 0).all() and d["y"].notna().all()
    assert set(d["label_type"]) == {"official_aggregate"}
    assert d["rain_src"].isin(["moa_gauge", "station_mean"]).sum() > 0.8 * len(d)
    assert not ((d["crop"] == "cotton") & (d["gov"] == "hama") & d["year"].isin([2015, 2022])).any()


@pytest.mark.integration
@requires_local_yield_admin_data
def test_baseline_is_kept_unless_candidate_wins_robustly():
    r = yield_admin.evaluate("wheat", "rainfed")
    assert r["available"] and r["selected"] in r["loyo"]
    assert "gov_median" in r["loyo"] and "gov_median" in r["logo"]
    for k, v in r["loyo"].items():
        assert v["n"] == r["loyo"]["gov_median"]["n"], f"{k} must be scored on the same rows as the baseline"
    if r["selected"] != "gov_median":
        assert r["best_beats_baseline_prob"] >= yield_admin.MIN_CONFIDENCE
    assert yield_admin.interval("cotton", irrigated=False) is None
    iv = yield_admin.interval("wheat", irrigated=False)
    assert iv["kind"] in ("additive", "ratio") and iv["crossfit_coverage"] > 0.6


@pytest.mark.integration
@requires_local_yield_admin_data
def test_plan_interval_comes_from_real_data(monkeypatch):
    p = planner.plan_season(gov="hama", crop_key="wheat", soil="clay_loam", irrigated=False, planting=dt.date(2026, 11, 20))
    assert p["basis"]["interval_source"] == "moa-loyo" and p["basis"]["weather_source"] == "open-meteo-archive"
    assert p["yield"]["history"]["available"]
    a = p["scenarios"]["average"]
    assert a["yield_lo"] < a["yield_t_ha"] < a["yield_hi"]


def test_plan_refuses_without_weather_archive(monkeypatch, tmp_path, yield_admin_stub):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    r = client.post("/farms", json={"name": "x", "geometry": {"type": "Polygon", "coordinates": [[[36.5, 36.2], [36.51, 36.2], [36.51, 36.21], [36.5, 36.21], [36.5, 36.2]]]},
                                    "is_irrigated": False, "governorate": "hama", "soil_texture": "loam", "soil_notes": []})
    fid = r.json()["id"]
    r = client.get(f"/farms/{fid}/plan", params={"crop": "wheat", "planting_date": "2026-11-20"})
    assert r.status_code == 424 and r.json()["detail"]["code"] == "weather_archive_missing"


def test_scope_has_no_simulator_and_reports_model_states(centroids_stub):
    comp = scope.components()
    assert all(c["basis"] != "simulator" for c in comp["components"])
    states = {c["key"]: c.get("state") for c in comp["components"] if c["basis"] == "ml"}
    assert set(states) == {"ml_yield_admin", "ml_yield_field", "ml_crop_classification", "ml_stress", "ml_soil_moisture_field",
                           "ml_soil_moisture_regional", "ml_environmental_anomaly"}
    assert all(s in ("rule_based", "collecting_data", "experimental_model", "evaluated_model", "unavailable") for s in states.values())
    assert all(not c["ready"] for c in comp["components"] if c["basis"] == "ml")
    assert client.get("/ml/scope").status_code == 200 and client.get("/ml/models").status_code == 200


def test_no_simulator_code_left():
    import importlib.util
    for m in ("ml.simulate", "ml.bootstrap", "ml.plan_model", "pipeline.synthetic"):
        assert importlib.util.find_spec(m) is None, m


def test_suggest_crops_and_boundary_parse_endpoints():
    import json
    r = client.get("/farms/meta/suggest-crops", params={"governorate": "hama", "irrigated": False, "soil_texture": "clay_loam"})
    assert r.status_code == 200 and r.json()["ranking"][0]["crop"]
    ring = [[36.5, 36.2], [36.51, 36.2], [36.51, 36.21], [36.5, 36.21]]
    r = client.post("/farms/meta/parse-boundary", json={"text": json.dumps(ring), "mode": "manual"})
    assert r.status_code == 200 and r.json()["area_ha"] > 0
    assert client.post("/farms/meta/parse-boundary", json={"text": "not json", "filename": "x.geojson"}).status_code == 422


def test_every_plan_is_logged_once_and_harvest_links_back(yield_admin_stub):
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import CropSeason, Farm, PlanSnapshot, TrainingSample
    from app.services import learning, snapshots
    ring = [[36.5, 36.2], [36.51, 36.2], [36.51, 36.21], [36.5, 36.21], [36.5, 36.2]]
    fid = client.post("/farms", json={"name": "snap", "geometry": {"type": "Polygon", "coordinates": [ring]}, "is_irrigated": False,
                                      "governorate": "hama", "soil_texture": "loam", "soil_notes": []}).json()["id"]
    d = (dt.date.today() - dt.timedelta(days=10)).isoformat()
    sid = client.post(f"/farms/{fid}/seasons", json={"crop": "wheat", "planting_date": d}).json()["id"]
    for _ in range(2):
        assert client.get(f"/farms/{fid}/plan", params={"crop": "wheat", "planting_date": d}).status_code == 200
    with SessionLocal() as db:
        snaps = db.scalars(select(PlanSnapshot).where(PlanSnapshot.farm_id == fid)).all()
        assert len(snaps) == 1 and snaps[0].actual_t_ha is None and snaps[0].season_id == sid
    assert client.post(f"/farms/{fid}/seasons/{sid}/harvest", json={"actual_t_ha": 1.1}).status_code == 200
    with SessionLocal() as db:
        s = db.scalars(select(PlanSnapshot).where(PlanSnapshot.farm_id == fid)).one()
        assert s.actual_t_ha == 1.1 and s.harvest_verified_at is None
        assert s.label_type == "user_reported" and s.training_eligible is False
        estimate = {"yield_t_ha": 1.2, "details": {"ml_features": {"crop": 0, "progress": 1.0}}}
        assert learning.record_harvest(db, db.get(Farm, fid), sid, estimate, 1.1) is None
        assert db.scalars(select(TrainingSample).where(TrainingSample.kind == "yield")).all() == []

        snapshots.link_harvest(db, db.get(CropSeason, sid), 1.1, verified=True)
        verified = db.scalars(select(PlanSnapshot).where(PlanSnapshot.farm_id == fid)).one()
        assert verified.harvest_verified_at is not None
        assert verified.label_type == "observed_verified" and verified.training_eligible is True
        sample_id = learning.record_harvest(db, db.get(Farm, fid), sid, estimate, 1.1)
        sample = db.get(TrainingSample, sample_id)
        assert sample is not None and sample.source == "observed_verified"
