"""Loading and validation of training tables. Enforces the label-type policy: synthetic data never reaches training."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .common import DATA, GOVERNORATES

TRAINING = DATA / "training"
ALLOWED_LABEL_TYPES = {"observed_verified", "official_aggregate", "remote_sensing_product", "weak_label", "user_reported"}
TRAINABLE_BY_DEFAULT = {"observed_verified"}
MIN_PER_CLASS = 15
MIN_GOVERNORATES = 3
MIN_YEARS = 2


class TableError(ValueError):
    pass


def check_labels(df: pd.DataFrame, name: str) -> pd.DataFrame:
    for c in ("label_type", "label_source"):
        if c not in df:
            raise TableError(f"{name}: column '{c}' is required")
    bad = set(df["label_type"].dropna()) - ALLOWED_LABEL_TYPES
    if bad:
        raise TableError(f"{name}: label types not allowed in training: {sorted(bad)} (synthetic data is rejected)")
    if df["label_source"].isna().any():
        raise TableError(f"{name}: every row needs a label_source")
    df = df[df["label_type"].isin(TRAINABLE_BY_DEFAULT)].copy()
    if "sample_weight" not in df:
        df["sample_weight"] = 1.0
    return df


def load_crop_series(path: Path | None = None) -> list[dict]:
    p = path or TRAINING / "crop_series.jsonl"
    if not p.exists():
        return []
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    df = check_labels(pd.DataFrame(rows), "crop_series")
    df = df[df["gov"].isin(GOVERNORATES) & df["label_type"].eq("observed_verified")].copy()
    if "verification_status" not in df:
        return []
    df = df[df["verification_status"].astype(str).str.casefold().eq("verified")].copy()
    return [normalise_obs(r) for r in df.to_dict("records")]


def normalise_obs(r: dict) -> dict:
    import datetime as dt
    obs = [(dt.date.fromisoformat(o[0]) if isinstance(o[0], str) else o[0], *o[1:]) for o in r.get("obs", [])]
    return {**r, "obs": obs}


def load_stress(path: Path | None = None) -> pd.DataFrame | None:
    p = path or TRAINING / "stress_samples.csv"
    if not p.exists():
        return None
    df = check_labels(pd.read_csv(p), "stress_samples")
    if "gov" in df.columns:
        df = df[df["gov"].isin(GOVERNORATES)].copy()
    if "verification_status" not in df:
        return df.iloc[0:0].copy()
    return df[df["label_type"].eq("observed_verified") &
              df["verification_status"].astype(str).str.casefold().eq("verified")].copy()


def coverage(df_or_rows, label_col: str) -> dict:
    df = pd.DataFrame(df_or_rows) if not isinstance(df_or_rows, pd.DataFrame) else df_or_rows
    year_col = "agri_year" if "agri_year" in df else "year"
    return {"n": int(len(df)), "classes": {k: int(v) for k, v in df[label_col].value_counts().items()},
            "governorates": int(df["gov"].nunique()) if "gov" in df else 0, "years": int(df[year_col].nunique()) if year_col in df else 0}


def eligible(cov: dict) -> tuple[bool, str]:
    if cov["n"] == 0:
        return False, "no_data"
    if len(cov["classes"]) < 2 or min(cov["classes"].values()) < MIN_PER_CLASS:
        return False, f"need >= {MIN_PER_CLASS} samples in each class"
    if cov["governorates"] < MIN_GOVERNORATES or cov["years"] < MIN_YEARS:
        return False, f"need >= {MIN_GOVERNORATES} governorates and >= {MIN_YEARS} seasons"
    return True, "ok"
