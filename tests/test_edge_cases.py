import datetime as dt

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from app.db import SessionLocal
from app.main import app
from app.models import Farm, SatObservation, SensorReading, WeatherDaily
from pipeline.synthetic import populate

SQ = {"type": "Polygon", "coordinates": [[[40.75, 36.5], [40.753, 36.5], [40.753, 36.503], [40.75, 36.503], [40.75, 36.5]]]}
ENDPOINTS = ["suitability", "crop", "stress", "irrigation", "yield", "validation", "timeseries"]
REQUIRED = {"action", "reason", "sources", "confidence", "limitations"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _farm(c, irrigated=False, gov="hasakah"):
    body = {"name": "t", "geometry": SQ, "is_irrigated": irrigated, "governorate": gov, "soil_texture": "loam"}
    return c.post("/farms", json=body).json()["id"]


def _season(c, fid, crop, age):
    planting = str(dt.date.today() - dt.timedelta(days=age)) if age is not None else None
    r = c.post(f"/farms/{fid}/seasons", json={"crop": crop, "planting_date": planting})
    assert r.status_code == 200, r.text


def _seed(fid, crop, age, **kw):
    with SessionLocal() as db:
        populate(db, db.get(Farm, fid), dt.date.today() - dt.timedelta(days=age or 90), crop, **kw)


def _check_all(c, fid, label):
    for ep in ENDPOINTS:
        r = c.get(f"/farms/{fid}/{ep}")
        assert r.status_code == 200, (label, ep, r.status_code, r.text[:200])
        if ep != "timeseries":
            assert REQUIRED <= r.json().keys(), (label, ep)



@pytest.mark.parametrize("day", ["2026-01-01", "2026-02-28", "2028-02-29", "2026-03-31", "2026-07-15", "2026-12-31"])
def test_no_crash_across_the_year(client, day):
    with freeze_time(day):
        for crop, age, irrigated in [("wheat", 50, False), ("maize", 60, True), ("cotton", 90, True), ("olive", None, False),
                                     ("wheat", 400, False), ("barley", 0, False)]:
            fid = _farm(client, irrigated)
            _season(client, fid, crop, age)
            _seed(fid, crop, age, with_sensor=(crop == "maize"))
            _check_all(client, fid, f"{day}/{crop}/{age}")


def test_weather_without_et0_uses_hargreaves(client):
    with freeze_time("2026-11-10"):
        fid = _farm(client)
        _season(client, fid, "wheat", 40)
        _seed(fid, "wheat", 40)
        with SessionLocal() as db:
            for w in db.query(WeatherDaily).filter_by(farm_id=fid):
                w.et0_mm = None
            db.commit()
        _check_all(client, fid, "no-et0")
        assert client.get(f"/farms/{fid}/irrigation").json()["available"] is True


def _delete_weather_rows(fid, lo, hi):
    with SessionLocal() as db:
        for w in db.query(WeatherDaily).filter_by(farm_id=fid).order_by(WeatherDaily.day).all()[lo:hi]:
            db.delete(w)
        db.commit()


def test_weather_gap_in_the_middle_is_reported_not_hidden(client):
    with freeze_time("2026-11-10"):
        fid = _farm(client)
        _season(client, fid, "wheat", 40)
        _seed(fid, "wheat", 40)
        _delete_weather_rows(fid, 20, 30)
        j = client.get(f"/farms/{fid}/irrigation").json()
        assert j["available"] and any("يوم ناقص" in lim for lim in j["limitations"])


def test_weather_missing_at_season_start_is_reported(client):
    with freeze_time("2026-11-10"):
        fid = _farm(client)
        _season(client, fid, "wheat", 40)
        _seed(fid, "wheat", 40)
        _delete_weather_rows(fid, 5, 15)
        j = client.get(f"/farms/{fid}/irrigation").json()
        assert j["available"] and any("لا تغطي بداية الموسم" in lim for lim in j["limitations"])


def test_forecast_only_weather_does_not_crash(client):
    with freeze_time("2026-11-10"):
        fid = _farm(client)
        _season(client, fid, "wheat", 5)
        with SessionLocal() as db:
            for i in range(1, 8):
                db.add(WeatherDaily(farm_id=fid, day=dt.date.today() + dt.timedelta(days=i), tmax_c=20, tmin_c=8,
                                    rain_mm=0, et0_mm=2, is_forecast=True))
            db.commit()
        _check_all(client, fid, "forecast-only")


def test_null_values_everywhere(client):
    with freeze_time("2026-11-10"):
        fid = _farm(client)
        _season(client, fid, "wheat", 40)
        _seed(fid, "wheat", 40)
        with SessionLocal() as db:
            ws = db.query(WeatherDaily).filter_by(farm_id=fid).all()
            ws[3].tmax_c, ws[4].tmin_c, ws[6].rain_mm = None, None, None
            for s in db.query(SatObservation).filter_by(farm_id=fid):
                s.ndvi = s.ndmi = None
            db.add(SensorReading(device_id="x", farm_id=fid, ts=dt.datetime(2026, 11, 9), soil_moisture=None))
            db.add(SensorReading(device_id="x", farm_id=fid, ts=dt.datetime(2026, 11, 8), soil_moisture=0.9))
            db.commit()
        _check_all(client, fid, "nulls")


def test_farm_without_governorate_or_season_then_two_seasons(client):
    fid = client.post("/farms", json={"name": "t", "geometry": SQ}).json()["id"]
    _check_all(client, fid, "bare-farm")
    _season(client, fid, "maize", 30)
    _season(client, fid, "wheat", 10)
    seasons = client.get(f"/farms/{fid}/seasons").json()
    assert [s["status"] for s in seasons].count("active") == 1
    _check_all(client, fid, "two-seasons")


@pytest.mark.parametrize("geom", [
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]},
    {"type": "Polygon", "coordinates": [[[200, 0], [201, 0], [201, 1], [200, 1], [200, 0]]]},
    {"type": "Polygon", "coordinates": [[[0, 0], [0.0001, 0], [0.0001, 0.0001], [0, 0.0001], [0, 0]]]},
    {"type": "Polygon", "coordinates": []}, {"type": "Polygon"}, {},
])
def test_bad_geometries_are_rejected_with_422(client, geom):
    assert client.post("/farms", json={"name": "t", "geometry": geom}).status_code == 422


def test_sensor_timestamp_with_timezone_is_normalised(client):
    fid = _farm(client)
    h = {"X-Device-Key": "test-key"}
    ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).astimezone(dt.timezone(dt.timedelta(hours=3))).isoformat()
    for body in [{"soil_moisture": 0.0}, {"soil_moisture": 0.7}, {"air_temp_c": -30}, {"humidity_pct": 100}]:
        r = client.post("/sensors/ingest", json={"device_id": "d", "farm_id": fid, "ts": ts, **body}, headers=h)
        assert r.status_code == 200, (body, r.text)
