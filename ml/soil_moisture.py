"""Root-zone soil moisture forecasting (3-7 days): physics water balance + learned residual correction.

The FAO-56 balance (app.services.water_balance) already forecasts moisture from the weather forecast.
Its errors are systematic (wrong soil/rooting assumptions, biased ET0, NDVI-vs-tabulated Kc, forecast
rain errors). A gradient-boosted model learns  sensor(t+h) - physics(t+h)  from the model's recent drift
(last_resid, resid_mean7) and the forecast drivers, and a conformal band gives the uncertainty per horizon.
With NO sensor the model is not applied (the drift features would be undefined).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bias import BiasCorrector
from .common import ARTIFACTS, dump_model, PRIOR_VERSION, load_json, save_json

_MODEL = ARTIFACTS / "moisture_model.joblib"
_META = ARTIFACTS / "moisture_meta.json"
MOISTURE_FEATURES = ["h", "theta_nom", "dr_frac", "rain_f", "etc_f", "kc", "ks", "awc", "last_resid", "resid_mean7", "irrigated"]
KC_SLOPE, KC_INTERCEPT = 1.36, -0.07


def kc_from_ndvi(ndvi: float, kc_max: float = 1.25) -> float:
    return float(np.clip(KC_SLOPE * ndvi + KC_INTERCEPT, 0.1, kc_max))


class SoilMoistureModel:
    def __init__(self):
        self.reg = None
        self.q80: dict[int, float] = {}
        self.meta: dict = {"version": PRIOR_VERSION, "n_real": 0}
        self.bias = BiasCorrector.load()

    @staticmethod
    def _make():
        from sklearn.ensemble import HistGradientBoostingRegressor
        return HistGradientBoostingRegressor(max_depth=4, learning_rate=0.06, max_iter=200, l2_regularization=1.0,
                                             min_samples_leaf=30, random_state=0)

    def fit(self, df, weights=None, validate: bool = True) -> dict:
        X, y = df[MOISTURE_FEATURES].astype(float), df["resid"].to_numpy(float)
        w = np.ones(len(df)) if weights is None else np.asarray(weights, float)
        metrics: dict = {}
        if validate and "year" in df:
            oof = np.zeros(len(df))
            for yr in sorted(df["year"].unique()):
                te = (df["year"] == yr).to_numpy()
                m = self._make()
                m.fit(X[~te], y[~te], sample_weight=w[~te])
                oof[te] = m.predict(X[te])
            err_ml, err_phys = y - oof, y
            metrics["loyo"] = {"rmse_physics_only_m3m3": round(float(np.sqrt(np.mean(err_phys ** 2))), 4),
                               "rmse_with_ml_m3m3": round(float(np.sqrt(np.mean(err_ml ** 2))), 4)}
            self.q80 = {int(h): float(np.quantile(np.abs(err_ml[(df["h"] == h).to_numpy()]), 0.8)) for h in sorted(df["h"].unique())}
        self.reg = self._make()
        self.reg.fit(X, y, sample_weight=w)
        self.meta.update({"metrics": metrics, "n_train": int(len(df))})
        return metrics

    def predict(self, feats: dict, gov: str | None = None) -> dict:
        x = pd.DataFrame([{c: float(feats[c]) for c in MOISTURE_FEATURES}])
        r = float(self.reg.predict(x)[0]) + self.bias.correction("moisture", gov)
        h = int(feats["h"])
        band = self.q80.get(h, max(self.q80.values(), default=0.05))
        theta = float(np.clip(feats["theta_nom"] + r, 0.02, 0.65))
        return {"theta": theta, "lo": max(0.02, theta - band), "hi": min(0.65, theta + band), "residual": r, "band": band}

    def observe_outcome(self, predicted_theta: float, observed_theta: float, gov: str | None) -> None:
        self.bias.update("moisture", gov, observed_theta - predicted_theta)
        self.meta["n_real"] = self.meta.get("n_real", 0) + 1

    def save(self) -> None:
        dump_model(self.reg, _MODEL)
        save_json(_META, {"q80": self.q80, "meta": self.meta})
        self.bias.save()

    @classmethod
    def load(cls) -> "SoilMoistureModel | None":
        if not _MODEL.exists():
            return None
        import joblib
        m = cls()
        m.reg = joblib.load(_MODEL)
        d = load_json(_META, {}) or {}
        m.q80 = {int(k): v for k, v in d.get("q80", {}).items()}
        m.meta = d.get("meta", m.meta)
        return m
