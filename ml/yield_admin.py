"""Administrative yield model (governorate x crop x water regime x year) trained ONLY on observed official statistics.

Target      actual yield (t/ha) from Ministry of Agriculture statistics (label_type = official_aggregate)
Features    MoA gauge rain (or station-mean rain anomaly for earlier years), governorate normal rain, coarse location,
            and -- when the Open-Meteo weather archive has been downloaded -- season weather summaries
Candidates  gov_median (baseline) | gov_median x rain | ridge | random_forest | hist_gradient_boosting
Validation  leave-one-year-out (temporal) and leave-one-governorate-out (spatial); intervals are cross-fitted so their
            coverage is measured on years that did not help build them
Selection   a candidate replaces the baseline only if it cuts LOYO MAE by >= MIN_GAIN (and is not worse in LOGO by > 10 %)

This is a governorate-level model. It says nothing about the yield of an individual field.
"""
from __future__ import annotations

import datetime as dt
import json
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd

from .common import ARTIFACTS, EXTERNAL
from .data_sources import APP_GOVS

warnings.filterwarnings("ignore", category=UserWarning)

MOA_YIELD = EXTERNAL / "moa_crops_gov_2011_2023.csv"
CENTROIDS = EXTERNAL / "governorate_centroids.csv"
SRC = {"wheat": "wheat_total", "barley": "barley", "maize": "maize", "cotton": "cotton"}
REGIMES = {"wheat": ("rainfed", "irrigated"), "barley": ("rainfed", "irrigated"), "maize": ("irrigated",), "cotton": ("irrigated",)}
MIN_AREA_HA = {"rainfed": 3000, "irrigated": 500}
MIN_GAIN = 0.05
LOGO_TOLERANCE = 1.10
MIN_CONFIDENCE = 0.90
ALPHA = 0.20
PROCESSING_VERSION = "yield-admin-v2-local-first-5gov"
ADMIN_ARTIFACTS = ARTIFACTS / "administrative" / "yield"
RAIN_GOV = {"Al-Hassake": "hasakah", "Al-Raqqa": "raqqa", "Aleppo": "aleppo", "Dair-Ezzor": "deir_ez_zor", "Damascus": "rif_dimashq",
            "Dar'a": "daraa", "Ghab": "ghab", "Hama": "hama", "Homs": "homs", "Idleb": "idlib", "Lattakia": "latakia",
            "Quneitra": "quneitra", "Sweida": "suwayda", "Tartous": "tartus"}
ARCHIVE_FEATURES = ["wx_rain_oct_apr", "wx_tmax_mar_may", "wx_heat_days", "wx_frost_days", "wx_et0_mar_may"]
ERA5_FEATURES = ARCHIVE_FEATURES
BASE_FEATURES = ["rain_ratio", "rain_normal", "rain_is_station", "rain_is_external_estimate", "lat", "lon"]


@lru_cache(maxsize=1)
def rain_table() -> pd.DataFrame:
    """Five-governorate rainfall features, selected local-first by the Data Hub.

    Priority is Ministry of Agriculture governorate gauge, then mapped local station
    mean, then bias-adjusted gridded archive estimate. Every source stays labelled.
    Gridded estimates are predictors only, never observed yield labels.
    """
    from data_hub.build import load_rainfall_feature_layer

    d = load_rainfall_feature_layer(include_unverified_candidates=False)
    if d.empty:
        return pd.DataFrame(columns=["gov", "year", "rain_mm", "rain_ratio", "rain_normal", "rain_src",
                                     "rain_is_station", "rain_is_external_estimate", "rain_source_type", "feature_role", "label_eligible"])
    d = d[d["gov"].isin(APP_GOVS)].copy()
    d["rain_is_station"] = d["rain_src"].eq("station_mean").astype(int)
    d["rain_is_external_estimate"] = d["source_type"].eq("external_gridded_estimate").astype(int)
    return d[["gov", "year", "rain_mm", "rain_ratio", "rain_normal", "rain_src", "rain_is_station",
              "rain_is_external_estimate", "source_type", "feature_role", "label_eligible"]].rename(columns={"source_type": "rain_source_type"})


@lru_cache(maxsize=1)
def _centroids() -> pd.DataFrame:
    return pd.read_csv(CENTROIDS).query("gov in @APP_GOVS")[["gov", "lat", "lon"]]


def _weather_features(gov: str, year: int) -> dict | None:
    from . import weather_store
    f = weather_store.path(gov)
    if not f.exists():
        return None
    df = _read_weather(str(f), f.stat().st_mtime)
    s, e = pd.Timestamp(year - 1, 9, 1), pd.Timestamp(year, 8, 31)
    w = df[(df["day"] >= s) & (df["day"] <= e)]
    if len(w) < 330:
        return None
    mo = w["day"].dt.month
    oa = w[mo.isin([10, 11, 12, 1, 2, 3, 4])]
    ma = w[mo.isin([3, 4, 5])]
    return {"wx_rain_oct_apr": float(oa["rain_mm"].sum()), "wx_tmax_mar_may": float(ma["tmax_c"].mean()),
            "wx_heat_days": float((ma["tmax_c"] >= 32).sum()), "wx_frost_days": float((w[mo.isin([12, 1, 2, 3])]["tmin_c"] <= -2).sum()),
            "wx_et0_mar_may": float(ma["et0_mm"].sum())}


@lru_cache(maxsize=32)
def _read_weather(path: str, mtime: float) -> pd.DataFrame:
    """Use the Data Hub's scoped weather layer while preserving the cache API."""
    from pathlib import Path
    from data_hub.build import load_daily_environmental_sources

    gov = Path(path).stem.removeprefix("weather_")
    wx, _ = load_daily_environmental_sources(gov)
    if wx.empty:
        return wx
    wx["day"] = pd.to_datetime(wx["day"], errors="coerce")
    return wx


def invalidate_caches() -> None:
    for fn in (rain_table, _centroids, observations, evaluate_all, _read_weather, saved_report, evaluate):
        fn.cache_clear()


REPORT_FILE = "yield_admin_report.json"


@lru_cache(maxsize=1)
def saved_report() -> dict | None:
    """The report written by `python -m ml.pipeline yield` (cheap to read; the evaluation itself takes ~30 s)."""
    p = ADMIN_ARTIFACTS / REPORT_FILE
    if not p.exists():
        return None
    try:
        rep = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rep if rep.get("processing_version") == PROCESSING_VERSION else None


def report() -> dict:
    """Saved report if present, otherwise evaluate now."""
    return saved_report() or evaluate_all()


@lru_cache(maxsize=1)
def observations() -> pd.DataFrame:
    """crop, regime, gov, year, y (t/ha), area_ha, label_type, plus feature columns (NaN when the source has no value)."""
    from data_hub.build import load_yield_input, yield_arithmetic_mismatches
    raw = load_yield_input()
    raw = raw[raw["gov"].isin(APP_GOVS)].copy()
    mismatches = {
        (int(row["year"]), row["gov"], row["crop"], row["regime"])
        for row in yield_arithmetic_mismatches(raw)
    }
    rows = []
    for crop, src in SRC.items():
        for regime in REGIMES[crop]:
            p = "rf" if regime == "rainfed" else "ir"
            d = raw[raw["crop"] == src].dropna(subset=[f"{p}_yield", f"{p}_area"])
            d = d[[
                (int(row.year), row.gov, row.crop, p) not in mismatches
                for row in d[["year", "gov", "crop"]].itertuples(index=False)
            ]]
            d = d[(d[f"{p}_area"] >= MIN_AREA_HA[regime]) & (d[f"{p}_yield"] > 0)]
            rows.append(pd.DataFrame({"crop": crop, "regime": regime, "gov": d["gov"].values, "year": d["year"].astype(int).values,
                                      "y": (d[f"{p}_yield"] / 1000.0).values, "area_ha": d[f"{p}_area"].values}))
    df = pd.concat(rows, ignore_index=True).assign(label_type="official_aggregate")
    df = df.merge(rain_table(), on=["gov", "year"], how="left")
    normal = rain_table().drop_duplicates("gov").set_index("gov")["rain_normal"]
    df["rain_normal"] = df["rain_normal"].fillna(df["gov"].map(normal))
    df = df.merge(_centroids(), on="gov", how="left")
    wx = [(_weather_features(g, y) or {}) for g, y in zip(df["gov"], df["year"], strict=True)]
    for c in ARCHIVE_FEATURES:
        df[c] = [w.get(c, np.nan) for w in wx]
    df["rain_is_station"] = df["rain_is_station"].fillna(0).astype(int)
    df["rain_is_external_estimate"] = df["rain_is_external_estimate"].fillna(0).astype(int)
    return df


def _models():
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return {
        "ridge": lambda: make_pipeline(StandardScaler(), Ridge(alpha=3.0)),
        "random_forest": lambda: RandomForestRegressor(n_estimators=300, min_samples_leaf=3, max_features=0.7, random_state=0, n_jobs=1),
        "hist_gradient_boosting": lambda: HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=150, min_samples_leaf=6, l2_regularization=1.0, random_state=0),
    }


def _feature_sets(d: pd.DataFrame) -> dict[str, list[str]]:
    sets = {"rain_local_first": BASE_FEATURES}
    if d[ARCHIVE_FEATURES].notna().all(axis=1).sum() >= 0.8 * len(d) and len(d) >= 40:
        sets["rain_local_first+weather_archive"] = BASE_FEATURES + ARCHIVE_FEATURES
    return sets


def _loyo_predictions(d: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Out-of-year predictions for every candidate. Residual form: log(y / training-gov-median) is learned from features."""
    out: dict[str, list] = {}
    models = _models()
    fsets = _feature_sets(d)
    for yr in sorted(d["year"].unique()):
        tr, te = d[d["year"] != yr], d[d["year"] == yr]
        med = tr.groupby("gov")["y"].median()
        te = te[te["gov"].isin(med.index)]
        if te.empty:
            continue
        tr = tr[tr["gov"].isin(med.index)]
        base_tr, base_te = tr["gov"].map(med).to_numpy(), te["gov"].map(med).to_numpy()
        out.setdefault("gov_median", []).append(te.assign(pred=base_te))
        z_tr = np.log(tr["y"].to_numpy() / base_tr)
        for fname, cols in fsets.items():
            ok_tr = tr[cols].notna().all(axis=1).to_numpy()
            ok_te = te[cols].notna().all(axis=1).to_numpy()
            if ok_tr.sum() < 20 or not ok_te.any():
                continue
            for mname, mk in models.items():
                m = mk().fit(tr.loc[ok_tr, cols].to_numpy(), z_tr[ok_tr])
                t2 = te[ok_te]
                out.setdefault(f"{mname}[{fname}]", []).append(t2.assign(pred=t2["gov"].map(med).to_numpy() * np.exp(m.predict(t2[cols].to_numpy()))))
    return {k: pd.concat(v) for k, v in out.items()}


def _logo_predictions(d: pd.DataFrame, names: list[str]) -> dict[str, pd.DataFrame]:
    """Spatial transfer: governorate never seen in training. Baseline = median of the other governorates."""
    out: dict[str, list] = {}
    models = _models()
    for g in sorted(d["gov"].unique()):
        tr, te = d[d["gov"] != g], d[d["gov"] == g]
        out.setdefault("gov_median", []).append(te.assign(pred=float(tr["y"].median())))
        for n in names:
            if n == "gov_median":
                continue
            mname, fname = n.rstrip("]").split("[")
            cols = _feature_sets(d)[fname]
            ok_tr, ok_te = tr[cols].notna().all(axis=1).to_numpy(), te[cols].notna().all(axis=1).to_numpy()
            if ok_tr.sum() < 20 or not ok_te.any():
                continue
            m = models[mname]().fit(tr.loc[ok_tr, cols].to_numpy(), np.log(tr.loc[ok_tr, "y"].to_numpy()))
            t2 = te[ok_te]
            out.setdefault(n, []).append(t2.assign(pred=np.exp(m.predict(t2[cols].to_numpy()))))
    return {k: pd.concat(v) for k, v in out.items()}


def _metrics(f: pd.DataFrame) -> dict:
    y, p = f["y"].to_numpy(), f["pred"].to_numpy()
    err = y - p
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    return {"n": int(len(f)), "mae_t_ha": round(float(np.abs(err).mean()), 3), "rmse_t_ha": round(float(np.sqrt(np.mean(err ** 2))), 3),
            "wape": round(float(np.abs(err).sum() / y.sum()), 3), "r2": round(1 - float(np.sum(err ** 2)) / ss_tot, 3) if ss_tot > 0 else None}


def _direction_accuracy(f: pd.DataFrame, med: pd.Series) -> float | None:
    """Share of cases where the model got the direction (better/worse than the governorate's usual) right."""
    m = f["gov"].map(med)
    if (f["pred"] == m).all():
        return None
    s = np.sign(f["y"] - m) * np.sign(f["pred"] - m)
    s = s[np.sign(f["y"] - m) != 0]
    return round(float((s > 0).mean()), 3) if len(s) else None


def _beats_baseline(base: pd.DataFrame, cand: pd.DataFrame, n_boot: int = 600) -> float:
    """Share of year-level bootstrap resamples in which the candidate has the lower MAE (1.0 = always better)."""
    m = base.merge(cand, on=["gov", "year"], suffixes=("_b", "_c"))
    diff = (m["y_c"] - m["pred_c"]).abs().to_numpy() - (m["y_b"] - m["pred_b"]).abs().to_numpy()
    yrs = m["year"].to_numpy()
    uy = np.unique(yrs)
    rng = np.random.default_rng(0)
    wins = 0
    for _ in range(n_boot):
        pick = rng.choice(uy, size=len(uy), replace=True)
        wins += np.concatenate([diff[yrs == y] for y in pick]).mean() < 0
    return float(wins / n_boot)


def _crossfit_interval(f: pd.DataFrame) -> dict | None:
    """80 % interval around a prediction, from residuals of OTHER years (coverage measured on the held-out year).
    Two forms are tried -- additive (t/ha) and ratio -- and the narrower one with adequate coverage is kept: ratio intervals
    explode when drought years give yields near zero."""
    if len(f) < 20:
        return None
    y, p, yrs = f["y"].to_numpy(), f["pred"].to_numpy(), f["year"].to_numpy()
    res = {"additive": y - p, "ratio": np.log(y / p)}
    best = None
    for kind, r in res.items():
        hit, wid = [], []
        for yr in np.unique(yrs):
            trn, te = r[yrs != yr], yrs == yr
            if len(trn) < 15:
                continue
            lo, hi = np.quantile(trn, ALPHA / 2), np.quantile(trn, 1 - ALPHA / 2)
            hit.extend((r[te] >= lo) & (r[te] <= hi))
            pt = p[te]
            wid.extend(((hi - lo) * np.ones_like(pt)) if kind == "additive" else (pt * (np.exp(hi) - np.exp(lo))))
        if not hit:
            continue
        cov, width = float(np.mean(hit)), float(np.median(wid))
        lo, hi = float(np.quantile(r, ALPHA / 2)), float(np.quantile(r, 1 - ALPHA / 2))
        cand = {"kind": kind, "lo": round(lo if kind == "additive" else float(np.exp(lo)), 3), "hi": round(hi if kind == "additive" else float(np.exp(hi)), 3),
                "nominal": 1 - ALPHA, "n": int(len(r)), "crossfit_coverage": round(cov, 3), "median_width_t_ha": round(width, 2)}
        if cov >= 0.72 and (best is None or width < best["median_width_t_ha"]):
            best = cand
    return best


@lru_cache(maxsize=None)
def evaluate(crop: str, regime: str) -> dict:
    rep = saved_report()
    if rep:
        for r in rep["results"]:
            if r["crop"] == crop and r["regime"] == regime:
                return r
    return _evaluate(crop, regime)


def _evaluate(crop: str, regime: str) -> dict:
    d = observations()
    d = d[(d["crop"] == crop) & (d["regime"] == regime)].reset_index(drop=True)
    if len(d) < 20:
        return {"crop": crop, "regime": regime, "available": False, "n": int(len(d)), "status": "collecting_data"}
    cand = _loyo_predictions(d)
    keys = set.intersection(*[set(zip(v["gov"], v["year"], strict=True)) for v in cand.values()])
    common = {k: v[[(g, y) in keys for g, y in zip(v["gov"], v["year"], strict=True)]] for k, v in cand.items()}
    gm = d.groupby("gov")["y"].median()
    loyo = {k: {**_metrics(v), "direction_accuracy": None if k == "gov_median" else _direction_accuracy(v, gm)} for k, v in common.items()}
    logo_pred = _logo_predictions(d, list(cand))
    lk = set.intersection(*[set(zip(v["gov"], v["year"], strict=True)) for v in logo_pred.values()])
    logo = {k: _metrics(v[[(g, y) in lk for g, y in zip(v["gov"], v["year"], strict=True)]]) for k, v in logo_pred.items()}
    base = loyo["gov_median"]["mae_t_ha"]
    selected = "gov_median"
    best = min(loyo, key=lambda k: loyo[k]["mae_t_ha"])
    p_better = None
    if best != "gov_median" and loyo[best]["mae_t_ha"] <= (1 - MIN_GAIN) * base and loyo[best]["n"] >= 40:
        p_better = _beats_baseline(common["gov_median"], common[best])
        if p_better >= MIN_CONFIDENCE and (best not in logo or logo[best]["mae_t_ha"] <= LOGO_TOLERANCE * logo["gov_median"]["mae_t_ha"]):
            selected = best
    sel_pred = cand[selected]
    out_of_gov = {g: _metrics(sub) for g, sub in sel_pred.groupby("gov") if len(sub) >= 3}
    return {"crop": crop, "regime": regime, "available": True, "n": int(len(d)), "years": sorted(int(y) for y in d["year"].unique()),
            "governorates": int(d["gov"].nunique()), "mean_t_ha": round(float(d["y"].mean()), 2),
            "rain_source_share": {k: round(float(v), 2) for k, v in d["rain_src"].value_counts(normalize=True, dropna=False).items()},
            "loyo": loyo, "logo": logo, "baseline": "gov_median", "selected": selected,
            "best_candidate": best, "best_gain": round(1 - loyo[best]["mae_t_ha"] / base, 3), "best_beats_baseline_prob": None if p_better is None else round(p_better, 3),
            "gain_vs_baseline": round(1 - loyo[selected]["mae_t_ha"] / base, 3), "interval": _crossfit_interval(sel_pred),
            "by_governorate": out_of_gov, "status": "evaluated_model" if selected != "gov_median" else "baseline_only"}


@lru_cache(maxsize=1)
def evaluate_all() -> dict:
    res = [_evaluate(c, r) for c, regs in REGIMES.items() for r in regs]
    return {"processing_version": PROCESSING_VERSION, "label_type": "official_aggregate", "level": "governorate",
            "scope_governorates": list(APP_GOVS),
            "rainfall_policy": "MoA governorate gauge > mapped local station mean > bias-adjusted cached gridded estimate; source indicators included",
            "weather_archive_note": "Cached Open-Meteo daily archive model identity is not preserved in legacy files; not labelled ERA5-Land",
            "method": "leave-one-year-out and leave-one-governorate-out; intervals cross-fitted",
            "min_gain_to_replace_baseline": MIN_GAIN, "evaluated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "results": res}


def fit_and_save() -> dict:
    """Fit the selected candidate per crop/regime on all observed data and write artifacts + a versioned report."""
    import joblib
    ADMIN_ARTIFACTS.mkdir(parents=True, exist_ok=True)
    invalidate_caches()
    rep = evaluate_all()
    saved_report.cache_clear()
    d_all = observations()
    models = _models()
    for r in rep["results"]:
        if not r.get("available"):
            continue
        d = d_all[(d_all["crop"] == r["crop"]) & (d_all["regime"] == r["regime"])]
        r["artifact"] = None
        if r["selected"] != "gov_median":
            mname, fname = r["selected"].rstrip("]").split("[")
            cols = _feature_sets(d)[fname]
            ok = d[cols].notna().all(axis=1)
            med = d.groupby("gov")["y"].median()
            m = models[mname]().fit(d.loc[ok, cols].to_numpy(), np.log(d.loc[ok, "y"].to_numpy() / d.loc[ok, "gov"].map(med).to_numpy()))
            path = ADMIN_ARTIFACTS / f"yield_admin_{r['crop']}_{r['regime']}.joblib"
            joblib.dump({"model": m, "cols": cols, "gov_median": med.to_dict()}, path)
            r["artifact"] = path.name
    (ADMIN_ARTIFACTS / REPORT_FILE).write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    invalidate_caches()
    return rep


def interval(crop: str, irrigated: bool) -> dict | None:
    regime = "irrigated" if irrigated else "rainfed"
    if regime not in REGIMES.get(crop, ()):
        return None
    return evaluate(crop, regime).get("interval")


def history(crop: str, gov: str, irrigated: bool) -> dict:
    regime = "irrigated" if irrigated else "rainfed"
    d = observations()
    d = d[(d["crop"] == crop) & (d["regime"] == regime) & (d["gov"] == gov)].sort_values("year")
    if d.empty:
        return {"available": False, "series": []}
    return {"available": True, "series": [{"year": int(r.year), "t_ha": round(float(r.y), 2)} for r in d.itertuples()],
            "median_t_ha": round(float(d["y"].median()), 2), "min_t_ha": round(float(d["y"].min()), 2), "max_t_ha": round(float(d["y"].max()), 2)}


if __name__ == "__main__":
    print(json.dumps(fit_and_save() if "--fit" in __import__("sys").argv else report(), ensure_ascii=False, indent=1, default=str))
