"""Offline, weather-only anomaly experiment with a chronological holdout.

Scores are exploratory anomaly indicators, not labels, probabilities, diagnoses, or runtime predictions.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from .common import GOVERNORATES, dump_model

INPUT_COLUMNS = ("tmax_c", "tmin_c", "rain_mm", "et0_mm")
FEATURE_NAMES = ("tmax_c", "tmin_c", "log1p_rain_mm", "et0_mm")
MIN_TRAIN_YEARS = 15
MIN_HOLDOUT_YEARS = 3
HOLDOUT_START = dt.date(2022, 1, 1)
TRAINING_END = HOLDOUT_START - dt.timedelta(days=1)
DOY_WINDOW = 15
CONTAMINATION = 0.02
PHYSICAL_LIMITS = {"tmin_c": (-50.0, 60.0), "tmax_c": (-50.0, 60.0), "rain_mm": (0.0, 1000.0), "et0_mm": (0.0, 30.0)}
SCALE_FLOORS = np.array([1.0, 1.0, 0.2, 0.2])


def _read_weather(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"weather archive is missing: {path.name}")
    frame = pd.read_csv(path)
    missing = [column for column in ("day", *INPUT_COLUMNS) if column not in frame.columns]
    if missing:
        raise ValueError(f"{path.name} is missing columns: {missing}")
    frame["day"] = pd.to_datetime(frame["day"], errors="coerce")
    for column in INPUT_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if frame["day"].isna().any() or frame[list(INPUT_COLUMNS)].isna().any().any():
        raise ValueError(f"{path.name} contains missing or invalid dates/weather values")
    if frame["day"].duplicated().any():
        raise ValueError(f"{path.name} contains duplicate dates")
    frame = frame.sort_values("day").reset_index(drop=True)
    values = frame[list(INPUT_COLUMNS)].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError(f"{path.name} contains non-finite weather values")
    for column, (lo, hi) in PHYSICAL_LIMITS.items():
        if not frame[column].between(lo, hi).all():
            raise ValueError(f"{path.name} contains out-of-range {column} values")
    if (frame["tmin_c"] > frame["tmax_c"]).any():
        raise ValueError(f"{path.name} contains daily minimum temperatures above maximum temperatures")
    expected = pd.date_range(frame["day"].iloc[0], frame["day"].iloc[-1], freq="D")
    if len(expected) != len(frame) or not np.array_equal(expected.to_numpy(), frame["day"].to_numpy()):
        raise ValueError(f"{path.name} must contain one contiguous daily row per date")
    return frame


def _doy(day: pd.Series) -> np.ndarray:
    doy = day.dt.dayofyear.to_numpy(dtype=int)
    leap_after_feb = day.dt.is_leap_year.to_numpy() & (day.dt.month.to_numpy() > 2)
    doy[leap_after_feb] -= 1
    return np.minimum(doy, 365)


def _features(frame: pd.DataFrame) -> np.ndarray:
    values = frame[list(INPUT_COLUMNS)].to_numpy(dtype=float, copy=True)
    values[:, 2] = np.log1p(values[:, 2])
    return values


def _climatology(train: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    doy = _doy(train["day"])
    values = _features(train)
    centers = np.empty((365, len(FEATURE_NAMES)), dtype=float)
    scales = np.empty_like(centers)
    for day in range(1, 366):
        distance = np.abs((doy - day + 182) % 365 - 182)
        sample = values[distance <= DOY_WINDOW]
        centers[day - 1] = np.median(sample, axis=0)
        q25, q75 = np.quantile(sample, [0.25, 0.75], axis=0)
        scales[day - 1] = np.maximum((q75 - q25) / 1.349, SCALE_FLOORS)
    return centers, scales


def evaluate_governorate(weather_dir: Path, output_dir: Path, gov: str, split_year: int = 2022) -> dict:
    if gov not in GOVERNORATES:
        raise ValueError(f"out-of-scope governorate: {gov}")
    split = dt.date(split_year, 1, 1)
    frame = _read_weather(weather_dir / f"weather_{gov}.csv")
    train = frame[frame["day"].dt.date < split].copy()
    holdout = frame[frame["day"].dt.date >= split].copy()
    train_years = sorted(train["day"].dt.year.unique().astype(int).tolist())
    holdout_years = sorted(holdout["day"].dt.year.unique().astype(int).tolist())
    if len(train_years) < MIN_TRAIN_YEARS or len(holdout_years) < MIN_HOLDOUT_YEARS:
        raise ValueError(
            f"{gov} needs at least {MIN_TRAIN_YEARS} training years and {MIN_HOLDOUT_YEARS} holdout years; "
            f"found {len(train_years)} and {len(holdout_years)}"
        )

    from sklearn.ensemble import IsolationForest

    centers, scales = _climatology(train)
    train_doy, holdout_doy = _doy(train["day"]), _doy(holdout["day"])
    x_train = (_features(train) - centers[train_doy - 1]) / scales[train_doy - 1]
    x_holdout = (_features(holdout) - centers[holdout_doy - 1]) / scales[holdout_doy - 1]
    model = IsolationForest(n_estimators=150, contamination=CONTAMINATION, random_state=0, n_jobs=1)
    model.fit(x_train)
    train_scores = model.score_samples(x_train)
    threshold = float(np.quantile(train_scores, CONTAMINATION))
    holdout_scores = model.score_samples(x_holdout)
    outliers = holdout_scores <= threshold
    yearly = {}
    years = holdout["day"].dt.year.to_numpy(dtype=int)
    for year in holdout_years:
        mask = years == year
        yearly[str(year)] = {"n": int(mask.sum()), "anomalies": int(outliers[mask].sum()),
                             "anomaly_rate": round(float(outliers[mask].mean()), 4)}

    output_dir.mkdir(parents=True, exist_ok=True)
    dump_model({"model": model, "centers": centers, "scales": scales, "feature_names": FEATURE_NAMES,
                "threshold": threshold, "training_period": [str(train["day"].min().date()), str(train["day"].max().date())],
                "holdout_start": split.isoformat(), "version": "weather-anomaly-iforest-experimental-v1"},
               output_dir / f"weather_anomaly_{gov}.joblib")
    return {
        "governorate": gov,
        "state": "experimental_model",
        "training_period": {"start": str(train["day"].min().date()), "end": str(train["day"].max().date()),
                            "years": len(train_years), "n": int(len(train))},
        "holdout_period": {"start": str(holdout["day"].min().date()), "end": str(holdout["day"].max().date()),
                           "years": len(holdout_years), "n": int(len(holdout))},
        "features": list(FEATURE_NAMES),
        "training_anomaly_rate": CONTAMINATION,
        "holdout_anomaly_rate": round(float(outliers.mean()), 4),
        "holdout_by_year": yearly,
        "labels_used": 0,
        "soil_moisture_joined": False,
        "artifact": f"weather_anomaly_{gov}.joblib",
        "interpretation": "Unsupervised weather anomaly score only; no accuracy, probability, field diagnosis, or runtime inference claim.",
    }


def run_experiment(weather_dir: Path, output_dir: Path, govs=GOVERNORATES, split_year: int = 2022) -> dict:
    if len(set(govs)) != len(govs) or any(gov not in GOVERNORATES for gov in govs):
        raise ValueError(f"governorates must be a unique subset of: {list(GOVERNORATES)}")
    results = {}
    for gov in govs:
        try:
            results[gov] = evaluate_governorate(weather_dir, output_dir, gov, split_year)
        except (FileNotFoundError, ValueError) as exc:
            results[gov] = {"governorate": gov, "state": "unavailable", "reason": str(exc),
                            "labels_used": 0, "soil_moisture_joined": False}
    available = [item for item in results.values() if item["state"] == "experimental_model"]
    return {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "version": "weather-anomaly-experiment-v1",
        "state": "experimental_model" if available else "unavailable",
        "source": "Open-Meteo legacy daily weather CSVs; model identity and timezone metadata are not retained",
        "training_until": (dt.date(split_year, 1, 1) - dt.timedelta(days=1)).isoformat(),
        "holdout_from": dt.date(split_year, 1, 1).isoformat(),
        "method": "per-governorate IsolationForest on day-of-year robust weather anomalies",
        "features": list(FEATURE_NAMES),
        "governorates": results,
        "labels_used": 0,
        "soil_moisture_joined": False,
        "runtime_inference_enabled": False,
        "interpretation": "Temporal holdout diagnostics are not accuracy metrics. Scores are not probabilities, diagnoses, or predictions of crop damage.",
    }
