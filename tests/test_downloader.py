"""Downloader behaviour against a mocked Open-Meteo (no network): resume, quota handling, empty-file handling."""
import datetime as dt
import json

import httpx
import pytest

from ml import data_sources as DS
from ml import weather_store


def _daily_json(start: str, end: str) -> dict:
    d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    days = [(d0 + dt.timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
    n = len(days)
    return {"daily": {"time": days, "temperature_2m_max": [25.0] * n, "temperature_2m_min": [10.0] * n,
                      "precipitation_sum": [0.0] * n, "et0_fao_evapotranspiration": [3.0] * n}}


@pytest.fixture
def mock_api(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    monkeypatch.setattr(DS, "centroids", lambda: {g: (35.0, 37.0) for g in DS.APP_GOVS})
    monkeypatch.setattr(DS.time, "sleep", lambda s: None)
    state = {"calls": 0, "mode": "ok", "params": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["mode"] == "daily_limit":
            return httpx.Response(429, json={"error": True, "reason": "Daily API request limit exceeded. Please try again tomorrow."})
        q = request.url.params
        state["params"].append(dict(q))
        return httpx.Response(200, json=_daily_json(q["start_date"], q["end_date"]))

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return state


def test_download_is_resumable_and_does_not_repeat_finished_chunks(mock_api):
    n = DS.fetch_weather("hama", 2015, 2018)
    assert n == 365 * 4 + 1
    first = mock_api["calls"]
    assert first == 1 and weather_store.has_archive("hama")
    DS.fetch_weather("hama", 2015, 2018)
    assert mock_api["calls"] == first


def test_utc_weather_download_records_timezone_and_model_metadata(mock_api, tmp_path):
    DS.fetch_weather("hama", 2015, 2018, timezone="UTC")
    assert mock_api["params"][0]["timezone"] == "UTC"
    assert mock_api["params"][0]["models"] == "era5"
    metadata = json.loads((tmp_path / "weather_hama.metadata.json").read_text(encoding="utf-8"))
    assert metadata["timezone"] == "UTC" and metadata["model"] == "era5"
    assert metadata["daily_variables"]["rain_mm"] == "mm/day"


def test_timezone_change_refuses_to_mix_with_existing_archive(mock_api):
    DS.fetch_weather("hama", 2015, 2018)
    with pytest.raises(ValueError, match="metadata does not match"):
        DS.fetch_weather("hama", 2015, 2018, timezone="UTC")
    assert mock_api["calls"] == 1


def test_legacy_soil_moisture_without_metadata_is_not_reused(mock_api, tmp_path):
    (tmp_path / "soilmoisture_hama.csv").write_text(
        "day,sm_0_7,sm_7_28,sm_28_100\n" + "2015-01-01,0.2,0.2,0.2\n" * 20,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="has no timezone/model metadata"):
        DS.fetch_soil_moisture("hama", 2015, 2015)
    assert mock_api["calls"] == 0


def test_daily_quota_stops_cleanly_and_reports_where(mock_api):
    mock_api["mode"] = "daily_limit"
    out = DS.fetch_all(2015, 2016, soil_moisture=False, govs=["hama", "aleppo", "tartus"])
    assert list(out) == ["aleppo"]
    assert "daily" in out["aleppo"]["quota_error"]
    assert mock_api["calls"] == 1
    assert not weather_store.has_archive("aleppo")


def test_only_five_in_scope_governorates_can_be_downloaded(mock_api):
    out = DS.fetch_all(2016, 2016, soil_moisture=False, govs=["tartus", "hama", "aleppo"])
    assert list(out) == ["aleppo", "hama", "tartus"]
    with pytest.raises(ValueError, match="out-of-scope/unknown"):
        DS.fetch_all(2016, 2016, soil_moisture=False, govs=["daraa"])


def test_unknown_governorate_is_rejected(centroids_stub):
    with pytest.raises(ValueError):
        DS.fetch_all(govs=["atlantis"])


def test_header_only_file_is_not_an_archive(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    (tmp_path / "weather_hama.csv").write_text("day,tmax_c,tmin_c,rain_mm,et0_mm\n", encoding="utf-8")
    assert weather_store.has_archive("hama") is False
    with pytest.raises(weather_store.WeatherArchiveMissing):
        weather_store.archive("hama")


def test_file_with_empty_et0_is_not_an_archive_and_is_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    lines = ["day,tmax_c,tmin_c,rain_mm,et0_mm"] + [f"2015-01-{d:02d},12.0,5.0,0.0," for d in range(1, 29)] * 20
    (tmp_path / "weather_aleppo.csv").write_text("\n".join(lines), encoding="utf-8")
    assert weather_store.has_archive("aleppo") is False
    rep = weather_store.inspect("aleppo")
    assert rep["usable"] is False and "ET0" in rep["problem"]
    with pytest.raises(weather_store.WeatherArchiveMissing):
        weather_store.analog_years("aleppo")


def test_old_rows_without_et0_are_downloaded_again(mock_api, tmp_path):
    (tmp_path / "weather_hama.csv").write_text("day,tmax_c,tmin_c,rain_mm,et0_mm\n" + "\n".join(
        f"2016-{m:02d}-01,20.0,8.0,0.0," for m in range(1, 13)) + "\n" * 1, encoding="utf-8")
    DS.fetch_weather("hama", 2016, 2016)
    assert mock_api["calls"] == 1
    assert weather_store.has_archive("hama")
    assert weather_store.inspect("hama")["et0_missing"] == 0


def test_provider_returning_only_nulls_raises_a_clear_error_and_saves_nothing(monkeypatch, tmp_path, centroids_stub):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    monkeypatch.setattr(DS.time, "sleep", lambda s: None)

    def handler(request):
        q = request.url.params
        j = _daily_json(q["start_date"], q["end_date"])
        j["daily"]["et0_fao_evapotranspiration"] = [None] * len(j["daily"]["time"])
        return httpx.Response(200, json=j)

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(ValueError, match="no usable daily rows"):
        DS.fetch_weather("hama", 2016, 2016)
    assert not weather_store.has_archive("hama")


def test_default_download_is_only_the_app_governorates(mock_api):
    out = DS.fetch_all(2016, 2016, soil_moisture=False)
    assert list(out) == list(DS.APP_GOVS)
    assert "daraa" not in out


def test_weather_check_reports_ready_and_missing(monkeypatch, tmp_path):
    from pathlib import Path

    from ml import pipeline
    from tests.fixtures.weather_fixture import write_fixture
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    write_fixture(Path(tmp_path), govs=("hama",), y0=2005, y1=2016)
    rep = pipeline.weather_check()
    assert rep["ready"] == ["hama"] and "aleppo" in rep["not_ready"]
