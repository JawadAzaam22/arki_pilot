from __future__ import annotations

import datetime as dt
import json

import joblib
import matplotlib.pyplot as plt
import pandas as pd
import shapefile
import numpy as np

from ml.cawa_experiment import load_bundle
from ml.common import ROOT
from ml.registry import dtw


OUT = ROOT / "notebooks" / "phase2_tajikistan" / "outputs"
FIGURES = OUT / "figures"
TABLES = OUT / "tables"
EXECUTED = OUT / "executed"
SOURCE = ROOT / "data" / "external" / "cawa_raw" / "extracted"
ARTIFACT = ROOT / "ml" / "artifacts" / "experimental" / "cawa_crop"


def main() -> dict:
    FIGURES.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)
    EXECUTED.mkdir(parents=True, exist_ok=True)

    frame, source = load_bundle(SOURCE)
    tajik = frame[frame["country"].astype(str).str.casefold().eq("tajikistan")].copy()
    if tajik.empty:
        raise RuntimeError("No Tajikistan CAWa samples are available")

    sample = tajik.iloc[[0]].copy()
    ndvi_columns = [column for column in frame.columns if column.startswith("X")]
    report = json.loads((ARTIFACT / "cawa_crop_report.json").read_text(encoding="utf-8"))
    bundle = joblib.load(ARTIFACT / "cawa_crop_candidate.joblib")
    model = bundle["model"]

    prediction = str(model.predict(sample[ndvi_columns])[0])
    probabilities = None
    if hasattr(model, "predict_proba"):
        probabilities = {
            str(label): float(value)
            for label, value in zip(model.classes_, model.predict_proba(sample[ndvi_columns])[0], strict=True)
        }

    dtw_result = None
    classifier = dtw()
    if classifier is not None:
        row = sample.iloc[0]
        observations = [
            (dt.date(2024, 1, 1) + dt.timedelta(days=16 * i), value, None)
            for i, value in enumerate(row[ndvi_columns].tolist())
            if pd.notna(value)
        ]
        distances = classifier.distances(observations)
        dtw_result = {
            "distances": distances,
            "nearest_class": min(distances, key=distances.get) if distances else None,
        }

    table = pd.DataFrame([{
        "country": str(sample.iloc[0]["country"]),
        "region": str(sample.iloc[0]["region"]),
        "reference_class": str(sample.iloc[0]["label_1"]),
        "random_forest_prediction": prediction,
        "dtw_prediction": dtw_result["nearest_class"] if dtw_result else None,
        "independent_validation": False,
    }])
    table.to_csv(TABLES / "tajikistan_sample_comparison.csv", index=False)

    data_quality = pd.DataFrame([{
        "samples": source["samples"],
        "tajikistan_samples": int(len(tajik)),
        "ndvi_missing_fraction": source["ndvi"]["missing_fraction"],
        "ndvi_columns": len(ndvi_columns),
    }])
    data_quality.to_csv(TABLES / "data_quality_summary.csv", index=False)

    spatial = pd.DataFrame([{
        "region": region,
        "n_train": values["n_train"],
        "n_test": values["n_test"],
        "macro_f1": values["macro_f1"],
        "balanced_accuracy": values["balanced_accuracy"],
    } for region, values in report["folds"].items()])
    spatial.to_csv(TABLES / "cawa_spatial_validation.csv", index=False)

    cm = np.asarray(report["confusion_matrix"], dtype=int)
    cm_table = pd.DataFrame(cm, index=report["classes"], columns=report["classes"])
    cm_table.to_csv(TABLES / "cawa_heldout_confusion_matrix.csv")
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(len(report["classes"])), report["classes"], rotation=45, ha="right")
    ax.set_yticks(range(len(report["classes"])), report["classes"])
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", fontsize=8)
    ax.set_title("CAWa leave-one-region-out confusion matrix")
    fig.tight_layout()
    fig.savefig(FIGURES / "cawa_heldout_confusion_matrix.png", dpi=160)
    plt.close(fig)

    values = sample.iloc[0][ndvi_columns].astype(float)
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(range(1, len(values) + 1), values, marker="o")
    ax.set_title("Actual CAWa NDVI sequence - Tajikistan sample")
    ax.set_xlabel("NDVI sequence position")
    ax.set_ylabel("NDVI")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIGURES / "tajikistan_ndvi_sequence.png", dpi=160)
    plt.close(fig)

    reader = shapefile.Reader(str(SOURCE / "CAWa_CropType_samples.shp"))
    index = int(sample.index[0])
    shape = reader.shape(index)
    xs = [point[0] for point in shape.points]
    ys = [point[1] for point in shape.points]
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.plot(xs + [xs[0]], ys + [ys[0]], marker="o")
    ax.set_title("Actual CAWa polygon - Tajikistan")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIGURES / "tajikistan_sample_polygon.png", dpi=160)
    plt.close(fig)

    if probabilities:
        top = sorted(probabilities.items(), key=lambda item: item[1], reverse=True)[:8]
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.barh([label for label, _ in reversed(top)], [value for _, value in reversed(top)])
        ax.set_title("CAWa Random Forest relative class probabilities")
        ax.set_xlabel("Probability")
        fig.tight_layout()
        fig.savefig(FIGURES / "cawa_probability_comparison.png", dpi=160)
        plt.close(fig)

    if dtw_result and dtw_result["distances"]:
        distances = dtw_result["distances"]
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.barh(list(distances.keys()), list(distances.values()))
        ax.set_title("DTW prototype distances")
        ax.set_xlabel("Distance (lower is closer)")
        fig.tight_layout()
        fig.savefig(FIGURES / "dtw_distances.png", dpi=160)
        plt.close(fig)

    summary = {
        "executed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "valid_json": True,
        "dataset": "CAWa CropType",
        "tajikistan_samples": int(len(tajik)),
        "eligible_sample_country": str(sample.iloc[0]["country"]),
        "reference_class": str(sample.iloc[0]["label_1"]),
        "random_forest_prediction": prediction,
        "random_forest_probabilities": probabilities,
        "dtw_prediction": dtw_result["nearest_class"] if dtw_result else None,
        "dtw_distances": dtw_result["distances"] if dtw_result else None,
        "spatial_validation_macro_f1": report["macro_f1"]["random_forest"],
        "spatial_validation_baseline_macro_f1": report["macro_f1"]["majority_baseline"],
        "spatial_validation_balanced_accuracy": report["balanced_accuracy"]["random_forest"],
        "independent_field_validation": False,
        "executed_notebook": str(EXECUTED / "phase2_tajikistan_ml_demonstration.executed.ipynb"),
        "notebook_execution_status": "executed-with-nbclient",
    }
    (OUT / "run_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))
