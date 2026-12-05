import datetime as dt

import pytest

from app.services import water_balance as wb
from app.services.catalog import all_crops, get_crop
from app.services.et0 import hargreaves_et0
from app.services.explainer import ExplanationError, explain
from app.services.geo import polygon_stats
from pipeline.weather import parse_daily


def test_catalog_loads_all_crops():
    assert set(all_crops()) == {"wheat", "barley", "maize", "cotton"}


def test_et0_seasonality_at_35N():
    summer = hargreaves_et0(38, 20, 35.0, dt.date(2026, 7, 15))
    winter = hargreaves_et0(12, 3, 35.0, dt.date(2026, 1, 15))
    assert 5.5 < summer < 9.5, summer
    assert 0.5 < winter < 2.5, winter


def test_area_is_geodesic_hectares():

    g = {"type": "Polygon", "coordinates": [[[40.75, 36.5], [40.753, 36.5], [40.753, 36.503], [40.75, 36.503], [40.75, 36.5]]]}
    assert 8 < polygon_stats(g)["area_ha"] < 10
    with pytest.raises(ValueError):
        polygon_stats({"type": "Point", "coordinates": [0, 0]})


def test_kc_curve_wheat():
    c, p = get_crop("wheat"), dt.date(2026, 11, 1)
    assert wb.kc_on(c, p, p)[0] == pytest.approx(0.30)
    assert wb.kc_on(c, p, p + dt.timedelta(days=80))[1] == "dev"
    assert wb.kc_on(c, p, p + dt.timedelta(days=135))[1] == "mid"
    assert wb.kc_on(c, p, p + dt.timedelta(days=200))[1] == "finished"


def _days(n, et0, rain=0.0, start=dt.date(2026, 5, 1)):
    return [wb.Day(start + dt.timedelta(days=i), et0, rain) for i in range(n)]


def test_dry_spell_increases_depletion_and_reduces_ks():
    c = get_crop("maize")
    rows = wb.run_balance(c, "loam", dt.date(2026, 5, 1), _days(60, 7.0))
    assert rows[-1]["dr"] > rows[10]["dr"]
    assert rows[-1]["ks"] < 1.0
    assert all(r["dr"] <= r["taw"] + 1e-9 for r in rows)


def test_irrigation_and_heavy_rain_refill():
    c = get_crop("maize")
    base = _days(40, 6.0)
    dry = wb.run_balance(c, "loam", dt.date(2026, 5, 1), base)
    irr = wb.run_balance(c, "loam", dt.date(2026, 5, 1), base, irrigation={dt.date(2026, 6, 1): 200})
    assert irr[-1]["dr"] < dry[-1]["dr"]
    wet = [wb.Day(d.day, d.et0, 80.0 if i == 30 else 0.0) for i, d in enumerate(base)]
    wet_rows = wb.run_balance(c, "loam", dt.date(2026, 5, 1), wet)

    assert wet_rows[30]["dr"] <= max(dry[30]["dr"] - 60, wet_rows[30]["eta"] + 1e-6)


def test_sensor_anchor_overrides_model():
    c, p = get_crop("wheat"), dt.date(2026, 11, 1)
    days = _days(30, 2.0, start=p)
    rows = wb.run_balance(c, "loam", p, days, anchors={days[-1].day: 0.26})
    assert rows[-1]["anchored"] and rows[-1]["dr"] == pytest.approx(0.0, abs=1e-6)


def test_explainer_refuses_incomplete():
    with pytest.raises(ExplanationError):
        explain(action="x", reason="", sources=["s"], evidence=0.5, limitations=["l"])
    with pytest.raises(ExplanationError):
        explain(action="x", reason="r", sources=[], evidence=0.5, limitations=["l"])
    out = explain(action="x", reason="r", sources=["s"], evidence=2, limitations=["l"])
    assert out["confidence"] == 1.0 and out["confidence_kind"] == "evidence_strength"


def test_regional_archive_stats_use_latest_available_agricultural_year(monkeypatch):
    from app.services import summary
    from ml import weather_store

    archive = {}
    for y in range(2015, 2026):
        for i in range(122 if y == 2025 else 365):
            day = dt.date(y, 9, 1) + dt.timedelta(days=i)
            archive[day] = {"tmax_c": 20.0, "tmin_c": 10.0, "et0_mm": 3.0}

    monkeypatch.setattr(weather_store, "has_archive", lambda gov: True)
    monkeypatch.setattr(weather_store, "archive", lambda gov: archive)
    result = summary._archive_stats("hama", dt.date(2026, 12, 4))
    assert result is not None
    assert result["data_until"] == "2025-12-31"
    assert result["gdd_c_days"] > 0


def test_parse_open_meteo_skips_missing():
    payload = {"daily": {"time": ["2026-11-01", "2026-11-02"], "temperature_2m_max": [20.0, None],
                         "temperature_2m_min": [8.0, None], "precipitation_sum": [None, 1.0],
                         "et0_fao_evapotranspiration": [2.1, None]}}
    rows = parse_daily(payload)
    assert len(rows) == 1 and rows[0]["rain_mm"] == 0.0 and rows[0]["et0_mm"] == 2.1
