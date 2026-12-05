import csv
import datetime as dt
import json

from fastapi.testclient import TestClient

from app.main import app
from pipeline.historical_ndvi import build_candidates

client = TestClient(app)


def _write_inventory(path, **overrides):
    row = {"sample_id": "plot-1", "gov": "hama", "lat": "35.1", "lon": "36.7", "geometry_json": "",
           "crop": "wheat", "agri_year": "2022", "regime": "rainfed", "label_type": "observed_verified",
           "verification_status": "verified", "verification_evidence": "field harvest sheet 2023-06-01",
           "verifier_role": "agronomist"}
    row.update(overrides)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=row)
        w.writeheader()
        w.writerow(row)


def _fake_fetcher(_geometry, start, end):
    rows = []
    for i in range(25):
        day = start + dt.timedelta(days=round(i * ((end - start).days) / 24))
        rows.append({"obs_date": day, "ndvi": 0.1 + (i / 30), "ndmi": 0.05 + (i / 50)})
    return rows


def test_verified_historical_field_season_becomes_candidate_not_model(tmp_path):
    inv, out = tmp_path / "inventory.csv", tmp_path / "candidates.jsonl"
    _write_inventory(inv)
    report = build_candidates(inv, out, fetcher=_fake_fetcher)
    assert report["accepted"] == 1 and report["not_trained"] is True
    item = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert item["gov"] == "hama" and item["label_type"] == "observed_verified"
    assert item["indices"] == ["NDVI", "NDMI"]


def test_unverified_or_out_of_scope_records_are_never_model_candidates(tmp_path):
    inv, out = tmp_path / "inventory.csv", tmp_path / "candidates.jsonl"
    _write_inventory(inv, verification_status="pending")
    report = build_candidates(inv, out, fetcher=_fake_fetcher)
    assert report["accepted"] == 0 and report["skipped"] == 1
    _write_inventory(inv, gov="raqqa")
    report = build_candidates(inv, out, fetcher=_fake_fetcher)
    assert report["accepted"] == 0 and report["errors"] == 1


def test_sentinel_refresh_endpoint_stores_mock_scene_provenance(monkeypatch):
    ring = [[36.5, 36.2], [36.51, 36.2], [36.51, 36.21], [36.5, 36.21], [36.5, 36.2]]
    created = client.post("/farms", json={
        "name": "sentinel-test",
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "is_irrigated": False,
        "governorate": "hama",
        "soil_texture": "loam",
        "soil_notes": [],
    })
    assert created.status_code == 200
    farm_id = created.json()["id"]
    obs_date = dt.date.today() - dt.timedelta(days=1)
    monkeypatch.setattr("pipeline.sentinel_pc.fetch_series", lambda *_args, **_kwargs: [{
        "obs_date": obs_date, "ndvi": 0.61, "ndmi": 0.23, "valid_fraction": 0.72,
    }])

    refreshed = client.post(f"/farms/{farm_id}/refresh-satellite")

    assert refreshed.status_code == 200
    assert refreshed.json() == {"ok": True, "rows": 1, "source": "sentinel-2-pc"}
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import SatObservation
    with SessionLocal() as db:
        observation = db.scalars(select(SatObservation).where(SatObservation.farm_id == farm_id)).one()
        assert observation.obs_date == obs_date
        assert observation.source == "sentinel-2-pc"
        assert observation.valid_fraction == 0.72
        assert observation.ndmi == 0.23
