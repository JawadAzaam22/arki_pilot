from __future__ import annotations

from .catalog import all_crops, get_region
from .context import FarmContext
from .explainer import explain, unavailable


def score_crop(crop, region: dict, irrigated: bool) -> tuple[float, list[str]]:
    reasons, score = [], 1.0
    rain = region["annual_rain_mm"]
    if irrigated:
        reasons.append("أرض مروية: الماء غير محدِّد افتراضياً (تحقق من توفر مصدر الري)")
    elif crop.irrigation_required:
        score = 0.1
        reasons.append(f"{crop.name_ar} يحتاج ريّاً، والأرض بعلية")
    else:
        ratio = rain / crop.rainfed_min_mm
        score *= max(0.1, min(1.0, ratio))
        reasons.append(f"مطر المنطقة ≈{rain} مم مقابل حد أدنى بعلي ≈{crop.rainfed_min_mm:.0f} مم"
                       + (" (كافٍ)" if ratio >= 1 else " (أقل من الحد — مخاطرة)"))
    tmin = region["winter_tmin_c"]
    if tmin <= crop.frost_threshold_c + 2:
        score *= 0.6
        reasons.append(f"خطر صقيع: دنيا الشتاء ≈{tmin}°C قريبة من حد تحمّل {crop.name_ar} ({crop.frost_threshold_c:.0f}°C)")
    if region["summer_tmax_c"] >= crop.heat_threshold_c + 4 and crop.kind == "field":
        score *= 0.85
        reasons.append("حرارة الصيف قد تتجاوز عتبة تحمّل المحصول في مرحلته الحساسة")
    return round(score, 2), reasons


def rank(ctx: FarmContext) -> dict:
    region = get_region(ctx.farm.governorate)
    if not region:
        return unavailable("اختر المحافظة", "المحافظة غير محددة أو غير مدعومة في قاعدة المناخ")
    ranked = []
    for k, c in all_crops().items():
        s, why = score_crop(c, region, ctx.farm.is_irrigated)
        ranked.append({"crop": k, "name_ar": c.name_ar, "score": s, "reasons": why})
    ranked.sort(key=lambda x: -x["score"])
    top = ranked[0]
    return explain(
        action=f"الأنسب وفق القواعد الحالية: {top['name_ar']} (يتبعه {ranked[1]['name_ar']})",
        reason="ترتيب بحسب كفاية المطر للبعل، ومتطلب الري، وخطر الصقيع والحرارة مقارنة بمناخ المحافظة.",
        sources=["قاعدة معرفة المحاصيل (FAO-56)", "مناخ المحافظة التقريبي (مسودة)"], evidence=0.35,
        limitations=["قيم المناخ تقريبية للمحافظة كلها وليست لحقلك بالذات.",
                     "لا تُراعى التربة (ملوحة/قوام) ولا الأسعار ولا الدورة الزراعية.",
                     "الكتالوج مسودة تحتاج مراجعة مهندس زراعي.", "القرار النهائي للمزارع أو المختص."],
        model_version="suitability-rules-v0", details={"ranking": ranked}, ranking=ranked)
