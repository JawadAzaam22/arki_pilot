import pytest

from data_hub import build
from ml.data_sources import APP_GOVS
from tests.fixtures.data_hub_fixture import write_local_first_fixture
from tests.fixtures.local_data import (requires_local_data_hub_data, requires_local_station_data,
                                       requires_local_yield_data)


@pytest.mark.integration
@requires_local_yield_data
def test_yield_layer_is_scoped_and_includes_visually_checked_2014_addendum():
    d = build.load_yield_input()
    assert set(d.gov.unique()) == set(APP_GOVS)
    add = d[d.year.eq(2014)]
    assert len(add) == 10
    assert set(add.crop) == {"wheat_total", "barley"}
    assert set(add.source_id) == {"S26"}
    assert set(add.source_page.astype(int)) == {47, 50}


@pytest.mark.integration
@requires_local_station_data
def test_new_extracted_station_rows_are_quarantined_until_visual_review():
    stations, _ = build.load_station_layers()
    candidates = stations[stations.source_id.eq("S31")]
    assert len(candidates) == 70
    assert not candidates.feature_eligible.any()
    assert candidates.gov.isin(APP_GOVS).all()
    assert set(candidates.validation_status) == {"transcribed_from_extraction_table_pending_visual_review"}


def test_rainfall_priority_uses_local_sources_before_grid_estimates(tmp_path, monkeypatch):
    external = tmp_path / "external"
    write_local_first_fixture(external)
    monkeypatch.setattr(build, "EXTERNAL", external)
    d = build.load_rainfall_feature_layer()
    assert set(d.gov.unique()) == set(APP_GOVS)
    assert set(d.rain_src).issubset({"moa_gauge", "station_mean", "gridded_weather_estimate_bias_adjusted"})
    assert d.groupby(["gov", "year"]).size().max() == 1
    assert d.loc[d.rain_src.eq("gridded_weather_estimate_bias_adjusted"), "feature_eligible"].all()
    assert not d.loc[d.rain_src.eq("gridded_weather_estimate_bias_adjusted"), "source_type"].eq("official_aggregate").any()
    assert set(d.loc[d.rain_src.eq("moa_gauge"), "year"]) == {2014}
    assert set(d.loc[d.rain_src.eq("station_mean"), "year"]) == {2015}
    for gov in APP_GOVS:
        rows = d[d.gov.eq(gov)]
        for year, row in rows.set_index("year").iterrows():
            if row.rain_src == "moa_gauge":
                assert not ((d.gov == gov) & (d.year == year) & (d.rain_src != "moa_gauge")).any()


def test_daily_environment_adapter_rejects_out_of_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(tmp_path))
    (tmp_path / "weather_hama.csv").write_text(
        "day,tmax_c,tmin_c,rain_mm,et0_mm\n2020-01-01,20.0,5.0,0.0,3.0\n", encoding="utf-8")
    (tmp_path / "soilmoisture_hama.csv").write_text(
        "day,sm_0_7,sm_7_28,sm_28_100\n2020-01-01,0.2,0.2,0.2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build.load_daily_environmental_sources("raqqa")
    wx, sm = build.load_daily_environmental_sources("hama")
    assert not wx.empty and not sm.empty


@pytest.mark.integration
@requires_local_data_hub_data
def test_materialized_layers_have_no_out_of_scope_governorates(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "OUTPUT", tmp_path)
    result = build.materialize()
    assert result["quality"]["out_of_scope_governorates_in_materialized_layers"] == []
    assert result["scope_governorates"] == list(build.GOVERNORATES)


def test_evidence_priority_depends_on_target_spatial_scale():
    from data_hub.policy import evidence_priority

    assert evidence_priority("official_aggregate", "governorate") == 1
    assert evidence_priority("official_aggregate", "field") == 99
    assert evidence_priority("verified_field_observation", "field") == 1
    assert evidence_priority("reanalysis_estimate", "field") > evidence_priority("verified_field_observation", "field")
