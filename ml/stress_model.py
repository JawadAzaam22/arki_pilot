"""Stress diagnosis: calibrated multi-class classifier (none / water / heat / frost).

Inputs fuse satellite anomalies (NDVI/NDMI drop), water-balance state (Ks, depletion), recent weather
(heat days, frost margin) and crop stage. Output = class probabilities, used by the app as
'probable <cause> stress with X% confidence' plus the strongest contributing signals.
Farmers' feedback ('the real cause was ...') becomes new labelled rows (online.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import ARTIFACTS, dump_model, PRIOR_VERSION, load_json, save_json
from .features import STRESS_CLASSES, STRESS_FEATURES

_MODEL = ARTIFACTS / "stress_model.joblib"
_META = ARTIFACTS / "stress_meta.json"
REAL_WEIGHT = 10.0


def make_classifier():
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import HistGradientBoostingClassifier
    base = HistGradientBoostingClassifier(max_depth=4, learning_rate=0.08, max_iter=200, l2_regularization=1.0,
                                          min_samples_leaf=20, random_state=0)
    return CalibratedClassifierCV(base, method="sigmoid", cv=3)


class StressModel:
    def __init__(self):
        self.clf = None
        self.meta: dict = {"version": PRIOR_VERSION, "n_real": 0}

    def fit(self, df, weights=None, validate: bool = True) -> dict:
        from sklearn.metrics import accuracy_score, f1_score, log_loss
        X = df[STRESS_FEATURES].astype(float)
        y = df["label"].map({c: i for i, c in enumerate(STRESS_CLASSES)}).to_numpy()
        w = np.ones(len(df)) if weights is None else np.asarray(weights, float)
        metrics: dict = {}
        if validate and "year" in df:
            oof = np.zeros((len(df), len(STRESS_CLASSES)))
            yrs = sorted(df["year"].unique())
            for k in range(5):
                te = df["year"].isin(yrs[k::5]).to_numpy()
                m = make_classifier()
                m.fit(X[~te], y[~te], sample_weight=w[~te])
                p = np.zeros((te.sum(), len(STRESS_CLASSES)))
                p[:, m.classes_] = m.predict_proba(X[te])
                oof[te] = p
            pred = oof.argmax(1)
            metrics["year_grouped_cv"] = {"accuracy": round(float(accuracy_score(y, pred)), 3), "macro_f1": round(float(f1_score(y, pred, average="macro")), 3),
                               "log_loss": round(float(log_loss(y, np.clip(oof, 1e-6, 1), labels=range(len(STRESS_CLASSES)))), 3),
                               "class_share": {c: round(float((y == i).mean()), 3) for i, c in enumerate(STRESS_CLASSES)}}
        self.clf = make_classifier()
        self.clf.fit(X, y, sample_weight=w)
        self.meta.update({"metrics": metrics, "n_train": int(len(df))})
        return metrics

    def predict(self, feats: dict) -> dict:
        x = pd.DataFrame([{c: (float(feats[c]) if feats.get(c) is not None else np.nan) for c in STRESS_FEATURES}])
        p = np.zeros(len(STRESS_CLASSES))
        p[self.clf.classes_] = self.clf.predict_proba(x)[0]
        proba = {c: float(v) for c, v in zip(STRESS_CLASSES, p, strict=True)}
        top = max(proba, key=proba.get)
        return {"proba": proba, "top": top, "confidence": proba[top], "model_version": self.meta.get("version"),
                "n_real": self.meta.get("n_real", 0)}

    def save(self) -> None:
        dump_model(self.clf, _MODEL)
        save_json(_META, {"meta": self.meta})

    @classmethod
    def load(cls) -> "StressModel | None":
        if not _MODEL.exists():
            return None
        import joblib
        m = cls()
        m.clf = joblib.load(_MODEL)
        m.meta = (load_json(_META, {}) or {}).get("meta", m.meta)
        return m
