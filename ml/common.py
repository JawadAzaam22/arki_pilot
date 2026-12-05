"""Shared helpers for the ML layer.

The ML package deliberately avoids importing the FastAPI/SQLAlchemy app so that every
module can be trained and tested standalone (python -m ml.pipeline). It reads the same
YAML knowledge base (data/crop_catalog, data/regions.yaml) as the app.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
EXTERNAL = DATA / "external"
ARTIFACTS = Path(os.environ["AGRIPILOT_ARTIFACTS"]) if os.getenv("AGRIPILOT_ARTIFACTS") else ROOT / "ml" / "artifacts"

PRIOR_VERSION = "unfitted"

SOIL_WATER = {
    "sand": (0.12, 0.05), "sandy_loam": (0.20, 0.09), "loam": (0.26, 0.12),
    "silt_loam": (0.30, 0.14), "clay_loam": (0.33, 0.19), "clay": (0.38, 0.24),
}
SOIL_ORDER = list(SOIL_WATER)

FIELD_CROPS = ["wheat", "barley", "maize", "cotton"]
ALL_CROPS = ["wheat", "barley", "maize", "cotton"]
GOVERNORATES = ["hasakah", "aleppo", "hama", "suwayda", "tartus"]


@dataclass
class StageDays:
    ini: int
    dev: int
    mid: int
    late: int

    @property
    def total(self) -> int:
        return self.ini + self.dev + self.mid + self.late


@dataclass
class Crop:
    """Duck-type compatible with app.services.catalog.CropSpec (so water_balance.run_balance accepts it)."""
    key: str
    kind: str
    p: float
    ky: float
    heat_c: float
    frost_c: float
    rainfed_min_mm: float
    irrigation_required: bool
    max_yield: float
    root_depth_m: SimpleNamespace
    kc: SimpleNamespace | None = None
    stage_days: StageDays | None = None
    kc_monthly: list | None = None
    stage_by_month: list | None = None
    planting_months: list = field(default_factory=list)
    sensitive_stages: list = field(default_factory=list)
    sensitive_months: list = field(default_factory=list)

    @property
    def total_days(self) -> int:
        return self.stage_days.total if self.stage_days else 365


_crops: dict[str, Crop] | None = None
_regions: dict[str, dict] | None = None


def crops() -> dict[str, Crop]:
    global _crops
    if _crops is None:
        _crops = {}
        for f in sorted((DATA / "crop_catalog").glob("*.yaml")):
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            _crops[d["key"]] = Crop(
                key=d["key"], kind=d["kind"], p=d["p"], ky=d["ky"], heat_c=d["heat_threshold_c"],
                frost_c=d["frost_threshold_c"], rainfed_min_mm=d["rainfed_min_mm"],
                irrigation_required=d.get("irrigation_required", False), max_yield=d["max_yield_t_ha"],
                root_depth_m=SimpleNamespace(**d["root_depth_m"]),
                kc=SimpleNamespace(**d["kc"]) if d.get("kc") else None,
                stage_days=StageDays(**d["stage_days"]) if d.get("stage_days") else None,
                kc_monthly=d.get("kc_monthly"), stage_by_month=d.get("stage_by_month"),
                planting_months=d.get("planting_months", []), sensitive_stages=d.get("sensitive_stages", []),
                sensitive_months=d.get("sensitive_months", []))
    return _crops


def regions() -> dict[str, dict]:
    global _regions
    if _regions is None:
        _regions = yaml.safe_load((DATA / "regions.yaml").read_text(encoding="utf-8"))["regions"]
    return _regions


def agri_day(d: dt.date) -> int:
    """Day index inside the agricultural year that starts on 1 September (0..364)."""
    start = dt.date(d.year if d.month >= 9 else d.year - 1, 9, 1)
    return (d - start).days


def agri_year(d: dt.date) -> int:
    """Agricultural year label = calendar year in which the season starts (Sep-Aug)."""
    return d.year if d.month >= 9 else d.year - 1


def save_json(path: Path, obj) -> None:
    """Atomic write: readers (other workers) see either the old or the new file, never a partial one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def dump_model(obj, path: Path) -> None:
    """Atomic joblib dump (temp file + os.replace)."""
    import joblib
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    joblib.dump(obj, tmp)
    os.replace(tmp, path)


def load_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))
