"""Crop suitability by fuzzy logic + Liebig's Law of the Minimum (symbolic AI / expert system).

Each environmental factor is mapped to a membership degree in [0, 1] (trapezoidal fuzzy sets);
the overall suitability is the MINIMUM membership (Liebig): growth is capped by the most limiting
factor instead of being hidden by an arithmetic average. The result also names that factor.

Everything is evaluated over the crop's OWN growing season (monthly climate normals), not the whole year.
All set boundaries below are agronomic rules of thumb -- review with an agronomist.
"""
from __future__ import annotations

from .common import crops
from .priors import SOIL_PREF, monthly_normals

FACTOR_AR = {"water": "الماء", "cold": "الصقيع", "heat": "الحرارة", "soil": "التربة"}


def trap(x: float, a: float, b: float, c: float, d: float) -> float:
    """Trapezoid membership: 0 below a, ramps to 1 at b, stays 1 until c, ramps to 0 at d."""
    if x <= a or x >= d:
        return 0.0 if (x <= a and a < b) or (x >= d and c < d) else 1.0
    if x < b:
        return (x - a) / (b - a)
    if x <= c:
        return 1.0
    return (d - x) / (d - c)


def linguistic(mu: float) -> str:
    """Defuzzify a membership degree to a verbal level using three triangular output sets."""
    sets = {"low": max(0.0, 1 - mu / 0.5), "medium": max(0.0, 1 - abs(mu - 0.5) / 0.4), "high": max(0.0, (mu - 0.5) / 0.4)}
    return max(sets, key=sets.get)


def season_months(crop) -> list[int]:
    if crop.kind == "tree":
        return list(range(1, 13))
    start = crop.planting_months[0] if crop.planting_months else 11
    n = max(1, round(crop.total_days / 30.4))
    return [((start - 1 + i) % 12) + 1 for i in range(n + 1)]


def mid_months(crop) -> list[int]:
    if crop.kind == "tree":
        return list(crop.sensitive_months) or [4, 5, 9, 10]
    ms = season_months(crop)
    sd = crop.stage_days
    a = (sd.ini + sd.dev) / 30.4
    b = (sd.ini + sd.dev + sd.mid) / 30.4
    return [ms[min(len(ms) - 1, i)] for i in range(int(a), int(b) + 1)]


def evaluate(crop_key: str, gov: str, irrigated: bool, soil: str) -> dict:
    crop = crops()[crop_key]
    n = monthly_normals(gov)
    months = season_months(crop)
    rain = sum(n["rain"][m - 1] for m in months) if crop.kind == "field" else n["annual_rain"]
    tmin_cold = min(n["tmin"][m - 1] for m in months)
    mm = mid_months(crop)
    tmax_mid = sum(n["tmax"][m - 1] for m in mm) / len(mm)
    notes: dict[str, str] = {}
    if irrigated:
        mu_w = 0.85
        notes["water"] = "أرض مروية: يُفترض توفر مصدر ري موثوق (لم يُتحقق منه)"
    elif crop.irrigation_required:
        mu_w = 0.1
        notes["water"] = f"{crop_key} يحتاج ريّاً والأرض بعلية"
    else:
        ratio = rain / crop.rainfed_min_mm
        mu_w = trap(ratio, 0.3, 0.9, 99, 100)
        notes["water"] = f"مطر موسم النمو ≈{rain:.0f} مم مقابل حد بعلي ≈{crop.rainfed_min_mm:.0f} مم"
    mu_c = trap(tmin_cold - crop.frost_c, -1.0, 3.0, 99, 100)
    notes["cold"] = f"أبرد شهر في الموسم: دنيا ≈{tmin_cold:.1f}°C مقابل حد تحمّل {crop.frost_c:.0f}°C"
    mu_h = 1 - trap(tmax_mid - crop.heat_c, 0.0, 8.0, 99, 100) if tmax_mid > crop.heat_c else 1.0
    notes["heat"] = f"حرارة الأشهر الحساسة ≈{tmax_mid:.1f}°C مقابل عتبة {crop.heat_c:.0f}°C"
    mu_s = SOIL_PREF.get(crop_key, {}).get(soil, 0.7)
    notes["soil"] = f"قوام التربة ({soil}) ملاءمته للمحصول {mu_s:.2f}"
    mu = {"water": float(mu_w), "cold": float(mu_c), "heat": float(mu_h), "soil": float(mu_s)}
    limiting = min(mu, key=mu.get)
    order = sorted(mu, key=mu.get)
    return {"crop": crop_key, "score": round(mu[limiting], 2), "label": linguistic(mu[limiting]), "limiting_factor": limiting,
            "second_limiting": order[1], "memberships": {k: round(v, 2) for k, v in mu.items()}, "notes": notes,
            "climate_source": n["source"]}


def rank(gov: str, irrigated: bool, soil: str) -> list[dict]:
    out = [evaluate(k, gov, irrigated, soil) for k in crops()]
    return sorted(out, key=lambda r: -r["score"])
