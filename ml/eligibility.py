"""Crop eligibility by agricultural stability zone (R4) -- a rule layer in front of scoring and learning.

Question answered: "is this crop realistic for this governorate, irrigated or rainfed?". Pure YAML + Python (no app imports) so the
the classifier and the API share one definition. Result status:
  suitable | risky | not_recommended | unknown
`risky` = allowed only as marginal in the main zone, or allowed only in the other zones the governorate overlaps.
Warning only: callers show the reason, they never forbid a crop.
"""
from __future__ import annotations

from functools import lru_cache

import yaml

from .common import DATA, crops

STATUS_AR = {"suitable": "مناسب", "risky": "ممكن بمخاطرة", "not_recommended": "غير موصى به", "unknown": "غير محدد"}
ORDER = {"suitable": 0, "unknown": 1, "risky": 1, "not_recommended": 2}
PRIOR_WEIGHT = {"suitable": 1.0, "unknown": 1.0, "risky": 0.6, "not_recommended": 0.2}


@lru_cache(maxsize=1)
def _zones() -> dict:
    return yaml.safe_load((DATA / "stability_zones.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _rules(crop_key: str) -> dict:
    f = DATA / "crop_catalog" / f"{crop_key}.yaml"
    return (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("eligibility") or {}


def zone_info(gov: str | None) -> dict | None:
    g = (_zones().get("governorates") or {}).get(gov or "")
    if not g:
        return None
    z = _zones()["zones"]
    return {"primary": g["primary"], "primary_name_ar": z[g["primary"]]["name_ar"], "others": g.get("others", [])}


def evaluate(crop_key: str, gov: str | None, irrigated: bool) -> dict:
    """Eligibility of a crop for a governorate under the given water regime."""
    zi = zone_info(gov)
    rules = _rules(crop_key)
    if zi is None or not rules:
        return {"status": "unknown", "status_ar": STATUS_AR["unknown"], "reason_ar": "لا توجد قاعدة أهلية لهذه المحافظة/المحصول",
                "zone": None, "basis": rules.get("basis")}
    rule = rules["irrigated" if irrigated else "rainfed"]
    good, marg = set(rule.get("suitable", [])), set(rule.get("marginal", []))
    regime = "مروية" if irrigated else "بعلية"
    name = crops()[crop_key].key
    def level(zone):
        return 2 if zone in good else 1 if zone in marg else 0
    lp = level(zi["primary"])
    if lp == 2:
        status, reason = "suitable", f"مناسب في {zi['primary_name_ar']} للأراضي ال{regime}"
    elif lp == 1:
        status, reason = "risky", f"هامشي في {zi['primary_name_ar']} للأراضي ال{regime}: مخاطرة أعلى وإنتاج أقل"
    elif any(level(z) >= 1 for z in zi["others"]):
        status = "risky"
        reason = f"لا يناسب غالب أراضي المحافظة ({zi['primary_name_ar']}) ال{regime}، ويصلح فقط في أجزاء منها"
    else:
        status = "not_recommended"
        reason = (f"{name} لا يُزرع بعلاً عادةً ويحتاج ريّاً" if not irrigated and not good and not marg
                  else f"غير موصى به في {zi['primary_name_ar']} للأراضي ال{regime}")
    return {"status": status, "status_ar": STATUS_AR[status], "reason_ar": reason, "zone": zi, "basis": rules.get("basis")}


def best_status(crop_key: str, gov: str | None) -> str:
    """Best status over both water regimes (irrigation is unknown when classifying a crop from satellite data)."""
    return min((evaluate(crop_key, gov, irr)["status"] for irr in (False, True)), key=lambda s: ORDER[s])


def prior_weight(crop_key: str, gov: str | None) -> float:
    return PRIOR_WEIGHT[best_status(crop_key, gov)]


def allowed_modes(crop_key: str, gov: str | None) -> list[bool]:
    """Irrigation modes worth considering for training (excludes not_recommended; unknown governorate keeps both)."""
    return [irr for irr in (False, True) if evaluate(crop_key, gov, irr)["status"] != "not_recommended"]
