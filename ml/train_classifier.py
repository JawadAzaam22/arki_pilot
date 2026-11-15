"""تدريب مصنّف المحاصيل من سلاسل NDVI + تسميات حقيقية (crop_seasons).
⚠️ لا تُشغّله على البيانات التجريبية لتقييم الدقة — نتائجها بلا معنى (انظر docs/DATA_PLAN.md).

التقييم الصحيح: leave-one-governorate-out (نترك محافظة كاملة خارج التدريب) لقياس التعميم الجغرافي.
التشغيل:  python -m ml.train_classifier --min-per-class 30 --out ml/crop_clf.joblib"""
from __future__ import annotations

import argparse
from collections import defaultdict

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import SessionLocal
from app.models import CropSeason, Farm, SatObservation


def month_features(obs: list[tuple]) -> dict:
    """obs: [(date, ndvi)] → متوسط NDVI لكل شهر (12) مع استيفاء الأشهر الناقصة + إحصاءات الذروة."""
    by_m = defaultdict(list)
    for d, v in obs:
        by_m[d.month].append(v)
    s = pd.Series({m: np.mean(v) for m, v in by_m.items()}).reindex(range(1, 13))
    s = s.interpolate(limit_direction="both", limit=3)
    feats = {f"ndvi_m{m}": s.get(m, np.nan) for m in range(1, 13)}
    valid = s.dropna()
    feats["ndvi_max"] = valid.max() if len(valid) else np.nan
    feats["ndvi_argmax_m"] = float(valid.idxmax()) if len(valid) else np.nan
    feats["ndvi_amp"] = (valid.max() - valid.min()) if len(valid) else np.nan
    return feats


def build_dataset() -> pd.DataFrame:
    rows = []
    with SessionLocal() as db:
        for s in db.scalars(select(CropSeason).where(CropSeason.declared_by.in_(["farmer", "verified"]))):
            farm = db.get(Farm, s.farm_id)
            if farm is None:
                continue
            observation_query = select(SatObservation).where(
                SatObservation.farm_id == s.farm_id,
                SatObservation.source == "sentinel-2-pc",
            )
            if s.planting_date is not None:
                observation_query = observation_query.where(
                    SatObservation.obs_date >= s.planting_date
                )
            if s.harvest_date is not None:
                observation_query = observation_query.where(
                    SatObservation.obs_date <= s.harvest_date
                )
            obs = [
                (o.obs_date, o.ndvi)
                for o in db.scalars(observation_query)
                if o.ndvi is not None
            ]
            if len(obs) < 6:
                continue
            rows.append({"farm_id": s.farm_id, "group": farm.governorate or "unknown", "label": s.crop, **month_features(obs)})
    return pd.DataFrame(rows)


def make_model():
    try:
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.1, eval_metric="mlogloss"), True
    except ImportError:
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(max_depth=4), False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-per-class", type=int, default=30)
    ap.add_argument("--out", default="ml/crop_clf.joblib")
    a = ap.parse_args()
    from sklearn.metrics import accuracy_score
    from sklearn.model_selection import LeaveOneGroupOut
    from sklearn.preprocessing import LabelEncoder
    import joblib

    df = build_dataset()
    if df.empty:
        raise SystemExit("لا توجد بيانات معلَّمة كافية.")
    counts = df["label"].value_counts()
    keep = counts[counts >= a.min_per_class].index
    print("عدد الحقول لكل محصول:\n", counts.to_string())
    if len(keep) < 2:
        raise SystemExit(f"نحتاج ≥{a.min_per_class} حقلاً لمحصولين على الأقل. جمع التسميات هو الاختناق (docs/DATA_PLAN.md).")
    df = df[df["label"].isin(keep)].reset_index(drop=True)
    X, groups = df.filter(regex="^ndvi_"), df["group"]
    le = LabelEncoder()
    y = le.fit_transform(df["label"])
    if groups.nunique() < 2:
        raise SystemExit("نحتاج حقولاً من محافظتين على الأقل لتقييم التعميم الجغرافي.")
    for tr, te in LeaveOneGroupOut().split(X, y, groups):
        model, is_xgb = make_model()
        Xtr, Xte = (X.iloc[tr], X.iloc[te]) if is_xgb else (X.iloc[tr].fillna(-1), X.iloc[te].fillna(-1))
        model.fit(Xtr, y[tr])
        pred = model.predict(Xte)
        print(f"\nمحافظة خارج التدريب: {groups.iloc[te[0]]}  (n={len(te)})  accuracy={accuracy_score(y[te], pred):.2f}")
    model, is_xgb = make_model()
    model.fit(X if is_xgb else X.fillna(-1), y)
    joblib.dump({"model": model, "classes": list(le.classes_), "features": list(X.columns)}, a.out)
    print(f"\nحُفظ النموذج النهائي في {a.out} — لا تنشره قبل معايرة الاحتمالات (CalibratedClassifierCV) ومراجعة النتائج.")


if __name__ == "__main__":
    main()
