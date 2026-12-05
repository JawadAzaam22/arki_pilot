"""Regional ERA5-Land soil-moisture forecasting (3/7 days) with strict data guards.

The target is gridded ERA5-Land reanalysis, not a field sensor measurement.
"""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from . import weather_store
from .common import ARTIFACTS, GOVERNORATES, dump_model, save_json

HORIZONS = (3, 7)
LAYERS = ("sm_0_7", "sm_7_28", "sm_28_100")
DEPTH_W = {"sm_0_7": 0.07, "sm_7_28": 0.21, "sm_28_100": 0.72}
FEATURES = ["rz", "sm_top", "rain_1", "rain_3", "rain_7", "rain_14", "tmax_3",
            "et0_3", "et0_7", "doy_sin", "doy_cos", "lat", "lon"]
MIN_GAIN = 0.05
TEST_YEARS = 3
MIN_TRAIN_ROWS = 500
MIN_TEST_ROWS = 100


def artifact_dir():
    return ARTIFACTS / "experimental" / "moisture_utc"


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sm_path(gov: str):
    return weather_store.weather_dir() / f"soilmoisture_{gov}.csv"


def build_table(gov: str, lat: float, lon: float) -> pd.DataFrame | None:
    """One row/day; target y3/y7 is the root-zone reanalysis value observed H days later.

    Only the five operational governorates are permitted. Same-date joins are marked
    verified only when per-file metadata proves a common UTC day boundary and units.
    """
    if gov not in GOVERNORATES:
        raise ValueError(f"Governorate '{gov}' is outside the AgriPilot five-governorate scope")
    from data_hub.build import load_daily_environmental_sources
    wx, sm = load_daily_environmental_sources(gov)
    if wx.empty or sm.empty:
        return None
    weather_days = pd.to_datetime(wx["day"], errors="coerce")
    moisture_days = pd.to_datetime(sm["day"], errors="coerce")
    if weather_days.isna().any() or moisture_days.isna().any():
        raise ValueError(f"{gov}: weather or soil-moisture archive contains invalid daily timestamps")
    if weather_days.duplicated().any() or moisture_days.duplicated().any():
        raise ValueError(f"{gov}: duplicate weather or soil-moisture daily timestamps prevent a safe join")
    weather_expected = pd.date_range(weather_days.min(), weather_days.max(), freq="D")
    moisture_expected = pd.date_range(moisture_days.min(), moisture_days.max(), freq="D")
    quality = {
        "weather_rows": int(len(wx)),
        "soil_moisture_rows": int(len(sm)),
        "weather_duplicate_days": int(weather_days.duplicated().sum()),
        "soil_moisture_duplicate_days": int(moisture_days.duplicated().sum()),
        "weather_missing_dates": int(len(weather_expected.difference(weather_days))),
        "soil_moisture_missing_dates": int(len(moisture_expected.difference(moisture_days))),
        "weather_first_day": weather_days.min().date().isoformat(),
        "weather_last_day": weather_days.max().date().isoformat(),
        "soil_moisture_first_day": moisture_days.min().date().isoformat(),
        "soil_moisture_last_day": moisture_days.max().date().isoformat(),
    }
    from .common import load_json
    weather_path = weather_store.path(gov)
    weather_meta = load_json(weather_path.with_name(weather_path.stem + ".metadata.json"), {}) or {}
    moisture_path = _sm_path(gov)
    moisture_meta = load_json(moisture_path.with_name(moisture_path.stem + ".metadata.json"), {}) or {}
    quality.update({
        "weather_timezone": weather_meta.get("timezone"),
        "weather_model": weather_meta.get("model"),
        "soil_moisture_timezone": moisture_meta.get("timezone"),
        "soil_moisture_model": moisture_meta.get("model"),
        "weather_sha256": _sha256(weather_path),
        "soil_moisture_sha256": _sha256(moisture_path),
    })
    daily_variables = weather_meta.get("daily_variables", {})
    moisture_variables = moisture_meta.get("hourly_variables", {})
    aligned_utc = (
        weather_meta.get("timezone") == "UTC"
        and weather_meta.get("model") == "era5"
        and daily_variables.get("tmax_c") == "degC"
        and daily_variables.get("tmin_c") == "degC"
        and daily_variables.get("rain_mm") == "mm/day"
        and daily_variables.get("et0_mm") == "mm/day"
        and moisture_meta.get("timezone") == "UTC"
        and moisture_meta.get("model") == "era5_land"
        and all(moisture_variables.get(layer) == "m3/m3"
                for layer in ("sm_0_7", "sm_7_28", "sm_28_100"))
    )
    if aligned_utc:
        alignment = "ERA5 daily weather and ERA5-Land soil-moisture means, both UTC, joined on the same calendar date"
    else:
        alignment = "legacy or incomplete timezone/model metadata; same-date join is not verified"
    quality["temporal_alignment_verified"] = bool(aligned_utc)
    quality["temporal_alignment"] = alignment
    w = wx.drop(columns=["day"]).set_index(pd.DatetimeIndex(weather_days))
    s = sm.drop(columns=["day"]).set_index(pd.DatetimeIndex(moisture_days))
    if w.empty or s.empty or not set(LAYERS).issubset(s.columns):
        return None
    d = w.join(s[list(LAYERS)], how="inner").dropna(
        subset=["tmax_c", "rain_mm", "et0_mm", *LAYERS]).sort_index()
    if d.empty:
        return None
    d = d.asfreq("D")
    d["rz"] = sum(d[k] * DEPTH_W[k] for k in LAYERS)
    d["sm_top"] = d["sm_0_7"]
    for n in (1, 3, 7, 14):
        d[f"rain_{n}"] = d["rain_mm"].rolling(n, min_periods=n).sum()
    d["tmax_3"] = d["tmax_c"].rolling(3, min_periods=3).mean()
    d["et0_3"] = d["et0_mm"].rolling(3, min_periods=3).mean()
    d["et0_7"] = d["et0_mm"].rolling(7, min_periods=7).mean()
    doy = d.index.dayofyear.to_numpy()
    d["doy_sin"], d["doy_cos"] = np.sin(2*np.pi*doy/365.25), np.cos(2*np.pi*doy/365.25)
    d["lat"], d["lon"], d["gov"] = lat, lon, gov
    for h in HORIZONS:
        d[f"y{h}"] = d["rz"].shift(-h)
        d[f"target_year_{h}"] = pd.Series(d.index, index=d.index).shift(-h).dt.year
    d["year"] = d.index.year
    result = d.dropna(subset=FEATURES).reset_index()
    result.attrs["data_quality"] = quality
    result.attrs["temporal_alignment_verified"] = bool(aligned_utc)
    return result


def _mae(a, b) -> float:
    return float(np.mean(np.abs(np.asarray(a, dtype=float) - np.asarray(b, dtype=float))))


def _empty_result(reason: str, rows: int = 0) -> dict:
    return {"status": "unavailable", "reason": reason, "label_type": "reanalysis_product",
            "n_rows": int(rows), "horizons": {str(h): {"status": "collecting_data"} for h in HORIZONS}}


def train(tables: list[pd.DataFrame]) -> dict:
    """Train only when valid year/features/targets exist; never cast NaN to int or fit on empty rows."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    usable = [t for t in (tables or []) if isinstance(t, pd.DataFrame) and not t.empty]
    if not usable:
        return _empty_result("No non-empty soil-moisture tables. Download ERA5-Land weather and soil moisture first.")
    alignment_verified = all(bool(t.attrs.get("temporal_alignment_verified")) for t in usable)
    data_quality = {str(t["gov"].iloc[0]): t.attrs.get("data_quality", {}) for t in usable if "gov" in t and len(t)}
    all_ = pd.concat(usable, ignore_index=True)
    all_ = all_[all_["gov"].isin(GOVERNORATES)].copy()
    required = [*FEATURES, "year", "gov", "day", *[f"y{h}" for h in HORIZONS], *[f"target_year_{h}" for h in HORIZONS]]
    missing = [c for c in required if c not in all_.columns]
    if missing:
        return _empty_result(f"Training table is missing columns: {', '.join(missing)}", len(all_))
    all_["day"] = pd.to_datetime(all_["day"], errors="coerce")
    for col in [*FEATURES, "year", *[f"y{h}" for h in HORIZONS], *[f"target_year_{h}" for h in HORIZONS]]:
        all_[col] = pd.to_numeric(all_[col], errors="coerce")
    all_ = all_.replace([np.inf, -np.inf], np.nan)
    all_ = all_.dropna(subset=["year", "gov", "day", *FEATURES])
    all_["year"] = all_["year"].astype(int)
    if all_.empty or all_["year"].empty:
        return _empty_result("No valid rows remain after checking year and feature columns.", len(all_))
    last = int(all_["year"].max())
    test_start = last - TEST_YEARS + 1
    res = {"status": "evaluated", "label_type": "reanalysis_product",
           "product": "ERA5-Land volumetric soil water (0-100 cm depth-weighted)",
           "spatial_resolution_km": 9, "n_rows": int(len(all_)),
           "scope_governorates": list(GOVERNORATES),
           "governorates": int(all_["gov"].nunique()),
           "temporal_alignment": ("UTC ERA5 daily weather and UTC ERA5-Land soil moisture matched by calendar date"
                                  if alignment_verified else
                                  "legacy or incomplete per-file timezone/model metadata; same-date joins are not verified"),
           "temporal_alignment_verified": alignment_verified,
           "data_quality_by_governorate": data_quality,
           "units": {"temperature": "degC", "precipitation": "mm/day", "et0": "mm/day",
                     "soil_moisture": "m3/m3"},
           "split_policy": "hold out by target observation year (not predictor date year) to prevent horizon-boundary leakage",
           "test_years": [int(test_start), int(last)], "horizons": {}}
    output_dir = artifact_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    for h in HORIZONS:
        target = f"y{h}"
        target_year = f"target_year_{h}"
        valid = all_.dropna(subset=[target, target_year]).copy()
        if valid.empty:
            res["horizons"][str(h)] = {"status": "collecting_data", "reason": f"No valid target-year rows for {target}."}
            continue
        valid[target_year] = valid[target_year].astype(int)
        split_last = int(valid[target_year].max())
        split_start = split_last - TEST_YEARS + 1
        tr = valid[valid[target_year] < split_start]
        te = valid[valid[target_year] >= split_start]
        if len(tr) < MIN_TRAIN_ROWS or len(te) < MIN_TEST_ROWS:
            res["horizons"][str(h)] = {
                "status": "collecting_data", "n_train": int(len(tr)), "n_test": int(len(te)),
                "reason": f"Need at least {MIN_TRAIN_ROWS} training and {MIN_TEST_ROWS} test rows with valid {target}."
            }
            continue
        persist = _mae(te[target], te["rz"])
        if not np.isfinite(persist) or persist <= 1e-12:
            res["horizons"][str(h)] = {"status": "collecting_data", "reason": "Persistence baseline is not measurable."}
            continue
        clim = tr.groupby([tr["day"].dt.month, tr["gov"]])[target].mean()
        clim_pred = [clim.get((m, g), np.nan) for m, g in zip(te["day"].dt.month, te["gov"], strict=True)]
        model = HistGradientBoostingRegressor(max_depth=5, learning_rate=0.06, max_iter=250,
                                               random_state=0)
        model.fit(tr[FEATURES], tr[target] - tr["rz"])
        pred = te["rz"] + model.predict(te[FEATURES])
        mae_model = _mae(te[target], pred)
        gain = 1 - mae_model / persist
        spatial_ratios = []
        for gov in GOVERNORATES:
            trg, teg = tr[tr["gov"] != gov], te[te["gov"] == gov]
            if len(teg) < 50 or len(trg) < MIN_TRAIN_ROWS:
                continue
            spatial_model = HistGradientBoostingRegressor(max_depth=5, learning_rate=0.06,
                                                            max_iter=150, random_state=0)
            spatial_model.fit(trg[FEATURES], trg[target] - trg["rz"])
            base_error = _mae(teg[target], teg["rz"])
            if base_error > 1e-12:
                spatial_ratios.append(_mae(teg[target], teg["rz"] + spatial_model.predict(teg[FEATURES])) / base_error)
        spatial_median = float(np.median(spatial_ratios)) if spatial_ratios else None
        accepted = alignment_verified and gain >= MIN_GAIN and spatial_median is not None and spatial_median <= 1.0
        clim_mae = float(np.nanmean(np.abs(te[target].to_numpy() - np.asarray(clim_pred, dtype=float))))
        res["horizons"][str(h)] = {
            "status": "evaluated_model" if accepted else
                      ("candidate_failed_spatial_gate" if gain >= MIN_GAIN and (spatial_median is None or spatial_median > 1.0) else
                       "candidate_unverified_temporal_alignment" if not alignment_verified and gain >= MIN_GAIN else
                       "baseline_better"),
            "n_train": int(len(tr)), "n_test": int(len(te)),
            "test_target_years": sorted(valid.loc[valid[target_year] >= split_start, target_year].unique().astype(int).tolist()),
            "mae_persistence": round(persist, 4), "mae_climatology": round(clim_mae, 4),
            "mae_model": round(mae_model, 4), "gain_vs_persistence": round(float(gain), 3),
            "spatial_holdout_median_mae_ratio": round(spatial_median, 3) if spatial_median is not None else None,
            "spatial_gate_passed": bool(spatial_median is not None and spatial_median <= 1.0)
        }
        if accepted:
            dump_model({"model": model, "features": FEATURES, "horizon": h,
                        "target": "ERA5-Land root-zone soil moisture"},
                       output_dir / f"moisture_regional_h{h}.joblib")
    if all(v["status"] == "collecting_data" for v in res["horizons"].values()):
        res["status"] = "collecting_data"
    report_path = output_dir / "moisture_regional_report.json"
    save_json(report_path, res)
    return res
