"""Offline stress-rule proxy experiment; never used by runtime inference."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.water_balance import Day, run_balance
from .common import ALL_CROPS, ARTIFACTS, GOVERNORATES, crops, dump_model, save_json
from .features import STRESS_CLASSES, crop_code, stage_code

FEATURES = [
    "crop", "stage", "ks_lag1", "dr_frac_lag1", "tmax_mean5_lag1",
    "hot_days5_lag1", "tmin_min3_lag1", "rain7_lag1",
]
SOURCE_DIR = ARTIFACTS / "experimental" / "moisture_utc" / "data"
OUTPUT_DIR = ARTIFACTS / "experimental" / "stress_simulation"
MIN_MACRO_F1_GAIN = 0.05


def _validate_metadata(weather: dict, moisture: dict) -> None:
    daily = weather.get("daily_variables", {})
    hourly = moisture.get("hourly_variables", {})
    valid = (
        weather.get("timezone") == "UTC"
        and weather.get("model") == "era5"
        and all(daily.get(key) == unit for key, unit in {
            "tmax_c": "degC", "tmin_c": "degC", "rain_mm": "mm/day", "et0_mm": "mm/day",
        }.items())
        and moisture.get("timezone") == "UTC"
        and moisture.get("model") == "era5_land"
        and all(hourly.get(key) == "m3/m3" for key in ("sm_0_7", "sm_7_28", "sm_28_100"))
    )
    if not valid:
        raise ValueError("Stress simulation requires metadata-verified UTC ERA5 + ERA5-Land inputs and units.")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_sources(data_dir: Path, gov: str) -> tuple[pd.DataFrame, dict[str, str]]:
    weather_path = data_dir / f"weather_{gov}.csv"
    moisture_path = data_dir / f"soilmoisture_{gov}.csv"
    weather_meta_path = weather_path.with_name(f"weather_{gov}.metadata.json")
    moisture_meta_path = moisture_path.with_name(f"soilmoisture_{gov}.metadata.json")
    for path in (weather_path, moisture_path, weather_meta_path, moisture_meta_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required source file is missing: {path}")
    _validate_metadata(
        json.loads(weather_meta_path.read_text(encoding="utf-8")),
        json.loads(moisture_meta_path.read_text(encoding="utf-8")),
    )
    weather = pd.read_csv(weather_path)
    moisture = pd.read_csv(moisture_path)
    for name, table in (("weather", weather), ("soil moisture", moisture)):
        if "day" not in table:
            raise ValueError(f"{gov}: {name} CSV has no day column")
        table["day"] = pd.to_datetime(table["day"], errors="coerce")
        if table["day"].isna().any() or table["day"].duplicated().any():
            raise ValueError(f"{gov}: {name} CSV contains invalid or duplicate daily timestamps")
    if weather["day"].dt.tz is not None or moisture["day"].dt.tz is not None:
        raise ValueError(f"{gov}: expected UTC calendar-day values, not offset timestamps")
    if set(weather["day"]) != set(moisture["day"]):
        raise ValueError(f"{gov}: weather and soil-moisture day sets do not match")
    data = weather.merge(moisture, on="day", how="inner", validate="one_to_one").sort_values("day")
    values = data.drop(columns="day")
    if values.isna().any().any() or not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError(f"{gov}: source table contains missing or non-finite numeric values")
    hashes = {"weather": _sha256(weather_path), "soil_moisture": _sha256(moisture_path)}
    return data, hashes


def _rule_label(index: int, crop, balance: list[dict], weather: pd.DataFrame) -> str | None:
    signals = []
    if balance[index]["ks"] < 1.0:
        signals.append("water")
    recent = weather.iloc[max(0, index - 4):index + 1]
    if len(recent) >= 3:
        if int((recent["tmax_c"] >= crop.heat_c).sum()) >= 2:
            signals.append("heat")
        if bool((recent.tail(3)["tmin_c"] <= crop.frost_c).any()):
            signals.append("frost")
    if len(signals) > 1:
        return None
    return signals[0] if signals else "none"


def build_simulation_rows(data_dir: Path = SOURCE_DIR) -> tuple[pd.DataFrame, dict]:
    records = []
    source_hashes = {}
    overlap_count = 0
    crop_specs = crops()
    if set(crop_specs) != set(ALL_CROPS):
        raise ValueError("Stress simulation crop mapping differs from the supported field-crop schema.")

    for gov in GOVERNORATES:
        environment, hashes = _read_sources(data_dir, gov)
        source_hashes[gov] = hashes
        environment = environment.set_index("day")
        for key in ALL_CROPS:
            crop = crop_specs[key]
            if crop.kind != "field" or not crop.planting_months or crop.stage_days is None:
                continue
            month = min(crop.planting_months)
            for season_year in range(2015, 2025):
                planting_year = season_year if month >= 9 else season_year + 1
                planting = dt.date(planting_year, month, 15)
                end = planting + dt.timedelta(days=crop.stage_days.total - 1)
                season = environment.loc[pd.Timestamp(planting):pd.Timestamp(end)]
                if len(season) != crop.stage_days.total:
                    continue
                days = [
                    Day(day.date(), float(row.et0_mm), float(row.rain_mm))
                    for day, row in season.iterrows()
                ]
                anchors = {
                    day.date(): float(
                        0.07 * row.sm_0_7 + 0.21 * row.sm_7_28 + 0.72 * row.sm_28_100
                    )
                    for day, row in season.iterrows()
                }
                balance = run_balance(crop, "loam", planting, days, anchors=anchors)
                for index in range(7, len(balance)):
                    label = _rule_label(index, crop, balance, season)
                    if label is None:
                        overlap_count += 1
                        continue
                    previous = balance[index - 1]
                    recent5 = season.iloc[index - 5:index]
                    recent3 = season.iloc[index - 3:index]
                    recent7 = season.iloc[index - 7:index]
                    prior_label = _rule_label(index - 1, crop, balance, season)
                    records.append({
                        "gov": gov,
                        "season_year": season_year,
                        "label": label,
                        "previous_day_rule_state": prior_label or "none",
                        "crop": crop_code(key),
                        "stage": stage_code(previous["stage"]),
                        "ks_lag1": float(previous["ks"]),
                        "dr_frac_lag1": float(previous["dr"] / previous["taw"]) if previous["taw"] else 0.0,
                        "tmax_mean5_lag1": float(recent5["tmax_c"].mean()),
                        "hot_days5_lag1": int((recent5["tmax_c"] >= crop.heat_c).sum()),
                        "tmin_min3_lag1": float(recent3["tmin_c"].min()),
                        "rain7_lag1": float(recent7["rain_mm"].sum()),
                    })

    frame = pd.DataFrame.from_records(records)
    if frame.empty or set(frame["label"].unique()) != set(STRESS_CLASSES):
        raise ValueError("Rule-derived experiment did not produce all supported stress classes.")
    details = {
        "source_sha256": source_hashes,
        "n_rule_overlap_days_excluded": overlap_count,
        "n_samples": int(len(frame)),
        "class_counts": {str(k): int(v) for k, v in frame["label"].value_counts().items()},
    }
    return frame, details


def _metrics(y_true: list[str], y_pred: list[str]) -> dict:
    from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, f1_score

    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, labels=STRESS_CLASSES, average="macro", zero_division=0)), 4),
        "per_class": classification_report(
            y_true, y_pred, labels=STRESS_CLASSES, output_dict=True, zero_division=0,
        ),
    }


def run_experiment(output_dir: Path = OUTPUT_DIR) -> dict:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import confusion_matrix

    frame, source_details = build_simulation_rows()
    y_true, y_model, y_persistence, y_majority = [], [], [], []
    folds = {}
    for gov in GOVERNORATES:
        train = frame["gov"] != gov
        test = ~train
        model = RandomForestClassifier(
            n_estimators=300, min_samples_leaf=5, class_weight="balanced_subsample",
            random_state=42, n_jobs=-1,
        )
        model.fit(frame.loc[train, FEATURES], frame.loc[train, "label"])
        predicted = model.predict(frame.loc[test, FEATURES]).tolist()
        truth = frame.loc[test, "label"].tolist()
        persistence = frame.loc[test, "previous_day_rule_state"].tolist()
        majority = [str(frame.loc[train, "label"].mode().iloc[0])] * len(truth)
        model_scores = _metrics(truth, predicted)
        persistence_scores = _metrics(truth, persistence)
        folds[gov] = {
            "n_test": int(test.sum()),
            "model_macro_f1": model_scores["macro_f1"],
            "previous_day_rule_macro_f1": persistence_scores["macro_f1"],
            "model_balanced_accuracy": model_scores["balanced_accuracy"],
            "previous_day_rule_balanced_accuracy": persistence_scores["balanced_accuracy"],
        }
        y_true.extend(truth)
        y_model.extend(predicted)
        y_persistence.extend(persistence)
        y_majority.extend(majority)

    model_metrics = _metrics(y_true, y_model)
    persistence_metrics = _metrics(y_true, y_persistence)
    majority_metrics = _metrics(y_true, y_majority)
    spatial_gate = all(
        scores["model_macro_f1"] >= scores["previous_day_rule_macro_f1"] - 0.05
        for scores in folds.values()
    )
    beats_baseline = model_metrics["macro_f1"] >= persistence_metrics["macro_f1"] + MIN_MACRO_F1_GAIN
    accepted = spatial_gate and beats_baseline
    report = {
        "state": "experimental_candidate" if accepted else "candidate_rejected",
        "experiment": "stress_rule_proxy",
        "label_type": "simulated_rule_proxy",
        "n_real": 0,
        "inference_enabled": False,
        "runtime_registry": False,
        "production_stress_artifact_touched": False,
        "data": source_details,
        "source": "UTC Open-Meteo ERA5 daily weather + ERA5-Land soil-moisture reanalysis",
        "source_scope": "five operational governorates; not field-level observations",
        "label_provenance": (
            "Existing stress rules only: Ks < 1.0, at least 2 heat-threshold days in the last 5, "
            "or any frost-threshold day in the last 3. Overlapping signals are excluded; labels are "
            "rule-derived proxies, not independent diagnoses."
        ),
        "feature_policy": (
            "Features end on the day before the proxy label. NDVI, NDMI, VHI, VCI, ASIS, "
            "forecast data, and user-reported labels are not used."
        ),
        "soil_assumption": "Fixed loam profile for the existing FAO-style balance; no field soil measurements.",
        "features": FEATURES,
        "classes": STRESS_CLASSES,
        "validation": "leave-one-governorate-out spatial holdout; no random split",
        "seed": 42,
        "model": "RandomForestClassifier (300 trees, min_samples_leaf=5, balanced_subsample)",
        "metrics": {
            "model": model_metrics,
            "previous_day_rule_baseline": persistence_metrics,
            "majority_baseline": majority_metrics,
            "model_confusion_matrix": confusion_matrix(y_true, y_model, labels=STRESS_CLASSES).tolist(),
            "baseline_confusion_matrix": confusion_matrix(y_true, y_persistence, labels=STRESS_CLASSES).tolist(),
            "folds": folds,
            "spatial_gate_passed": spatial_gate,
            "beats_previous_day_baseline_by_minimum_gain": beats_baseline,
        },
        "candidate_gate": {
            "minimum_macro_f1_gain": MIN_MACRO_F1_GAIN,
            "requires_spatial_noninferiority": True,
            "accepted": accepted,
        },
        "model_artifact": None,
        "limitations": [
            "The target is generated by current rules, so scores measure rule imitation, not field diagnosis.",
            "Reanalysis-derived labels and fixed planting/soil assumptions are not verified farm observations.",
            "This experiment cannot change collecting_data or enable application inference.",
        ],
    }
    model_path = output_dir / "stress_simulation_candidate.joblib"
    report_path = output_dir / "stress_simulation_report.json"
    if report_path.exists() or model_path.exists():
        raise FileExistsError(f"Refusing to overwrite an existing stress simulation result in {output_dir}")
    if accepted:
        final_model = RandomForestClassifier(
            n_estimators=300, min_samples_leaf=5, class_weight="balanced_subsample",
            random_state=42, n_jobs=-1,
        )
        final_model.fit(frame[FEATURES], frame["label"])
        dump_model(final_model, model_path)
        report["model_artifact"] = model_path.name
    save_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    print(json.dumps(run_experiment(args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
