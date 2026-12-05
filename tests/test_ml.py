"""ML layer unit tests (offline). Training-pipeline tests live in test_training_pipeline.py."""
import contextlib
import os

import numpy as np

from ml import fuzzy
from ml.bias import BiasCorrector
from ml.cleaning import gpr_smooth, mice_impute
from ml.dtw_classifier import dtw_distance


@contextlib.contextmanager
def ml_enabled():
    old = os.environ.pop("AGRIPILOT_DISABLE_ML", None)
    try:
        yield
    finally:
        if old is not None:
            os.environ["AGRIPILOT_DISABLE_ML"] = old


def test_dtw_band_rejects_large_time_shift():
    t = np.arange(37)
    ref = 0.2 + 0.6 * np.exp(-((t - 12) / 4) ** 2)
    near = 0.2 + 0.6 * np.exp(-((t - 14) / 4) ** 2)
    far = 0.2 + 0.6 * np.exp(-((t - 24) / 4) ** 2)
    assert dtw_distance(near, ref) < 0.05 < dtw_distance(far, ref)


def test_dtw_partial_series_and_too_short():
    t = np.arange(37)
    ref = 0.2 + 0.6 * np.exp(-((t - 12) / 4) ** 2)
    part = ref.copy()
    part[20:] = np.nan
    assert dtw_distance(part, ref) < 0.02
    assert dtw_distance(np.full(37, np.nan), ref) == float("inf")


def test_gpr_rejects_cloud_outliers():
    x = np.arange(0, 150, 5.0)
    y = 0.2 + 0.6 * np.sin(np.pi * x / 150) + np.random.default_rng(0).normal(0, 0.02, len(x))
    y[10], y[20] = 0.02, 0.05
    r = gpr_smooth(x, y, np.arange(0, 150, 10.0))
    assert r["n_rejected"] >= 2 and abs(r["mean"][5] - (0.2 + 0.6 * np.sin(np.pi * 50 / 150))) < 0.1


def test_gpr_few_points_falls_back_to_interpolation():
    r = gpr_smooth([0, 10], [0.2, 0.4], [5.0])
    assert abs(r["mean"][0] - 0.3) < 1e-9 and np.isnan(r["std"][0])


def test_mice_fills_gaps_and_keeps_known_values():
    import pandas as pd
    df = pd.DataFrame({"tmax_c": [30, 32, np.nan, 35, 36.0], "tmin_c": [15, 16, 17, np.nan, 20.0]})
    out = mice_impute(df)
    assert not out.isna().any().any() and out.loc[0, "tmax_c"] == 30


def test_liebig_score_is_minimum_membership():
    for gov in ("hasakah", "tartus"):
        for r in fuzzy.rank(gov, False, "clay_loam"):
            assert r["score"] == min(r["memberships"].values()) == r["memberships"][r["limiting_factor"]]
    rainfed = {r["crop"]: r for r in fuzzy.rank("hasakah", False, "loam")}
    assert set(rainfed) == {"wheat", "barley", "maize", "cotton"}
    assert rainfed["maize"]["limiting_factor"] == "water" and rainfed["maize"]["score"] <= 0.1


def test_trapezoid_membership():
    assert fuzzy.trap(0, 1, 2, 3, 4) == 0 and fuzzy.trap(1.5, 1, 2, 3, 4) == 0.5 and fuzzy.trap(2.5, 1, 2, 3, 4) == 1


def test_bias_shrinks_towards_zero_then_follows_data():
    b = BiasCorrector(shrinkage=5)
    b.update("yield", "hama", -0.4)
    assert -0.1 < b.correction("yield", "hama") < 0
    for _ in range(50):
        b.update("yield", "hama", -0.4)
    assert b.correction("yield", "hama") < -0.3 and b.correction("yield", "aleppo") == 0


def test_artifact_writes_are_atomic_and_leave_no_temp_files(tmp_path):
    from ml.common import load_json, save_json
    f = tmp_path / "x.json"
    save_json(f, {"a": 1})
    save_json(f, {"a": 2})
    assert load_json(f) == {"a": 2} and [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_registry_requires_approved_metadata_before_loading(tmp_path, monkeypatch):
    import ml.registry as registry

    registry.invalidate()
    artifact = tmp_path / "yield_model.joblib"
    artifact.touch()
    metadata = tmp_path / "yield_meta.json"
    monkeypatch.setitem(registry._SPECS, "yield", (artifact, metadata))
    monkeypatch.delenv("AGRIPILOT_DISABLE_ML", raising=False)

    metadata.write_text('{"meta":{"version":"bootstrap-prior-v1","n_real":0}}', encoding="utf-8")
    assert registry._get("yield", artifact, lambda: object()) is None
    assert registry.artifact_status("yield")["inference_enabled"] is False

    metadata.write_text('{"meta":{"version":"verified-v1","n_real":12,"validation_passed":true,"runtime_approved":true}}', encoding="utf-8")
    registry.invalidate()
    model = object()
    assert registry._get("yield", artifact, lambda: model) is model
    assert registry.artifact_status("yield")["inference_enabled"] is True
    registry.invalidate()


def test_registry_tolerates_incompatible_approved_artifact(tmp_path, monkeypatch):
    import ml.registry as registry

    artifact = tmp_path / "yield_model.joblib"
    artifact.touch()
    metadata = tmp_path / "yield_meta.json"
    metadata.write_text('{"meta":{"version":"verified-v1","n_real":12,"validation_passed":true,"runtime_approved":true}}', encoding="utf-8")
    monkeypatch.setitem(registry._SPECS, "yield", (artifact, metadata))
    monkeypatch.delenv("AGRIPILOT_DISABLE_ML", raising=False)
    registry.invalidate()

    assert registry._get("yield", artifact, lambda: (_ for _ in ()).throw(ModuleNotFoundError("xgboost"))) is None
    registry.invalidate()


def test_single_wild_harvest_cannot_swing_the_governorate_bias():
    from ml.yield_model import MAX_LOG_ERR, YieldModel
    m = YieldModel.__new__(YieldModel)
    m.pool, m.meta, m.bias = [], {}, BiasCorrector()
    m.observe_outcome(2.0, 20.0, 1.0, "hama", crop=0)
    assert abs(m.bias.state["yield"]["hama"]["sum"]) <= MAX_LOG_ERR + 1e-9
    assert abs(m.bias.correction("yield", "hama")) < 0.12
