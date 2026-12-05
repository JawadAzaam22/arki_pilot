from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .catalog import CropSpec


SOIL_WATER = {
    "sand": (0.12, 0.05),
    "sandy_loam": (0.20, 0.09),
    "loam": (0.26, 0.12),
    "silt_loam": (0.30, 0.14),
    "clay_loam": (0.33, 0.19),
    "clay": (0.38, 0.24),
}
DEFAULT_SOIL = "loam"


@dataclass
class Day:
    day: dt.date
    et0: float
    rain: float
    is_forecast: bool = False


def effective_rain(p: float) -> float:
    return 0.8 * p if p >= 3 else 0.0


def kc_on(crop: CropSpec, planting: Optional[dt.date], d: dt.date) -> tuple[float, str]:
    if crop.kind == "tree":
        return crop.kc_monthly[d.month - 1], crop.stage_by_month[d.month - 1]
    t = (d - planting).days
    s, kc = crop.stage_days, crop.kc
    if t < s.ini:
        return kc.ini, "ini"
    if t < s.ini + s.dev:
        return kc.ini + (kc.mid - kc.ini) * (t - s.ini) / s.dev, "dev"
    if t < s.ini + s.dev + s.mid:
        return kc.mid, "mid"
    if t < s.total:
        return kc.mid + (kc.end - kc.mid) * (t - s.ini - s.dev - s.mid) / s.late, "late"
    return kc.end, "finished"


def root_depth(crop: CropSpec, planting: Optional[dt.date], d: dt.date) -> float:
    r = crop.root_depth_m
    if crop.kind == "tree":
        return r.max
    ramp = crop.stage_days.ini + crop.stage_days.dev
    frac = min(1.0, max(0.0, (d - planting).days) / ramp)
    return r.min + (r.max - r.min) * frac


def theta_from_dr(dr: float, zr: float, fc: float) -> float:
    return fc - dr / (1000 * zr)


def run_balance(crop: CropSpec, soil: str, planting: Optional[dt.date], days: list[Day],
                irrigation: Optional[dict[dt.date, float]] = None,
                anchors: Optional[dict[dt.date, float]] = None,
                dr0_frac: float = 0.3) -> list[dict]:
    fc, wp = SOIL_WATER.get(soil, SOIL_WATER[DEFAULT_SOIL])
    irrigation, anchors = irrigation or {}, anchors or {}
    rows, dr_prev = [], None
    for dd in days:
        kc, stage = kc_on(crop, planting, dd.day)
        zr = root_depth(crop, planting, dd.day)
        taw = 1000 * (fc - wp) * zr
        raw = crop.p * taw
        if dr_prev is None:
            dr_prev = dr0_frac * taw
        dr_start = min(dr_prev, taw)
        ks = 1.0 if dr_start <= raw else max(0.0, (taw - dr_start) / (taw - raw))
        etc = kc * dd.et0
        eta = ks * etc
        pe = effective_rain(dd.rain)
        irr = irrigation.get(dd.day, 0.0)
        dr = max(0.0, min(taw, dr_start - pe - irr + eta))
        anchored = False
        if dd.day in anchors:
            dr = max(0.0, min(taw, (fc - anchors[dd.day]) * 1000 * zr))
            anchored = True
        rows.append({
            "day": dd.day, "stage": stage, "kc": kc, "zr": zr, "et0": dd.et0, "etc": etc, "eta": eta,
            "ks": ks, "rain": dd.rain, "rain_eff": pe, "irrigation": irr, "dr": dr, "taw": taw, "raw": raw,
            "theta": theta_from_dr(dr, zr, fc), "anchored": anchored, "is_forecast": dd.is_forecast,
        })
        dr_prev = dr
    return rows
