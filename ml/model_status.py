"""One honest status per model, in the vocabulary of the decisions log:

rule_based | collecting_data | experimental_model | evaluated_model | unavailable
"""
from __future__ import annotations

import datetime as dt

from . import registry, training_tables as T, weather_store, yield_admin
from .common import ARTIFACTS, load_json

STATES = ("rule_based", "collecting_data", "experimental_model", "evaluated_model", "unavailable")


def _crop() -> dict:
    rows = T.load_crop_series()
    cov = T.coverage(rows, "crop") if rows else {"n": 0, "classes": {}, "governorates": 0, "years": 0}
    rep = load_json(ARTIFACTS / "crop_report.json", {}) or {}
    cawa_report_path = ARTIFACTS / "experimental" / "cawa_crop" / "cawa_crop_report.json"
    cawa_artifact_path = ARTIFACTS / "experimental" / "cawa_crop" / "cawa_crop_candidate.joblib"
    cawa_report = load_json(cawa_report_path, {}) or {}
    cawa_candidate = None
    if cawa_report:
        cawa_candidate = {
            "state": "experimental_model" if cawa_artifact_path.is_file() else "unavailable",
            "artifact_present": cawa_artifact_path.is_file(),
            "artifact_loaded": False,
            "evaluated": bool(cawa_report.get("macro_f1") and cawa_report.get("per_class")),
            "validation": cawa_report.get("validation"),
            "samples": cawa_report.get("n_samples"),
            "classes": cawa_report.get("classes"),
            "macro_f1": cawa_report.get("macro_f1"),
            "balanced_accuracy": cawa_report.get("balanced_accuracy"),
            "inference_enabled": False,
            "reason": "external Central Asian experiment; independent Syrian validation and sensor compatibility are required",
        }
    external_candidates = {"cawa": cawa_candidate} if cawa_candidate else {}
    _, why = T.eligible(cov)
    model = registry.dtw()
    artifact = registry.artifact_status("dtw")
    if model is not None:
        state = "evaluated_model" if rep and rep.get("beats_baseline") else "experimental_model"
        return {"state": state, "coverage": cov, "report": rep or None,
                "external_candidates": external_candidates,
                "inference_enabled": True, "reason": None if rep else "runtime-approved model has no evaluation report"}
    if artifact["artifact_present"]:
        return {"state": "experimental_model", "coverage": cov, "artifact": artifact,
                "external_candidates": external_candidates,
                "inference_enabled": False, "reason": artifact["reason"]}
    if cawa_candidate and cawa_candidate["artifact_present"]:
        return {"state": "experimental_model", "coverage": cov,
                "external_candidates": external_candidates, "inference_enabled": False,
                "reason": cawa_candidate["reason"]}
    return {"state": "collecting_data" if rows else "unavailable", "coverage": cov,
            "external_candidates": external_candidates, "inference_enabled": False,
            "reason": why if rows else "no labelled satellite series yet",
            "needs": "data/training/crop_series.jsonl"}


def _stress() -> dict:
    df = T.load_stress()
    rep = load_json(ARTIFACTS / "stress_report.json", {}) or {}
    cov = T.coverage(df, "label") if df is not None and len(df) else {"n": 0, "classes": {}, "governorates": 0, "years": 0}
    model = registry.stress_model()
    artifact = registry.artifact_status("stress")
    if not cov["n"]:
        return {"state": "collecting_data", "coverage": cov, "report": rep or None,
                "artifact": artifact if artifact["artifact_present"] else None,
                "inference_enabled": False, "reason": "no independently verified field-stress samples yet",
                "needs": "data/training/stress_samples.csv"}
    if model is not None:
        state = "evaluated_model" if rep and rep.get("beats_baseline") else "experimental_model"
        return {"state": state, "coverage": cov, "report": rep or None, "inference_enabled": True}
    if artifact["artifact_present"]:
        return {"state": "experimental_model", "coverage": cov, "artifact": artifact,
                "inference_enabled": False, "reason": artifact["reason"]}
    _, why = T.eligible(cov) if cov["n"] else (False, "no labelled stress samples yet")
    return {"state": "collecting_data" if cov["n"] else "unavailable", "coverage": cov,
            "inference_enabled": False, "reason": why, "needs": "data/training/stress_samples.csv"}


def _moisture() -> dict:
    candidates = (
        ARTIFACTS / "experimental" / "moisture_utc" / "moisture_regional_report.json",
        ARTIFACTS / "moisture_regional_report.json",
    )
    rep = next((load_json(path, {}) for path in candidates if path.is_file()), {}) or {}
    if not rep:
        from pathlib import Path
        report_path = Path(__file__).resolve().parent / "reports" / "soil_moisture_evaluation_2026-11-29.json"
        rep = load_json(report_path, {}) or {}
    if rep:
        st = [h.get("status") for h in rep.get("horizons", {}).values()]
        state = "evaluated_model" if st and all(x == "evaluated_model" for x in st) else "experimental_model"
        h3 = ARTIFACTS / "experimental" / "moisture_utc" / "moisture_regional_h3.joblib"
        return {"state": state, "report": rep, "inference_enabled": False,
                "experimental_endpoint_available": h3.is_file(),
                "artifact": {"present": h3.is_file(), "loaded": False,
                             "path": str(h3), "horizons": {str(k): v.get("status") for k, v in rep.get("horizons", {}).items()}},
                "reason": "regional candidate is not promoted for field inference"}
    have_wx = [g for g in yield_admin_govs() if weather_store.has_archive(g)]
    return {"state": "unavailable", "inference_enabled": False,
            "reason": "no approved soil-moisture model or validated regional candidate",
            "weather_governorates": len(have_wx)}


def _field_moisture() -> dict:
    model = registry.moisture_model()
    artifact = registry.artifact_status("moisture")
    if artifact["artifact_present"]:
        return {"state": "evaluated_model" if model is not None else "experimental_model",
                "inference_enabled": model is not None, "artifact": artifact,
                "reason": artifact["reason"]}
    return {"state": "rule_based", "inference_enabled": False,
            "reason": "FAO-56 water balance is used without the optional sensor-residual model"}


def yield_admin_govs() -> list[str]:
    from .data_sources import centroids
    return list(centroids())


def _yield() -> dict:
    rep = yield_admin.saved_report()
    if not rep:
        return {"state": "rule_based", "groups": [], "evaluation": "not_run",
                "inference_enabled": False, "scope": "governorate_aggregate",
                "note": "yield evaluation has not been run; no field-level ML model is assumed accepted."}
    out = []
    for e in rep.get("results", []):
        if e.get("available"):
            selected = e["selected"]
            out.append({"crop": e["crop"], "regime": e["regime"], "n": e["n"], "selected": selected,
                        "mae_t_ha": e["loyo"][selected]["mae_t_ha"],
                        "baseline_mae_t_ha": e["loyo"]["gov_median"]["mae_t_ha"],
                        "wape": e["loyo"][selected]["wape"], "state": e["status"]})
    return {"state": "evaluated_model" if any(x["state"] == "evaluated_model" for x in out) else "rule_based",
            "groups": out, "inference_enabled": False, "scope": "governorate_aggregate",
            "note": "official governorate-level evaluation only; not a field prediction or runtime inference model"}


def _field_yield() -> dict:
    model = registry.yield_model()
    artifact = registry.artifact_status("yield")
    if artifact["artifact_present"]:
        return {"state": "evaluated_model" if model is not None else "experimental_model",
                "inference_enabled": model is not None, "artifact": artifact,
                "reason": artifact["reason"]}
    return {"state": "rule_based", "inference_enabled": False,
            "reason": "field yield uses the FAO-56 / FAO-33-style advisory estimate"}


def _stress_proxy() -> dict:
    report = load_json(ARTIFACTS / "experimental" / "stress_simulation" / "stress_simulation_report.json", {}) or {}
    if not report:
        return {"state": "unavailable", "inference_enabled": False,
                "reason": "stress proxy report is unavailable"}
    metrics = report.get("metrics", {})
    model = metrics.get("model", {})
    baseline = metrics.get("previous_day_rule_baseline", {})
    return {"state": "experimental_model",
            "candidate_status": report.get("state"),
            "inference_enabled": False,
            "label_type": report.get("label_type"),
            "n_real": report.get("n_real", 0),
            "validation": report.get("validation"),
            "model_macro_f1": model.get("macro_f1"),
            "baseline_macro_f1": baseline.get("macro_f1"),
            "model_accuracy": model.get("accuracy"),
            "baseline_accuracy": baseline.get("accuracy"),
            "spatial_gate_passed": metrics.get("spatial_gate_passed"),
            "candidate_gate": report.get("candidate_gate"),
            "limitations": report.get("limitations", []),
            "reason": "Rule-derived proxy labels; rejected because the model did not demonstrate the required gain over the previous-day rule."}


def _environmental_anomaly() -> dict:
    experiment_dir = ARTIFACTS / "experimental" / "weather_anomaly"
    report = load_json(experiment_dir / "weather_anomaly_report.json", {}) or {}
    if not report:
        return {"state": "unavailable", "inference_enabled": False,
                "reason": "no isolated weather-only anomaly experiment report is available"}
    govs = report.get("governorates", {})
    from .data_sources import APP_GOVS
    artifacts = {
        gov: (experiment_dir / f"weather_anomaly_{gov}.joblib").is_file()
        for gov in APP_GOVS
    }
    available = [gov for gov in APP_GOVS
                 if artifacts[gov] and govs.get(gov, {}).get("state") == "experimental_model"]
    summary = {key: report.get(key) for key in
               ("created_at", "source", "training_until", "holdout_from", "features", "labels_used",
                "soil_moisture_joined", "runtime_inference_enabled", "interpretation")}
    summary["governorates"] = {
        gov: {key: item.get(key) for key in ("state", "training_period", "holdout_period", "holdout_anomaly_rate")}
        for gov, item in govs.items()
    }
    return {"state": "experimental_model" if len(available) == len(APP_GOVS) else "unavailable",
            "inference_enabled": False, "available_governorates": len(available),
            "artifact": {"present": len(available) == len(APP_GOVS), "files": artifacts,
                         "loaded": False, "feature_order": report.get("features"),
                         "inference_enabled": False},
            "report": summary, "reason": report.get("interpretation")}


def all_models() -> dict:
    return {"as_of": dt.date.today().isoformat(),
            "models": {"yield_admin": _yield(), "yield_field": _field_yield(),
                       "crop_classification": _crop(), "stress": _stress(),
                       "stress_proxy": _stress_proxy(),
                       "soil_moisture_field": _field_moisture(),
                       "soil_moisture_regional": _moisture(),
                       "environmental_anomaly": _environmental_anomaly()},
            "weather_archive": {g: weather_store.has_archive(g) for g in yield_admin_govs()}}
