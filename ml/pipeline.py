"""One entry point for data download, training and evaluation. No synthetic data in training."""
from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import sys
import threading

import numpy as np

from . import moisture_regional, registry, yield_admin
from . import training_tables as T
from .common import ARTIFACTS, ROOT, save_json

log = logging.getLogger("ml.pipeline")
JOB: dict = {"running": False, "step": None, "done": 0, "total": 0, "result": None, "error": None, "started": None}


def _macro_f1(y, p):
    from sklearn.metrics import f1_score
    return float(f1_score(y, p, average="macro"))


def train_crop(rows: list[dict] | None = None) -> dict:
    from .dtw_classifier import DTWCropClassifier, dtw_multivariate_distance, series_on_agri_grid_multivariate, STEP
    from .data_sources import APP_GOVS
    rows = T.load_crop_series() if rows is None else [T.normalise_obs(r) for r in rows]
    rows = [r for r in rows if r.get("gov") in APP_GOVS
            and r.get("label_type") == "observed_verified"
            and str(r.get("verification_status", "")).casefold() == "verified"]
    cov = T.coverage(rows, "crop") if rows else {"n": 0, "classes": {}, "governorates": 0, "years": 0}
    ok, why = T.eligible(cov)
    if not ok:
        return {"status": "collecting_data", "reason": why, "coverage": cov}
    govs = sorted({r["gov"] for r in rows})
    y_true, y_dtw, y_major = [], [], []
    for g in govs:
        tr, te = [r for r in rows if r["gov"] != g], [r for r in rows if r["gov"] == g]
        clf = DTWCropClassifier()
        clf.build_from_samples(tr)
        if not clf.prototypes:
            continue
        major = max({r["crop"] for r in tr}, key=lambda c: sum(r["crop"] == c for r in tr))
        for r in te:
            ser, _ = series_on_agri_grid_multivariate(r["obs"], STEP)
            d = {}
            for p in clf.prototypes:
                ref = np.column_stack([np.asarray(p["series"], dtype=float), np.asarray(p.get("ndmi_series") or [np.nan] * len(ser), dtype=float)])
                d[p["crop"]] = min(d.get(p["crop"], np.inf), dtw_multivariate_distance(ser, ref))
            if d:
                y_true.append(r["crop"])
                y_dtw.append(min(d, key=d.get))
                y_major.append(major)
    if not y_true:
        return {"status": "collecting_data", "reason": "no series covers a full season", "coverage": cov}
    f1_d, f1_m = _macro_f1(y_true, y_dtw), _macro_f1(y_true, y_major)
    rep = {"label_types": sorted({r["label_type"] for r in rows}), "coverage": cov,
           "validation": "leave-one-governorate-out", "macro_f1_dtw": round(f1_d, 3),
           "macro_f1_majority_baseline": round(f1_m, 3), "beats_baseline": f1_d >= f1_m + 0.05,
           "trained_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "caveat": "Scores depend on label quality; crop classes that labels do not distinguish cannot be separated."}
    clf = DTWCropClassifier()
    if not rep["beats_baseline"]:
        save_json(ARTIFACTS / "crop_candidate_report.json", rep)
        return {"status": "candidate_rejected", **rep}
    clf = DTWCropClassifier()
    clf.build_from_samples(rows)
    if not clf.prototypes:
        return {"status": "collecting_data", "reason": "verified rows did not produce full-season NDVI signatures", "coverage": cov}
    clf.meta.update({"version": "verified-local-ndvi-ndmi-v2", "n_prototypes": len(clf.prototypes), "report": rep,
                     "validation": "leave-one-governorate-out", "probabilities_calibrated": False, "input_label_policy": "observed_verified + verification_status=verified"})
    clf.save()
    save_json(ARTIFACTS / "crop_report.json", rep)
    registry.invalidate()
    return {"status": "evaluated_model", **rep}


def train_stress(df=None) -> dict:
    from .features import STRESS_CLASSES
    from .stress_model import StressModel
    df = T.load_stress() if df is None else df
    from .data_sources import APP_GOVS
    if df is not None and not df.empty:
        if "gov" in df.columns:
            df = df[df["gov"].isin(APP_GOVS)].copy()
        if "label_type" not in df or "verification_status" not in df:
            df = df.iloc[0:0].copy()
        else:
            df = df[(df["label_type"] == "observed_verified")
                    & df["verification_status"].astype(str).str.casefold().eq("verified")].copy()
    cov = T.coverage(df, "label") if df is not None and len(df) else {"n": 0, "classes": {}, "governorates": 0, "years": 0}
    ok, why = T.eligible(cov) if cov["n"] else (False, "no data")
    if not ok:
        return {"status": "collecting_data", "reason": why, "coverage": cov}
    df = df[df["label"].isin(STRESS_CLASSES)].copy()
    if df.empty:
        return {"status": "collecting_data", "reason": "no rows have supported stress labels", "coverage": cov}
    if df["label"].nunique() < 2:
        return {"status": "collecting_data", "reason": "at least two stress classes are required", "coverage": cov}
    sm = StressModel()
    m = sm.fit(df, weights=df["sample_weight"].to_numpy(), validate=True)
    cv = m.get("year_grouped_cv", {})
    from sklearn.metrics import f1_score
    maj = df["label"].mode()[0]
    f1_base = float(f1_score(df["label"], [maj] * len(df), average="macro"))
    rep = {"coverage": cov, "label_types": sorted(df["label_type"].unique()),
           "validation": "year-grouped 5-fold", "macro_f1": cv.get("macro_f1"),
           "macro_f1_majority_baseline": round(f1_base, 3), "log_loss": cv.get("log_loss"),
           "beats_baseline": (cv.get("macro_f1") or 0) >= f1_base + 0.05,
           "caveat": "Only independently verified field diagnoses are eligible; year-grouped CV is not external field validation."}
    if not rep["beats_baseline"]:
        save_json(ARTIFACTS / "stress_candidate_report.json", rep)
        return {"status": "candidate_rejected", **rep}
    sm.meta.update({"version": "verified-local-stress-v1", "report": rep})
    sm.save()
    save_json(ARTIFACTS / "stress_report.json", rep)
    registry.invalidate()
    return {"status": "evaluated_model", **rep}


def train_moisture() -> dict:
    from .data_sources import APP_GOVS, centroids
    tables = []
    coords = centroids()
    for gov in APP_GOVS:
        lat, lon = coords[gov]
        try:
            table = moisture_regional.build_table(gov, lat, lon)
            if table is not None and not table.empty:
                tables.append(table)
        except (OSError, ValueError, KeyError) as exc:
            log.warning("Skipping unusable moisture table for %s: %s", gov, exc)
    if not tables:
        return {"status": "unavailable", "reason": "No non-empty weather + soil-moisture tables. Run: python -m ml.pipeline weather"}
    result = moisture_regional.train(tables)
    registry.invalidate()
    return result


def weather_check() -> dict:
    """Per-governorate health of the weather files, plus any weather_*.csv found in the wrong folder."""
    from . import weather_store
    from .data_sources import APP_GOVS
    res = {g: weather_store.inspect(g) for g in APP_GOVS}
    stray = sorted(str(p) for pat in ("weather_*.csv", "data/weather_*.csv") for p in ROOT.glob(pat)
                   if p.resolve().parent != weather_store.weather_dir().resolve())
    ready = [g for g, v in res.items() if v["usable"]]
    return {"expected_folder": str(weather_store.weather_dir()), "ready": ready, "not_ready": [g for g in res if g not in ready],
            "files_in_wrong_folder": stray, "details": res}


def weather_anomaly_experiment() -> dict:
    default_artifacts = (ROOT / "ml" / "artifacts").resolve()
    if ARTIFACTS.resolve() == default_artifacts:
        raise RuntimeError("Set AGRIPILOT_ARTIFACTS to a new temporary directory before running the anomaly experiment.")
    if ARTIFACTS.exists() and any(ARTIFACTS.iterdir()):
        raise RuntimeError(f"Anomaly experiment output directory must be empty: {ARTIFACTS}")
    from . import weather_anomaly, weather_store
    result = weather_anomaly.run_experiment(weather_store.weather_dir(), ARTIFACTS)
    save_json(ARTIFACTS / "weather_anomaly_report.json", result)
    return result


def calibrate() -> dict:
    r = subprocess.run([sys.executable, "-m", "scripts.calibrate_from_moa"], cwd=ROOT,
                       capture_output=True, text=True, timeout=1800)
    return {"returncode": r.returncode, "tail": (r.stdout or r.stderr)[-400:]}


def download_weather(progress=None, govs=None, soil_moisture: bool = True, wait_quota: bool = False,
                     from_year: int | None = None, weather_timezone: str = "auto",
                     weather_model: str | None = None) -> dict:
    from .data_sources import FIRST_YEAR, fetch_all
    out = fetch_all(y0=from_year or FIRST_YEAR, soil_moisture=soil_moisture, progress=progress, govs=govs,
                    wait_quota=wait_quota, weather_timezone=weather_timezone, weather_model=weather_model)
    yield_admin.invalidate_caches()
    return out


def _safe_step(name, fn):
    try:
        return fn()
    except Exception as exc:
        log.exception("ML pipeline step %s failed", name)
        return {"status": "error", "step": name, "error": str(exc)}


def run_all() -> dict:
    """Run each stage independently so one missing dataset does not suppress later diagnostics."""
    return {
        "yield": _safe_step("yield", yield_admin.fit_and_save),
        "moisture": _safe_step("moisture", train_moisture),
        "crop": _safe_step("crop", train_crop),
        "stress": _safe_step("stress", train_stress),
    }


def start_weather_job() -> bool:
    if JOB["running"]:
        return False

    def work():
        JOB.update(running=True, step="weather", done=0, total=0, result=None, error=None,
                   started=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        try:
            def prog(i, n, gov):
                JOB.update(done=i, total=n, step=f"weather:{gov}")
            from .data_sources import APP_GOVS
            JOB["result"] = download_weather(prog, govs=list(APP_GOVS), soil_moisture=False)
            quota = [v["quota_error"] for v in JOB["result"].values() if "quota_error" in v]
            if quota:
                JOB["warning"] = quota[0]
            successful = [gov for gov, result in JOB["result"].items() if result.get("weather_rows", 0) > 0]
            if not successful:
                JOB["error"] = "No governorate weather archive was downloaded successfully."
            else:
                JOB["step"] = "calibrate"
                JOB["calibration"] = calibrate()
        except Exception as exc:
            JOB["error"] = str(exc)
        finally:
            JOB.update(running=False, step=None)
    threading.Thread(target=work, daemon=True).start()
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    from .model_status import all_models
    commands = {"status": all_models, "weather": download_weather, "yield": yield_admin.fit_and_save,
                "moisture": train_moisture, "crop": train_crop, "stress": train_stress,
                "anomaly": weather_anomaly_experiment, "calibrate": calibrate, "all": run_all}
    if cmd == "weather-check":
        print(json.dumps(weather_check(), ensure_ascii=False, indent=2, default=str))
        return
    if cmd == "weather":
        import argparse
        ap = argparse.ArgumentParser(prog="python -m ml.pipeline weather",
                                     description="Download weather (+ optional ERA5-Land soil moisture) from Open-Meteo. Safe to re-run: finished chunks are skipped.")
        ap.add_argument("--govs", default="app", help="'app' (default) = all five AgriPilot governorates, or a comma-separated subset of those five only")
        ap.add_argument("--no-soil", action="store_true", help="daily weather only (much lighter on the provider's quota)")
        ap.add_argument("--wait-quota", action="store_true", help="on an hourly limit, wait for the next hour instead of stopping")
        ap.add_argument("--from-year", type=int, default=None)
        ap.add_argument("--timezone", choices=("auto", "UTC"), default="auto",
                        help="daily weather day boundary; use UTC when joining UTC ERA5-Land soil moisture")
        ap.add_argument("--weather-model", default=None,
                        help="Open-Meteo model; UTC downloads default to era5_land")
        a = ap.parse_args(sys.argv[2:])
        from .data_sources import APP_GOVS
        govs = list(APP_GOVS) if a.govs in ("", "app") else [g.strip() for g in a.govs.split(",") if g.strip()]
        print(json.dumps(download_weather(govs=govs, soil_moisture=not a.no_soil, wait_quota=a.wait_quota,
                                          from_year=a.from_year, weather_timezone=a.timezone, weather_model=a.weather_model),
                         ensure_ascii=False, indent=2, default=str))
        return
    fn = commands.get(cmd)
    if fn is None:
        raise SystemExit(__doc__)
    print(json.dumps(fn(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
