"""Training-pipeline policy and code-path tests. Fixtures here are labelled test scaffolding, never training data."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml import moisture_regional, pipeline, training_tables as T


def test_synthetic_labels_are_rejected():
    df = pd.DataFrame({"label_type": ["observed_verified", "synthetic"], "label_source": ["a", "b"]})
    with pytest.raises(T.TableError):
        T.check_labels(df, "t")


def test_user_reported_labels_do_not_train_automatically():
    df = pd.DataFrame({"label_type": ["observed_verified", "user_reported"], "label_source": ["a", "b"]})
    assert len(T.check_labels(df, "t")) == 1


def test_missing_source_is_rejected():
    with pytest.raises(T.TableError):
        T.check_labels(pd.DataFrame({"label_type": ["weak_label"], "label_source": [None]}), "t")


def test_training_is_gated_on_coverage():
    assert pipeline.train_crop([])["status"] == "collecting_data"
    rows = [{"gov": "hama", "agri_year": 2022, "crop": "wheat", "label_type": "weak_label", "label_source": "t", "obs": []}] * 3
    assert pipeline.train_crop(rows)["status"] == "collecting_data"
    assert pipeline.train_stress(pd.DataFrame())["status"] == "collecting_data"


def test_crop_training_code_path_runs_with_enough_labelled_series(tmp_path, monkeypatch):
    monkeypatch.setenv("AGRIPILOT_ARTIFACTS", str(tmp_path))
    import importlib
    import ml.common
    importlib.reload(ml.common)
    rows = []
    rng = np.random.default_rng(0)
    for g in ("hama", "aleppo", "hasakah"):
        for y in (2021, 2022):
            for crop, peak in (("wheat", 3.0), ("cotton", 8.0)):
                for _ in range(3):
                    obs = []
                    for k in range(26):
                        d = pd.Timestamp(y, 9, 5) + pd.Timedelta(days=14 * k)
                        v = 0.2 + 0.6 * np.exp(-((k / 3 - peak) / 1.5) ** 2) + rng.normal(0, 0.02)
                        obs.append([d.date().isoformat(), float(v), float(v) * 0.5])
                    rows.append({"gov": g, "agri_year": y, "crop": crop, "label_type": "observed_verified", "verification_status": "verified", "label_source": "test-scaffold-only", "obs": obs})
    out = pipeline.train_crop(rows)
    assert out["status"] in ("evaluated_model", "candidate_rejected")
    assert out["validation"] == "leave-one-governorate-out" and "macro_f1_majority_baseline" in out


def test_soil_moisture_parser_drops_incomplete_days_and_never_fills():
    from ml.data_sources import parse_soil_moisture
    t = [f"2020-01-01T{h:02d}:00" for h in range(24)] + [f"2020-01-02T{h:02d}:00" for h in range(24)]
    full = [0.2] * 24 + [0.25] * 10 + [None] * 14
    h = {"time": t, "soil_moisture_0_to_7cm": full, "soil_moisture_7_to_28cm": full, "soil_moisture_28_to_100cm": full}
    out = parse_soil_moisture(h)
    assert [r["day"] for r in out] == ["2020-01-01"]


def test_regional_moisture_uses_only_past_information_for_features():
    idx = pd.date_range("2018-01-01", periods=400, freq="D")
    w = pd.DataFrame({"day": idx, "tmax_c": 20.0, "tmin_c": 8.0, "rain_mm": 0.0, "et0_mm": 3.0})
    s = pd.DataFrame({"day": idx, "sm_0_7": np.linspace(0.1, 0.3, 400), "sm_7_28": 0.2, "sm_28_100": 0.25})
    import tempfile
    from pathlib import Path

    from ml import weather_store
    d = Path(tempfile.mkdtemp())
    w.to_csv(d / "weather_hama.csv", index=False)
    s.to_csv(d / "soilmoisture_hama.csv", index=False)
    import os
    old = os.environ.get("AGRIPILOT_WEATHER_DIR")
    os.environ["AGRIPILOT_WEATHER_DIR"] = str(d)
    try:
        t = moisture_regional.build_table("hama", 35.0, 37.0)
    finally:
        os.environ["AGRIPILOT_WEATHER_DIR"] = old
    assert weather_store is not None
    row = t.iloc[20]
    nxt = t.iloc[20 + 3]
    assert abs(row["y3"] - nxt["rz"]) < 1e-9
    assert row["rain_7"] == 0.0 and row["rz"] != row["y3"]
    assert t.attrs["temporal_alignment_verified"] is False


def test_pipeline_status_is_json_serialisable(centroids_stub):
    from ml.model_status import all_models
    json.dumps(all_models(), default=str)


def test_weather_anomaly_uses_per_governorate_chronological_holdout(tmp_path):
    from ml.weather_anomaly import evaluate_governorate

    weather_dir, output_dir = tmp_path / "weather", tmp_path / "experiment"
    weather_dir.mkdir()
    days = pd.date_range("2001-01-01", "2024-12-31", freq="D")
    doy = days.dayofyear.to_numpy()
    rng = np.random.default_rng(42)
    tmax = 20 + 10 * np.sin(2 * np.pi * doy / 365.25) + rng.normal(0, 2, len(days))
    pd.DataFrame({
        "day": days.strftime("%Y-%m-%d"), "tmax_c": tmax, "tmin_c": tmax - 8,
        "rain_mm": rng.exponential(0.7, len(days)), "et0_mm": 3 + np.sin(2 * np.pi * doy / 365.25),
    }).to_csv(weather_dir / "weather_hama.csv", index=False)

    result = evaluate_governorate(weather_dir, output_dir, "hama")

    assert result["training_period"]["end"] == "2021-12-31"
    assert result["holdout_period"]["start"] == "2022-01-01"
    assert result["labels_used"] == 0 and result["soil_moisture_joined"] is False
    assert result["holdout_period"]["years"] == 3
    assert (output_dir / "weather_anomaly_hama.joblib").is_file()


def test_model_status_imports_in_a_fresh_process():
    subprocess.run(
        [sys.executable, "-c", "from ml.model_status import all_models; assert callable(all_models)"],
        check=True,
        cwd=Path(__file__).resolve().parents[1],
    )


def test_direct_stress_training_input_cannot_bypass_verified_evidence(monkeypatch, tmp_path):
    import pandas as pd
    from ml import pipeline

    monkeypatch.setattr(pipeline, "ARTIFACTS", tmp_path)
    rows = pd.DataFrame({
        "gov": ["hama"] * 40, "year": [2020, 2021] * 20,
        "label": ["drought", "heat"] * 20, "label_type": ["user_reported"] * 40,
        "verification_status": ["pending"] * 40, "sample_weight": [1.0] * 40,
    })
    out = pipeline.train_stress(rows)
    assert out["status"] == "collecting_data"
    assert out["coverage"]["n"] == 0
    assert not (tmp_path / "stress_report.json").exists()


def test_moisture_candidate_requires_verified_utc_alignment(monkeypatch, tmp_path):
    class ExactResidualModel:
        def __init__(self, **_kwargs):
            pass

        def fit(self, _x, _y):
            return self

        def predict(self, x):
            return np.asarray(x)[:, 0]

    monkeypatch.setattr(moisture_regional, "FEATURES", ["signal"])
    monkeypatch.setattr(moisture_regional, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(moisture_regional, "MIN_TRAIN_ROWS", 10)
    monkeypatch.setattr(moisture_regional, "MIN_TEST_ROWS", 10)
    monkeypatch.setattr("sklearn.ensemble.HistGradientBoostingRegressor", ExactResidualModel)
    rows = []
    for day in pd.date_range("2015-01-01", "2018-12-31", freq="D"):
        rows.append({"gov": "hama", "day": day, "year": day.year, "target_year_3": day.year,
                     "target_year_7": day.year, "rz": 0.2, "signal": 0.02,
                     "y3": 0.22, "y7": 0.22})
    table = pd.DataFrame(rows)
    table.attrs["temporal_alignment_verified"] = False
    table.attrs["data_quality"] = {}
    result = moisture_regional.train([table])
    assert result["temporal_alignment_verified"] is False
    assert all(value["status"] != "evaluated_model" for value in result["horizons"].values())
    assert not (tmp_path / "experimental" / "moisture_utc" / "moisture_regional_h3.joblib").exists()


def test_cawa_spatial_evaluation_keeps_mixed_labels_separate(monkeypatch):
    from ml import cawa_experiment

    monkeypatch.setattr(cawa_experiment, "N_ESTIMATORS", 5)
    rows = []
    for region in ("Samarkand", "Fergana", "Khorezm"):
        for label, signal in (("cotton", 0.8), ("wheat", 0.2),
                              ("wheat-other", 0.4), ("wheat-rice", 0.6)):
            for index in range(2):
                rows.append({"region": region, "label_1": label, "count": 24,
                             "X1": signal, "X17": np.nan if index == 0 else signal + 0.01})
    report, model = cawa_experiment.evaluate(pd.DataFrame(rows), min_class_samples=1)
    assert report["validation"] == "leave-one-region-out spatial holdout"
    assert report["classes"] == ["cotton", "wheat", "wheat-other", "wheat-rice"]
    assert "barley" not in report["classes"] and "wheat-other" in report["per_class"]
    assert len(report["confusion_matrix"]) == 4 and len(report["folds"]) == 3
    assert "simpleimputer" in model.named_steps


def test_anomaly_status_reads_only_its_experimental_directory(monkeypatch, tmp_path):
    from ml import model_status

    monkeypatch.setattr(model_status, "ARTIFACTS", tmp_path)
    (tmp_path / "weather_anomaly_report.json").write_text(
        json.dumps({"state": "experimental_model"}), encoding="utf-8"
    )
    assert model_status._environmental_anomaly()["state"] == "unavailable"

    experiment_dir = tmp_path / "experimental" / "weather_anomaly"
    experiment_dir.mkdir(parents=True)
    govs = ("hasakah", "aleppo", "hama", "suwayda", "tartus")
    for gov in govs:
        (experiment_dir / f"weather_anomaly_{gov}.joblib").touch()
    report = {"features": ["tmax_c", "tmin_c", "log1p_rain_mm", "et0_mm"],
              "governorates": {gov: {"state": "experimental_model"} for gov in govs}}
    (experiment_dir / "weather_anomaly_report.json").write_text(json.dumps(report), encoding="utf-8")

    status = model_status._environmental_anomaly()
    assert status["state"] == "experimental_model"
    assert status["artifact"]["files"] == {gov: True for gov in govs}
    assert status["inference_enabled"] is False


def test_external_cawa_candidate_is_reported_but_not_loaded(monkeypatch, tmp_path):
    from ml import model_status, registry

    monkeypatch.setattr(model_status, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(registry, "dtw", lambda: None)
    monkeypatch.setattr(registry, "artifact_status", lambda _name: {"artifact_present": False})
    candidate_dir = tmp_path / "experimental" / "cawa_crop"
    candidate_dir.mkdir(parents=True)
    (candidate_dir / "cawa_crop_candidate.joblib").touch()
    report = {"state": "experimental_model", "macro_f1": {"random_forest": 0.4},
              "per_class": {"cotton": {"f1-score": 0.9}}, "validation": "leave-one-region-out spatial holdout",
              "n_samples": 7000, "classes": ["cotton", "wheat"],
              "balanced_accuracy": {"random_forest": 0.4}}
    (candidate_dir / "cawa_crop_report.json").write_text(json.dumps(report), encoding="utf-8")

    status = model_status._crop()

    assert status["state"] == "experimental_model" and status["inference_enabled"] is False
    assert status["external_candidates"]["cawa"]["artifact_present"] is True
    assert status["external_candidates"]["cawa"]["artifact_loaded"] is False
    assert status["external_candidates"]["cawa"]["evaluated"] is True
