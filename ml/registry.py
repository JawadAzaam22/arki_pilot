"""Lazy, mtime-aware access to the trained models used by the API services.

Every getter returns None when the model has not been trained yet, so the app degrades gracefully to
its rule-based logic (and says so in the answer's limitations).
"""
from __future__ import annotations

import os
import logging

from .common import ARTIFACTS, load_json
from .dtw_classifier import DTWCropClassifier
from .soil_moisture import SoilMoistureModel
from .stress_model import StressModel
from .yield_model import YieldModel

_SPECS = {
    "dtw": (ARTIFACTS / "dtw_signatures.json", ARTIFACTS / "dtw_signatures.json"),
    "yield": (ARTIFACTS / "yield_model.joblib", ARTIFACTS / "yield_meta.json"),
    "stress": (ARTIFACTS / "stress_model.joblib", ARTIFACTS / "stress_meta.json"),
    "moisture": (ARTIFACTS / "moisture_model.joblib", ARTIFACTS / "moisture_meta.json"),
}
_cache: dict[str, tuple[tuple[float, float], object]] = {}
log = logging.getLogger("ml.registry")


def _read_metadata(name: str) -> tuple[dict, str | None]:
    _, meta_path = _SPECS[name]
    if not meta_path.is_file():
        return {}, "model metadata is missing"
    try:
        document = load_json(meta_path, {}) or {}
    except (OSError, ValueError) as exc:
        return {}, f"model metadata cannot be read: {exc}"
    if not isinstance(document, dict):
        return {}, "model metadata must be an object"
    metadata = document.get("meta", document)
    if not isinstance(metadata, dict):
        return {}, "model metadata must contain an object"
    return metadata, None


def _approval(name: str) -> tuple[bool, dict, str | None]:
    path, _ = _SPECS[name]
    if not path.is_file():
        return False, {}, "model artifact is missing"
    metadata, error = _read_metadata(name)
    if error:
        return False, metadata, error
    n_real = metadata.get("n_real")
    if metadata.get("version") == "bootstrap-prior-v1" or not isinstance(n_real, (int, float)) or isinstance(n_real, bool) or n_real <= 0:
        return False, metadata, "artifact has no verified real training samples"
    if metadata.get("validation_passed") is not True:
        return False, metadata, "independent validation has not passed"
    if metadata.get("runtime_approved") is not True:
        return False, metadata, "artifact has not been approved for runtime inference"
    return True, metadata, None


def artifact_status(name: str) -> dict:
    if name not in _SPECS:
        raise ValueError(f"unknown model artifact: {name}")
    approved, metadata, reason = _approval(name)
    path, meta_path = _SPECS[name]
    present = path.is_file()
    signature = (path.stat().st_mtime if present else -1.0,
                 meta_path.stat().st_mtime if meta_path.exists() else -1.0)
    hit = _cache.get(name)
    loaded = bool(hit and hit[0] == signature and hit[1] is not None)
    if approved and not loaded:
        reason = "artifact is approved but is not loaded for inference in this process"
    return {
        "state": "experimental_model" if present else "unavailable",
        "artifact_present": present,
        "approved_for_inference": approved,
        "loaded": loaded,
        "inference_enabled": approved and loaded,
        "version": metadata.get("version"),
        "n_real": metadata.get("n_real", 0),
        "reason": reason,
    }


def _get(name: str, path, loader):
    if os.getenv("AGRIPILOT_DISABLE_ML") == "1":
        return None
    meta_path = _SPECS[name][1]
    mt = path.stat().st_mtime if path.exists() else -1.0
    meta_mt = meta_path.stat().st_mtime if meta_path.exists() else -1.0
    signature = (mt, meta_mt)
    hit = _cache.get(name)
    if hit and hit[0] == signature:
        return hit[1]
    obj = None
    approved, _, reason = _approval(name)
    if mt >= 0 and approved:
        try:
            obj = loader()
        except Exception as exc:
            log.warning("تعذر تحميل artifact %s؛ سيتم استخدام fallback: %s", name, exc)
    elif mt >= 0:
        log.info("artifact %s is excluded from inference: %s", name, reason)
    _cache[name] = (signature, obj)
    return obj


def dtw() -> DTWCropClassifier | None:
    return _get("dtw", ARTIFACTS / "dtw_signatures.json", DTWCropClassifier.load)


def yield_model() -> YieldModel | None:
    return _get("yield", ARTIFACTS / "yield_model.joblib", YieldModel.load)


def stress_model() -> StressModel | None:
    return _get("stress", ARTIFACTS / "stress_model.joblib", StressModel.load)


def moisture_model() -> SoilMoistureModel | None:
    return _get("moisture", ARTIFACTS / "moisture_model.joblib", SoilMoistureModel.load)


def invalidate() -> None:
    _cache.clear()


def status() -> dict:
    loaded = {"dtw": dtw() is not None, "yield": yield_model() is not None,
              "stress": stress_model() is not None, "moisture": moisture_model() is not None}
    return {"trained": loaded, "loaded_for_inference": loaded,
            "artifacts": {name: artifact_status(name) for name in _SPECS},
            "online": load_json(ARTIFACTS / "online_state.json", {}) or {}}
