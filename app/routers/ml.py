from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import TrainingSample

router = APIRouter()


class AnomalyInput(BaseModel):
    governorate: str
    day: str
    tmax_c: float = Field(ge=-50, le=60)
    tmin_c: float = Field(ge=-50, le=60)
    rain_mm: float = Field(ge=0, le=1000)
    et0_mm: float = Field(ge=0, le=30)


class CAWaInput(BaseModel):
    features: dict[str, float] = Field(default_factory=dict)


class RegionalMoistureInput(BaseModel):
    horizon: int = Field(default=3, ge=1, le=7)
    governorate: str = "hama"
    features: dict[str, float] = Field(default_factory=dict)


@router.get("/status")
def status(db: Session = Depends(get_db)):
    """Which models are trained, trained artifacts present, and how much real feedback has been collected."""
    from ml import registry
    counts = dict(db.execute(select(TrainingSample.kind, func.count()).group_by(TrainingSample.kind)).all())
    unused = dict(db.execute(select(TrainingSample.kind, func.count()).where(TrainingSample.used_at.is_(None))
                             .group_by(TrainingSample.kind)).all())
    return {**registry.status(), "real_samples": counts, "real_samples_not_yet_retrained": unused}


@router.get("/scope")
def scope():
    """Which parts rest on real data, physics or rules, and the state of each ML model (collecting_data / experimental / evaluated ...)."""
    from ml import scope as S
    return S.components()


@router.get("/models")
def models():
    from ml.model_status import all_models
    return all_models()


@router.get("/data/status")
def data_status():
    from ml import pipeline, weather_store
    from ml.data_sources import APP_GOVS
    from ml.model_status import yield_admin_govs
    extra = [g for g in yield_admin_govs() if g not in APP_GOVS]
    return {"job": pipeline.JOB, "weather": {g: weather_store.has_archive(g) for g in APP_GOVS},
            "weather_extra": {g: weather_store.has_archive(g) for g in extra}}


@router.post("/data/weather")
def data_weather(x_device_key: str = Header(default="")):
    """Start the real-weather download in the background (admin key required outside development)."""
    if settings.app_env == "production" and x_device_key != (settings.admin_api_key or settings.device_api_key):
        raise HTTPException(401, "مفتاح غير صحيح")
    from ml import pipeline
    return {"started": pipeline.start_weather_job()}


@router.get("/yield-report")
def yield_report():
    """Model comparison for the administrative yield model (leave-one-year / leave-one-governorate-out)."""
    from ml import yield_admin
    return yield_admin.report()


@router.post("/retrain")
def retrain(x_device_key: str = Header(default="")):
    if x_device_key != (settings.admin_api_key or settings.device_api_key):
        raise HTTPException(401, "مفتاح غير صحيح")
    from ml import pipeline
    return pipeline.run_all()


def anomaly_day_of_year(day) -> int:
    """Day of year on the 365-day calendar used in training (ml.weather_anomaly._doy): Feb 29 is folded away in leap years."""
    import calendar
    doy = day.timetuple().tm_yday
    if calendar.isleap(day.year) and day.month > 2:
        doy -= 1
    return min(doy, 365)


@router.post("/experimental/weather-anomaly")
def weather_anomaly_predict(payload: AnomalyInput):
    """Run an isolated external weather-anomaly artifact. This is an anomaly score, never crop damage probability."""
    import datetime as dt
    import numpy as np
    import joblib
    from ml.common import ARTIFACTS
    from ml.data_sources import APP_GOVS

    gov = payload.governorate.lower()
    if gov not in APP_GOVS:
        raise HTTPException(422, f"محافظة خارج نطاق النموذج التجريبي: {payload.governorate}")
    artifact = ARTIFACTS / "experimental" / "weather_anomaly" / f"weather_anomaly_{gov}.joblib"
    if not artifact.is_file():
        return {"model": f"weather_anomaly_{gov}", "state": "unavailable", "prediction_date": payload.day,
                "prediction": None, "limitation": "No governorate anomaly artifact is available.", "artifact_loaded": False,
                "scope": "environmental_experiment"}
    try:
        day = dt.date.fromisoformat(payload.day)
    except ValueError as exc:
        raise HTTPException(422, f"تاريخ غير صالح (استخدم YYYY-MM-DD): {payload.day}") from exc
    try:
        bundle = joblib.load(artifact)
        doy = anomaly_day_of_year(day)
        features = np.array([[payload.tmax_c, payload.tmin_c, np.log1p(payload.rain_mm), payload.et0_mm]], dtype=float)
        normalized = (features - bundle["centers"][doy - 1]) / bundle["scales"][doy - 1]
        score = float(bundle["model"].score_samples(normalized)[0])
        anomaly = bool(score <= bundle["threshold"])
        return {"model": f"weather_anomaly_{gov}", "state": "experimental_model", "prediction_date": payload.day,
                "prediction": {"anomaly_score": score, "detected_unusual_condition": anomaly,
                               "threshold": bundle["threshold"], "observations": payload.model_dump()},
                "artifact_loaded": True, "scope": "environmental_experiment",
                "limitation": "Anomaly score is not a probability of crop damage and may reflect unusual weather only."}
    except Exception as exc:
        raise HTTPException(503, f"تعذر تشغيل النموذج التجريبي للطقس: {exc}") from exc


@router.post("/experimental/regional-moisture")
def regional_moisture_predict(payload: RegionalMoistureInput):
    """Report a regional moisture candidate; inference is enabled only for valid saved artifacts."""
    from ml.common import ARTIFACTS
    import joblib

    candidates = [
        ARTIFACTS / "experimental" / "moisture_utc" / f"moisture_regional_h{payload.horizon}.joblib",
        ARTIFACTS / f"moisture_regional_h{payload.horizon}.joblib",
    ]
    artifact = next((path for path in candidates if path.is_file()), None)
    if artifact is None:
        return {"model": f"regional_moisture_h{payload.horizon}", "state": "unavailable",
                "prediction": None, "artifact_loaded": False,
                "scope": "regional_experimental",
                "limitation": f"No saved {payload.horizon}-day regional moisture artifact is available."}
    try:
        bundle = joblib.load(artifact)
        feature_names = bundle.get("features", [])
        feature_values = dict(payload.features)
        if not feature_values:
            from ml.data_sources import centroids
            from ml.moisture_regional import build_table
            gov = payload.governorate.lower()
            if gov not in centroids():
                return {"model": f"regional_moisture_h{payload.horizon}", "state": "experimental_model",
                        "prediction": None, "artifact_loaded": True, "scope": "regional_experimental",
                        "limitation": f"Governorate '{gov}' is outside the regional moisture scope."}
            lat, lon = centroids()[gov]
            table = build_table(gov, lat, lon)
            if table is None or table.empty:
                return {"model": f"regional_moisture_h{payload.horizon}", "state": "experimental_model",
                        "prediction": None, "artifact_loaded": True, "scope": "regional_experimental",
                        "limitation": "No compatible real weather/ERA5-Land row is available for inference."}
            row = table.iloc[-1]
            feature_values = {name: float(row[name]) for name in feature_names if name in table.columns}
        missing = [name for name in feature_names if name not in feature_values]
        if missing:
            return {"model": f"regional_moisture_h{payload.horizon}", "state": "experimental_model",
                    "prediction": None, "artifact_loaded": True, "scope": "regional_experimental",
                    "limitation": f"Missing feature coverage: {', '.join(missing)}"}
        import numpy as np
        values = np.array([[feature_values[name] for name in feature_names]], dtype=float)
        prediction = float(bundle["model"].predict(values)[0])
        return {"model": f"regional_moisture_h{payload.horizon}", "state": "experimental_model",
                "prediction": {"target": bundle.get("target"), "estimate": prediction,
                               "governorate": payload.governorate.lower(), "input_source": "real ERA5-Land/weather archive"
                               if not payload.features else "caller-provided features"},
                "artifact_loaded": True, "scope": "regional_experimental",
                "limitation": "ERA5-Land regional estimate, not a field soil-moisture measurement."}
    except Exception as exc:
        raise HTTPException(503, f"تعذر تشغيل نموذج الرطوبة الإقليمي: {exc}") from exc


@router.post("/experimental/cawa-crop")
def cawa_crop_predict(payload: CAWaInput):
    """CAWa external crop-classification candidate; deliberately separate from Syrian farm records."""
    from ml.common import ARTIFACTS
    import joblib
    import numpy as np
    import pandas as pd

    artifact = ARTIFACTS / "experimental" / "cawa_crop" / "cawa_crop_candidate.joblib"
    report_path = ARTIFACTS / "experimental" / "cawa_crop" / "cawa_crop_report.json"
    if not artifact.is_file():
        return {"model": "cawa_external_crop", "state": "unavailable", "prediction": None,
                "artifact_loaded": False, "scope": "research_only",
                "limitation": "No CAWa external candidate artifact is available."}
    try:
        bundle = joblib.load(artifact)
        feature_names = bundle.get("model_feature_names", bundle.get("features", []))
        if not feature_names:
            import json
            report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
            feature_names = report.get("model", {}).get("features", [])
        feature_values = dict(payload.features)
        sample_meta = None
        if not feature_values:
            from ml.cawa_experiment import load_bundle
            from ml.common import DATA
            frame, _ = load_bundle(DATA / "external" / "cawa_raw" / "extracted")
            tajik = frame[frame["country"].astype(str).str.casefold().eq("tajikistan")]
            if tajik.empty:
                return {"model": "cawa_external_crop", "state": "unavailable", "prediction": None,
                        "artifact_loaded": True, "scope": "research_only",
                        "limitation": "No eligible Tajikistan CAWa sample is available."}
            sample = tajik.iloc[0]
            feature_values = {name: (None if pd.isna(sample[name]) else float(sample[name]))
                              for name in feature_names if name in sample.index}
            sample_meta = {"country": str(sample["country"]), "region": str(sample["region"]),
                           "reference_class": str(sample["label_1"]), "source": "CAWa external polygon sample"}
            feature_values = {name: value for name, value in feature_values.items() if value is not None}
        missing = [name for name in feature_names if name not in feature_values]
        if missing:
            return {"model": "cawa_external_crop", "state": "experimental_model", "prediction": None,
                    "artifact_loaded": True, "scope": "research_only",
                    "limitation": f"Missing compatible CAWa feature coverage: {', '.join(missing)}"}
        values = np.array([[feature_values[name] for name in feature_names]], dtype=float)
        model = bundle["model"]
        predicted = model.predict(values)[0]
        probabilities = model.predict_proba(values)[0].tolist() if hasattr(model, "predict_proba") else None
        return {"model": "cawa_external_crop", "state": "experimental_model",
                "prediction": {"class": str(predicted), "probabilities": probabilities,
                               "sample": sample_meta},
                "artifact_loaded": True, "scope": "research_only",
                "limitation": "Trained on external Uzbekistan/Tajikistan CAWa samples; not a Syrian field classification."}
    except Exception as exc:
        raise HTTPException(503, f"تعذر تشغيل مرشح CAWa الخارجي: {exc}") from exc
