import json


def test_weather_anomaly_artifacts_are_reported_as_unloaded(monkeypatch, tmp_path):
    from ml import model_status
    from ml.data_sources import APP_GOVS

    monkeypatch.setattr(model_status, "ARTIFACTS", tmp_path)
    experiment_dir = tmp_path / "experimental" / "weather_anomaly"
    experiment_dir.mkdir(parents=True)
    for gov in APP_GOVS:
        (experiment_dir / f"weather_anomaly_{gov}.joblib").touch()
    report = {
        "features": ["tmax_c", "tmin_c", "log1p_rain_mm", "et0_mm"],
        "governorates": {gov: {"state": "experimental_model"} for gov in APP_GOVS},
        "runtime_inference_enabled": False,
    }
    (experiment_dir / "weather_anomaly_report.json").write_text(
        json.dumps(report), encoding="utf-8"
    )

    status = model_status._environmental_anomaly()

    assert status["artifact"]["present"] is True
    assert status["artifact"]["loaded"] is False
    assert status["inference_enabled"] is False


def test_regional_moisture_separates_experimental_endpoint_from_field_inference(monkeypatch, tmp_path):
    from ml import model_status

    monkeypatch.setattr(model_status, "ARTIFACTS", tmp_path)
    experiment_dir = tmp_path / "experimental" / "moisture_utc"
    experiment_dir.mkdir(parents=True)
    (experiment_dir / "moisture_regional_h3.joblib").touch()
    (experiment_dir / "moisture_regional_report.json").write_text(
        json.dumps({"horizons": {"3": {"status": "evaluated_model"}}}),
        encoding="utf-8",
    )

    status = model_status._moisture()

    assert status["state"] == "evaluated_model"
    assert status["experimental_endpoint_available"] is True
    assert status["inference_enabled"] is False
    assert status["artifact"]["present"] is True
    assert status["artifact"]["loaded"] is False
