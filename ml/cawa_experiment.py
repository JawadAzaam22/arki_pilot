"""Spatially evaluated CAWa crop-classification candidate; never loaded by application inference."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .common import ARTIFACTS, DATA, dump_model, save_json

SOURCE_DIR = DATA / "external" / "cawa_raw" / "extracted"
OUTPUT_DIR = ARTIFACTS / "experimental" / "cawa_crop"
MIN_CLASS_SAMPLES = 100
MIN_QUALITY_COUNT = 20
RANDOM_STATE = 0
N_ESTIMATORS = 200
SUPPORTED_CLASSES = ("cotton", "wheat", "wheat-other", "wheat-rice", "maize",
                     "orchard", "rice", "wheat-maize", "fallow", "alfalfa")
ATTRIBUTES = ("country", "region", "date", "year", "label_1", "label_2", "area")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_table(left: pd.DataFrame, right: pd.DataFrame, name: str) -> None:
    left, right = left.reset_index(drop=True), right.reset_index(drop=True)
    if left.shape != right.shape or list(left.columns) != list(right.columns):
        raise ValueError(f"{name} does not match the CAWa RDS reference schema/order")
    for column in left.columns:
        a = pd.to_numeric(left[column], errors="coerce")
        b = pd.to_numeric(right[column], errors="coerce")
        if a.notna().any() or b.notna().any():
            if not np.allclose(a.to_numpy(float), b.to_numpy(float), equal_nan=True, rtol=0, atol=1e-10):
                raise ValueError(f"{name} values do not match the CAWa RDS reference at column {column}")
        elif not left[column].astype(str).equals(right[column].astype(str)):
            raise ValueError(f"{name} values do not match the CAWa RDS reference at column {column}")


def load_bundle(source_dir: Path = SOURCE_DIR) -> tuple[pd.DataFrame, dict]:
    """Validate row identity against the packaged RDS, then pair labels, quality, and NDVI."""
    import rdata
    import shapefile

    shape_path = source_dir / "CAWa_CropType_samples.shp"
    rds_path = source_dir / "CAWa_CropType_samples.rds"
    quality_path = source_dir / "CAWa_CropType_polygon-info.csv"
    series_path = source_dir / "CAWa_CropType_time-series.csv"
    required = (shape_path, shape_path.with_suffix(".dbf"), shape_path.with_suffix(".shx"),
                shape_path.with_suffix(".prj"), rds_path, quality_path, series_path)
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"CAWa bundle is missing required files: {', '.join(missing)}")

    projection = shape_path.with_suffix(".prj").read_text(encoding="utf-8", errors="replace")
    if "WGS_1984" not in projection and "WGS 84" not in projection:
        raise ValueError("CAWa sample shapefile is not identified as WGS 84 / EPSG:4326")
    reader = shapefile.Reader(str(shape_path))
    records = pd.DataFrame([record.as_dict() for record in reader.records()])
    if len(reader.shapes()) != len(records):
        raise ValueError("CAWa shapefile geometry and DBF record counts differ")

    objects = rdata.read_rds(rds_path)
    samples_object = objects.get("samples")
    samples = getattr(samples_object, "data", None)
    quality_reference = objects.get("info")
    series_reference = objects.get("ndvi")
    if not isinstance(samples, pd.DataFrame) or not isinstance(quality_reference, pd.DataFrame) or not isinstance(series_reference, pd.DataFrame):
        raise ValueError("CAWa RDS must contain samples, info, and ndvi tables")
    if not set(ATTRIBUTES).issubset(samples.columns):
        raise ValueError("CAWa RDS sample table is missing required attributes")
    _same_table(records[list(ATTRIBUTES)], samples[list(ATTRIBUTES)], "Shapefile DBF")

    quality = pd.read_csv(quality_path).reset_index(drop=True)
    quality_reference = quality_reference.reset_index(drop=True)
    _same_table(quality, quality_reference, "Polygon quality CSV")
    series = pd.read_csv(series_path)
    series.columns = [f"X{column}" for column in series.columns]
    series = series.reset_index(drop=True)
    series_reference = series_reference.reset_index(drop=True)
    _same_table(series, series_reference, "NDVI time-series CSV")

    if len(records) != len(quality) or len(records) != len(series):
        raise ValueError("CAWa source tables have inconsistent row counts")
    if series.shape[1] != 23:
        raise ValueError(f"Expected 23 NDVI time points, found {series.shape[1]}")
    if not set(("min.cover", "max.cover", "mean.cover", "count")).issubset(quality.columns):
        raise ValueError("CAWa quality CSV is missing coverage fields")
    coverage = quality[["min.cover", "max.cover", "mean.cover"]]
    if quality.isna().any().any() or (quality["count"] < 1).any() or not coverage.apply(
            lambda column: column.between(0, 100).all()).all():
        raise ValueError("CAWa quality table has invalid counts or mean coverage values")

    frame = pd.concat([samples.reset_index(drop=True), quality, series], axis=1)
    summary = {
        "samples": int(len(frame)),
        "crs": "EPSG:4326",
        "countries": {str(k): int(v) for k, v in samples["country"].value_counts().items()},
        "regions": {str(k): int(v) for k, v in samples["region"].value_counts().items()},
        "class_counts": {str(k): int(v) for k, v in samples["label_1"].value_counts().items()},
        "season_label_counts": {str(k): int(v) for k, v in samples["label_2"].value_counts().items()},
        "ndvi": {
            "columns": list(series.columns),
            "missing": int(series.isna().sum().sum()),
            "cells": int(series.size),
            "missing_fraction": float(series.isna().sum().sum() / series.size),
        },
        "quality": {
            name: {
                "min": float(quality[name].min()),
                "median": float(quality[name].median()),
                "max": float(quality[name].max()),
            }
            for name in ("min.cover", "max.cover", "mean.cover", "count")
        },
        "alignment_validation": {
            "shapefile_records_match_rds_attributes_in_order": True,
            "polygon_info_matches_rds_in_order": True,
            "ndvi_matches_rds_in_order": True,
        },
        "source_sha256": {path.name: _sha256(path) for path in required},
    }
    return frame, summary


def _classifier():
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline

    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True),
        RandomForestClassifier(
            n_estimators=N_ESTIMATORS,
            min_samples_leaf=2,
            class_weight="balanced_subsample",
            random_state=RANDOM_STATE,
            n_jobs=1,
        ),
    )


def evaluate(frame: pd.DataFrame, min_class_samples: int = MIN_CLASS_SAMPLES,
             min_quality_count: int = MIN_QUALITY_COUNT) -> tuple[dict, object]:
    from sklearn.metrics import (balanced_accuracy_score, classification_report,
                                 confusion_matrix, f1_score)

    ndvi_columns = [column for column in frame.columns if column.startswith("X")]
    valid_quality = frame["count"].ge(min_quality_count)
    counts = frame.loc[valid_quality, "label_1"].value_counts()
    classes = [label for label in SUPPORTED_CLASSES if counts.get(label, 0) >= min_class_samples]
    if len(classes) < 2:
        raise ValueError("CAWa quality-filtered data has fewer than two supported classes")
    selected = frame.loc[valid_quality & frame["label_1"].isin(classes)].copy()
    if selected["region"].nunique() < 2:
        raise ValueError("Spatial evaluation requires at least two CAWa regions")

    y_true, y_model, y_baseline = [], [], []
    fold_reports = {}
    for region in sorted(selected["region"].unique()):
        train = selected[selected["region"] != region]
        test = selected[selected["region"] == region]
        if train.empty or test.empty:
            continue
        model = _classifier()
        model.fit(train[ndvi_columns], train["label_1"])
        prediction = model.predict(test[ndvi_columns])
        y_true.extend(test["label_1"].tolist())
        y_model.extend(prediction.tolist())
        majority = train["label_1"].value_counts().idxmax()
        y_baseline.extend([majority] * len(test))
        fold_reports[str(region)] = {
            "n_train": int(len(train)),
            "n_test": int(len(test)),
            "majority_baseline_class": str(majority),
            "macro_f1": float(f1_score(test["label_1"], prediction,
                                       labels=classes, average="macro", zero_division=0)),
            "balanced_accuracy": float(balanced_accuracy_score(test["label_1"], prediction)),
        }
    if not y_true:
        raise ValueError("No spatial holdout predictions could be produced")

    report = {
        "state": "experimental_model",
        "candidate_type": "external_crop_classification",
        "source": "CAWa CropType dataset; Central Asia (Uzbekistan and Tajikistan), not Syrian field data",
        "citation": "Remelgado et al. (2020), Scientific Data 7:250, DOI 10.6084/m9.figshare.12047478.v2",
        "license": "Source Cooperative record states CC-BY-4.0; Figshare metadata has no license value. Do not redistribute without confirming the governing license.",
        "inference_enabled": False,
        "runtime_model_registry": False,
        "validation": "leave-one-region-out spatial holdout",
        "quality_policy": {"minimum_polygon_count": int(min_quality_count),
                           "minimum_samples_per_class_after_quality_filter": int(min_class_samples)},
        "classes": classes,
        "n_samples": int(len(selected)),
        "class_counts": {str(k): int(v) for k, v in selected["label_1"].value_counts().items()},
        "regions": sorted(str(value) for value in selected["region"].unique()),
        "folds": fold_reports,
        "macro_f1": {
            "random_forest": float(f1_score(y_true, y_model, labels=classes, average="macro", zero_division=0)),
            "majority_baseline": float(f1_score(y_true, y_baseline, labels=classes, average="macro", zero_division=0)),
        },
        "balanced_accuracy": {
            "random_forest": float(balanced_accuracy_score(y_true, y_model)),
            "majority_baseline": float(balanced_accuracy_score(y_true, y_baseline)),
        },
        "per_class": classification_report(y_true, y_model, labels=classes, output_dict=True, zero_division=0),
        "confusion_matrix": confusion_matrix(y_true, y_model, labels=classes).tolist(),
    }
    candidate = _classifier()
    candidate.fit(selected[ndvi_columns], selected["label_1"])
    return report, candidate


def run_experiment(source_dir: Path = SOURCE_DIR, output_dir: Path = OUTPUT_DIR) -> dict:
    if output_dir.resolve() == ARTIFACTS.resolve():
        raise ValueError("CAWa candidates must be stored outside the production artifact directory")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite existing CAWa experiment output: {output_dir}")
    frame, source_report = load_bundle(source_dir)
    report, model = evaluate(frame)
    report["source_inspection"] = source_report
    report["model"] = {
        "features": [column for column in frame.columns if column.startswith("X")],
        "imputation": "median SimpleImputer fitted inside each spatial-fold pipeline",
        "estimator": "RandomForestClassifier",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    dump_model({"model": model, "classes": report["classes"],
                "metadata": {"source": "CAWa external experimental candidate",
                             "inference_enabled": False}}, output_dir / "cawa_crop_candidate.joblib")
    save_json(output_dir / "cawa_crop_report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate an external CAWa crop-classification candidate.")
    parser.add_argument("--data-dir", type=Path, default=SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    print(json.dumps(run_experiment(args.data_dir, args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
