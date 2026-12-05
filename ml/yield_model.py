"""Yield prediction: gradient-boosted regression + conformal prediction intervals + LOYO validation.

* Regressor: XGBoost if installed, otherwise sklearn HistGradientBoosting (same interface).
* Target is log(yield): errors are multiplicative, so intervals are ratios (lo = y/q, hi = y*q).
* Conformal: split-conformal quantiles of |log residual| computed from LOYO (Leave-One-Year-Out)
  out-of-fold predictions, per season-progress bucket -> honest intervals that widen early in the season.
* One national model (location = lat/lon/annual rain, not a governorate one-hot) + BiasCorrector per governorate.
* Online: real harvest outcomes are added with a large weight and also feed the conformal pool and bias layer.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .bias import BiasCorrector
from .common import ARTIFACTS, dump_model, PRIOR_VERSION, load_json, save_json
from .features import YIELD_FEATURES

_MODEL = ARTIFACTS / "yield_model.joblib"
_META = ARTIFACTS / "yield_meta.json"
BUCKETS = [(0.0, 0.45), (0.45, 0.7), (0.7, 0.9), (0.9, 1.01)]
REAL_WEIGHT = 15.0
MAX_LOG_ERR = 0.7
MIN_CROP_POOL = 60


def make_regressor():
    try:
        from xgboost import XGBRegressor
        return XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                            min_child_weight=3, reg_lambda=2.0, random_state=0, n_jobs=2), "xgboost"
    except ImportError:
        from sklearn.ensemble import HistGradientBoostingRegressor
        return HistGradientBoostingRegressor(max_depth=4, learning_rate=0.06, max_iter=250, l2_regularization=1.0,
                                             min_samples_leaf=20, random_state=0), "sklearn-hgb"


def _bucket(progress: float) -> int:
    for i, (lo, hi) in enumerate(BUCKETS):
        if lo <= progress < hi:
            return i
    return len(BUCKETS) - 1


def weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    o = np.argsort(values)
    v, w = values[o], weights[o]
    cw = np.cumsum(w) / w.sum()
    return float(v[min(len(v) - 1, int(np.searchsorted(cw, q)))])


class YieldModel:
    FEATURES = YIELD_FEATURES
    BIAS_KEY = "yield"
    MODEL_FILE = _MODEL
    META_FILE = _META

    def __init__(self):
        self.reg = None
        self.backend = ""
        self.pool: list[dict] = []
        self.alpha = 0.10
        self.meta: dict = {"version": PRIOR_VERSION, "n_real": 0}
        self.bias = BiasCorrector.load()

    @classmethod
    def _xy(cls, df):
        return df[cls.FEATURES].astype(float), np.log(np.clip(df["y"].to_numpy(float), 0.05, None))

    def fit(self, df, weights=None, loyo: bool = True) -> dict:
        """df needs YIELD_FEATURES + 'y' (+ 'year', 'gov'). Returns validation metrics."""
        X, y = self._xy(df)
        w = np.ones(len(df)) if weights is None else np.asarray(weights, float)
        metrics: dict = {}
        if loyo and "year" in df:
            self.pool = []
            oof = np.full(len(df), np.nan)
            for yr in sorted(df["year"].unique()):
                te = (df["year"] == yr).to_numpy()
                m, _ = make_regressor()
                m.fit(X[~te], y[~te], sample_weight=w[~te])
                oof[te] = m.predict(X[te])
            res = np.abs(y - oof)
            for b, c, r, ww in zip(X["progress"], X["crop"], res, w, strict=True):
                self.pool.append({"bucket": _bucket(float(b)), "crop": int(c), "res": float(r), "w": float(ww)})
            metrics["loyo"] = self._metrics(df, y, oof)
        if loyo and "gov" in df:
            oofg = np.full(len(df), np.nan)
            for g in sorted(df["gov"].unique()):
                te = (df["gov"] == g).to_numpy()
                m, _ = make_regressor()
                m.fit(X[~te], y[~te], sample_weight=w[~te])
                oofg[te] = m.predict(X[te])
            metrics["logo_unseen_governorate"] = self._metrics(df, y, oofg)
        self.reg, self.backend = make_regressor()
        self.reg.fit(X, y, sample_weight=w)
        metrics["backend"] = self.backend
        self.meta.update({"metrics": metrics, "n_train": int(len(df))})
        return metrics

    @staticmethod
    def _metrics(df, ylog, pred) -> dict:
        y, p = np.exp(ylog), np.exp(pred)
        full = df["progress"].to_numpy() >= 0.9
        return {"rmse_t_ha": round(float(np.sqrt(np.mean((y - p) ** 2))), 3), "mape": round(float(np.mean(np.abs(y - p) / y)), 3),
                "rmse_t_ha_full_season": round(float(np.sqrt(np.mean((y[full] - p[full]) ** 2))), 3) if full.any() else None,
                "r2": round(float(1 - np.sum((y - p) ** 2) / np.sum((y - y.mean()) ** 2)), 3)}

    def interval_factor(self, progress: float, alpha: float | None = None, crop: int | None = None) -> float:
        """Conformal factor for this season progress; crop-specific when >= MIN_CROP_POOL residuals exist for the crop."""
        a = alpha or self.alpha
        b = _bucket(progress)
        pool = [p for p in self.pool if p["bucket"] == b] or self.pool
        if crop is not None:
            own = [p for p in pool if p.get("crop") == crop]
            if len(own) >= MIN_CROP_POOL:
                pool = own
        if not pool:
            return 1.5
        res = np.array([p["res"] for p in pool])
        w = np.array([p["w"] for p in pool])
        n_eff = w.sum() ** 2 / (w ** 2).sum()
        q = min(1.0, (1 - a) * (1 + 1 / max(n_eff, 1.0)))
        return math.exp(weighted_quantile(res, w, q))

    def predict(self, feats: dict, gov: str | None = None) -> dict:
        x = pd.DataFrame([{c: (float(feats[c]) if feats.get(c) is not None else np.nan) for c in self.FEATURES}])
        raw = float(np.exp(self.reg.predict(x)[0]))
        corr = self.bias.correction(self.BIAS_KEY, gov)
        pt = raw * math.exp(corr)
        k = self.interval_factor(float(feats.get("progress", 1.0)), crop=int(feats["crop"]) if feats.get("crop") is not None else None)
        return {"yield_t_ha": pt, "lo": pt / k, "hi": pt * k, "interval_factor": k, "raw_t_ha": raw, "bias_log": corr,
                "bias_n": self.bias.n(self.BIAS_KEY, gov), "coverage": 1 - self.alpha, "model_version": self.meta.get("version"),
                "n_real": self.meta.get("n_real", 0)}

    def observe_outcome(self, predicted_t_ha: float, actual_t_ha: float, progress: float, gov: str | None,
                        crop: int | None = None) -> None:
        """Cheap immediate update from one harvest: bias layer + conformal pool (no re-fit needed).
        The log-error is clipped to +/-MAX_LOG_ERR so one wrong record (typo, partial harvest) cannot swing a governorate."""
        if predicted_t_ha <= 0 or actual_t_ha <= 0:
            return
        e_raw = math.log(actual_t_ha / predicted_t_ha)
        e = max(-MAX_LOG_ERR, min(MAX_LOG_ERR, e_raw))
        self.bias.update(self.BIAS_KEY, gov, e)
        self.pool.append({"bucket": _bucket(progress), "crop": crop, "res": abs(e_raw), "w": REAL_WEIGHT})
        self.meta["n_real"] = self.meta.get("n_real", 0) + 1

    def save(self) -> None:
        dump_model(self.reg, self.MODEL_FILE)
        save_json(self.META_FILE, {"backend": self.backend, "alpha": self.alpha, "pool": self.pool, "meta": self.meta})
        self.bias.save()

    @classmethod
    def load(cls) -> "YieldModel | None":
        if not cls.MODEL_FILE.exists():
            return None
        import joblib
        m = cls()
        m.reg = joblib.load(cls.MODEL_FILE)
        d = load_json(cls.META_FILE, {})
        m.backend, m.alpha, m.pool, m.meta = d.get("backend", ""), d.get("alpha", 0.1), d.get("pool", []), d.get("meta", {})
        return m
