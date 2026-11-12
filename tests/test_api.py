import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Farm
from pipeline.synthetic import populate

SQUARE = {"type": "Polygon", "coordinates": [[[40.75, 36.5], [40.753, 36.5], [40.753, 36.503], [40.75, 36.503], [40.75, 36.5]]]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _farm(client, irrigated):
    r = client.post("/farms", json={"name": "t", "geometry": SQUARE, "is_irrigated": irrigated, "governorate": "hasakah",
                                    "soil_texture": "clay_loam"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _season(client, fid, crop, age):
    r = client.post(f"/farms/{fid}/seasons", json={"crop": crop, "planting_date": str(dt.date.today() - dt.timedelta(days=age))})
    assert r.status_code == 200, r.text


def _populate(fid, crop, age, **kw):
    with SessionLocal() as db:
        populate(db, db.get(Farm, fid), dt.date.today() - dt.timedelta(days=age), crop, **kw)


REQUIRED = {"action", "reason", "sources", "confidence", "limitations", "confidence_label", "data_as_of"}


def test_endpoints_always_explain(client):
    fid = _farm(client, irrigated=True)

    for ep in ("stress", "irrigation", "yield", "crop", "validation"):
        r = client.get(f"/farms/{fid}/{ep}")
        assert r.status_code == 200 and r.json()["available"] is False and REQUIRED <= r.json().keys()
    _season(client, fid, "maize", 60)

    r = client.get(f"/farms/{fid}/irrigation")
    assert r.status_code == 200 and r.json()["available"] is False
    _populate(fid, "maize", 60, with_sensor=True)
    for ep in ("suitability", "crop", "stress", "irrigation", "yield", "validation"):
        r = client.get(f"/farms/{fid}/{ep}")
        assert r.status_code == 200, (ep, r.text)
        j = r.json()
        assert REQUIRED <= j.keys() and j["reason"] and j["sources"] and j["limitations"], ep
        assert j["available"] is True, (ep, j["action"])
        assert any("تجريبية" in lim for lim in j["limitations"]) or ep == "suitability"
    irr = client.get(f"/farms/{fid}/irrigation").json()
    assert "days_until_irrigation" in irr and irr["details"]["taw_mm"] > 0


def test_rainfed_gets_no_irrigation_advice(client):
    fid = _farm(client, irrigated=False)
    _season(client, fid, "wheat", 50)
    _populate(fid, "wheat", 50)
    j = client.get(f"/farms/{fid}/irrigation").json()
    assert j["available"] and j.get("rainfed") is True and "بعلية" in j["action"]
    assert j["days_until_irrigation"] is None


def test_olive_tree_flow(client):
    fid = _farm(client, irrigated=False)
    r = client.post(f"/farms/{fid}/seasons", json={"crop": "olive"})
    assert r.status_code == 200
    _populate(fid, "olive", 90)
    assert client.get(f"/farms/{fid}/irrigation").json()["available"]
    assert client.get(f"/farms/{fid}/yield").json()["available"] is False


def test_sensor_ingest_auth_and_validation(client):
    fid = _farm(client, True)
    body = {"device_id": "d1", "farm_id": fid, "ts": dt.datetime.now(dt.timezone.utc).isoformat(), "soil_moisture": 0.25}
    assert client.post("/sensors/ingest", json=body).status_code == 401
    h = {"X-Device-Key": "test-key"}
    assert client.post("/sensors/ingest", json=body, headers=h).status_code == 200
    assert client.post("/sensors/ingest", json={**body, "soil_moisture": 5}, headers=h).status_code == 422
    assert client.post("/sensors/ingest", json={**body, "farm_id": 99999}, headers=h).status_code == 404
    assert len(client.get(f"/sensors/{fid}/latest").json()) == 1


def test_bad_inputs(client):
    assert client.post("/farms", json={"name": "x", "geometry": {"type": "Point", "coordinates": [1, 2]}}).status_code == 422
    assert client.get("/farms/9999/stress").status_code == 404
    fid = _farm(client, False)
    assert client.post(f"/farms/{fid}/seasons", json={"crop": "wheat"}).status_code == 422
    assert client.post(f"/farms/{fid}/seasons", json={"crop": "banana", "planting_date": "2026-01-01"}).status_code == 422


def test_feedback_and_harvest(client):
    fid = _farm(client, False)
    _season(client, fid, "wheat", 50)
    _populate(fid, "wheat", 50)
    pid = client.get(f"/farms/{fid}/stress").json()["prediction_id"]
    assert client.post(f"/farms/predictions/{pid}/feedback", json={"useful": True, "acted": False}).status_code == 200
    sid = client.get(f"/farms/{fid}/seasons").json()[0]["id"]
    r = client.post(f"/farms/{fid}/seasons/{sid}/harvest", json={"actual_t_ha": 2.4})
    assert r.status_code == 200 and r.json()["predicted_t_ha"] is not None


def test_meta_catalog(client):
    j = client.get("/farms/meta/catalog").json()
    assert len(j["crops"]) == 5 and len(j["regions"]) == 5
