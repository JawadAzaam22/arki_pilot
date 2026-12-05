import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Farm
from tests.fixtures.synthetic_farm_data import populate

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
    assert len(j["crops"]) == 4 and len(j["regions"]) == 5


def test_seeding_rate_storage_and_backward_compatibility(client):
    fid = _farm(client, irrigated=False)
    r = client.post(f"/farms/{fid}/seasons", json={
        "crop": "wheat",
        "planting_date": str(dt.date.today()),
        "seed_quantity": 120,
        "seed_unit": "kg/ha",
    })
    assert r.status_code == 200
    season = r.json()
    assert season["seed_quantity"] == 120
    assert season["seed_unit"] == "kg/ha"

    old = client.post(f"/farms/{fid}/seasons", json={"crop": "barley", "planting_date": str(dt.date.today())})
    assert old.status_code == 200
    assert old.json()["seed_quantity"] is None
    assert old.json()["seed_unit"] is None


def test_experimental_model_endpoints_do_not_replace_operational_outputs(client):
    anomaly = client.post("/ml/experimental/weather-anomaly", json={
        "governorate": "hama", "day": "2026-01-15",
        "tmax_c": 20, "tmin_c": 5, "rain_mm": 2, "et0_mm": 3,
    })
    assert anomaly.status_code == 200
    assert anomaly.json()["scope"] == "environmental_experiment"
    assert "limitation" in anomaly.json()

    moisture = client.post("/ml/experimental/regional-moisture", json={"horizon": 3, "features": {}})
    assert moisture.status_code == 200
    assert moisture.json()["scope"] == "regional_experimental"
    assert moisture.json()["prediction"] is None or isinstance(moisture.json()["prediction"], dict)

    cawa = client.post("/ml/experimental/cawa-crop", json={"features": {}})
    assert cawa.status_code == 200
    assert cawa.json()["scope"] == "research_only"
    assert cawa.json()["prediction"] is None or isinstance(cawa.json()["prediction"], dict)


def test_soil_options_arabic_and_special_features(client):
    j = client.get("/farms/meta/catalog").json()
    assert {o["key"] for o in j["soil_options"]} == set(j["soils"]) and all(o["name_ar"] for o in j["soil_options"])
    r = client.post("/farms", json={"name": "t", "geometry": SQUARE, "governorate": "hasakah", "soil_texture": "clay",
                                    "soil_notes": ["calcareous", "saline"]})
    assert r.status_code == 200 and r.json()["soil_notes"] == "calcareous,saline"
    bad = client.post("/farms", json={"name": "t", "geometry": SQUARE, "governorate": "hasakah", "soil_notes": ["x"]})
    assert bad.status_code == 422


def test_season_card_and_overview(client):
    fid = _farm(client, irrigated=False)
    _season(client, fid, "wheat", 30)
    _populate(fid, "wheat", 30)
    card = client.get(f"/farms/{fid}/season-card").json()
    assert card["farm"]["soil_ar"] and card["season"]["crop_ar"] and card["eligibility"]["status"] in ("suitable", "risky", "not_recommended")
    assert client.get("/farms/999999/season-card").status_code == 404
    ov = client.get("/farms/overview").json()
    assert ov["lands"] >= 1 and "wheat" in ov["active_crops"]


def test_eligibility_warning_is_shown_but_never_blocks(client):
    fid = _farm(client, irrigated=False)
    _season(client, fid, "maize", 20)
    _populate(fid, "maize", 20)
    r = client.get(f"/farms/{fid}/suitability").json()
    maize = next(x for x in r["ranking"] if x["crop"] == "maize")
    assert maize["eligibility"] == "not_recommended" and maize["eligibility_reason"]
    assert r["ranking"][0]["eligibility"] != "not_recommended"
    c = client.get(f"/farms/{fid}/crop").json()
    assert c["details"]["eligibility"]["status"] == "not_recommended" and any("غير موصى به" in x for x in c["limitations"])


def test_plan_endpoint_future_planting_and_blocks(client, yield_admin_stub):
    fid = _farm(client, False)
    d = str(dt.date.today() + dt.timedelta(days=90))
    r = client.get(f"/farms/{fid}/plan", params={"crop": "wheat", "planting_date": d})
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j["blocks"]) == {"yield", "irrigation", "stress"}
    for b in j["blocks"].values():
        assert REQUIRED <= set(b)
    assert client.get(f"/farms/{fid}/plan", params={"crop": "unknown_crop", "planting_date": d}).status_code == 422
    far = str(dt.date.today() + dt.timedelta(days=2000))
    assert client.get(f"/farms/{fid}/plan", params={"crop": "wheat", "planting_date": far}).status_code == 422


def test_climate_map_endpoint(client):
    r = client.get("/farms/meta/climate-map")
    assert r.status_code == 200 and len(r.json()["governorates"]) == 5


def test_farm_report_csv(client):
    fid = _farm(client, irrigated=False)
    response = client.get(f"/farms/{fid}/report.csv")
    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "\ufeff" in response.text
    assert "record_type" in response.text and "farm_name" in response.text
    assert client.get("/farms/999999/report.csv").status_code == 404
