from __future__ import annotations

from functools import lru_cache
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, model_validator

from ..config import settings

STAGE_AR = {
    "ini": "البداية", "dev": "النمو الخضري", "mid": "الإزهار/الامتلاء", "late": "النضج", "finished": "انتهى الموسم",
    "dormancy": "سكون", "budbreak": "تفتّح البراعم", "flowering": "إزهار", "fruit_set": "عقد الثمار",
    "pit_hardening": "تصلّب النواة", "fruit_growth": "نمو الثمار", "oil_accumulation": "تراكم الزيت", "harvest": "قطاف",
}


class RootDepth(BaseModel):
    min: float
    max: float


class StageDays(BaseModel):
    ini: int
    dev: int
    mid: int
    late: int

    @property
    def total(self) -> int:
        return self.ini + self.dev + self.mid + self.late


class Kc(BaseModel):
    ini: float
    mid: float
    end: float


class CropSpec(BaseModel):
    key: str
    name_ar: str
    kind: Literal["field", "tree"]
    status: str = "draft"
    kc: Optional[Kc] = None
    kc_monthly: Optional[list[float]] = None
    stage_days: Optional[StageDays] = None
    stage_by_month: Optional[list[str]] = None
    root_depth_m: RootDepth
    p: float
    ky: float
    sensitive_stages: list[str] = []
    sensitive_months: list[int] = []
    heat_threshold_c: float
    frost_threshold_c: float
    rainfed_min_mm: float
    irrigation_required: bool = False
    max_yield_t_ha: float
    planting_months: list[int] = []
    notes: str = ""
    eligibility: Optional[dict] = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "field" and not (self.kc and self.stage_days):
            raise ValueError(f"{self.key}: المحصول الحقلي يحتاج kc و stage_days")
        if self.kind == "tree" and not (self.kc_monthly and len(self.kc_monthly) == 12):
            raise ValueError(f"{self.key}: الشجرة تحتاج kc_monthly من 12 قيمة")
        if self.kind == "tree" and not (self.stage_by_month and len(self.stage_by_month) == 12):
            raise ValueError(f"{self.key}: الشجرة تحتاج stage_by_month من 12 قيمة")
        if not 0.2 <= self.p <= 0.8:
            raise ValueError(f"{self.key}: قيمة p غير منطقية")
        return self


@lru_cache(maxsize=1)
def all_crops() -> dict[str, CropSpec]:
    out = {}
    for f in sorted((settings.data_dir / "crop_catalog").glob("*.yaml")):
        spec = CropSpec(**yaml.safe_load(f.read_text(encoding="utf-8")))
        out[spec.key] = spec
    return out


def get_crop(key: str) -> Optional[CropSpec]:
    return all_crops().get(key)


@lru_cache(maxsize=1)
def all_regions() -> dict[str, dict]:
    data = yaml.safe_load((settings.data_dir / "regions.yaml").read_text(encoding="utf-8"))
    return data["regions"]


def get_region(key: Optional[str]) -> Optional[dict]:
    return all_regions().get(key) if key else None
