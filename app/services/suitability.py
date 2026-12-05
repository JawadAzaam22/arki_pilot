from __future__ import annotations

from ml import eligibility, fuzzy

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
        f = fuzzy.evaluate(k, ctx.farm.governorate, ctx.farm.is_irrigated, ctx.farm.soil_texture)
        lim = fuzzy.FACTOR_AR[f["limiting_factor"]]
        why = [f"العامل المحدِّد (قانون ليبيغ): {lim} — درجة {f['score']:.2f}"] + [f["notes"][x] for x in ("water", "cold", "heat", "soil")]
        el = eligibility.evaluate(k, ctx.farm.governorate, bool(ctx.farm.is_irrigated))
        if el["status"] in ("risky", "not_recommended"):
            why.insert(0, f"⚠️ {el['status_ar']}: {el['reason_ar']}")
        ranked.append({"crop": k, "name_ar": c.name_ar, "score": f["score"], "reasons": why, "limiting_factor": f["limiting_factor"],
                       "memberships": f["memberships"], "label": f["label"], "eligibility": el["status"],
                       "eligibility_ar": el["status_ar"], "eligibility_reason": el["reason_ar"]})
    ranked.sort(key=lambda x: (eligibility.ORDER[x["eligibility"]], -x["score"]))
    top = ranked[0]
    flagged = [x["name_ar"] for x in ranked if x["eligibility"] in ("risky", "not_recommended")]
    return explain(
        action=f"الأنسب وفق المنطق الضبابي: {top['name_ar']} (يتبعه {ranked[1]['name_ar']}) — العامل المحدِّد: {fuzzy.FACTOR_AR[top['limiting_factor']]}"
               + (f" | تحذير أهلية: {'، '.join(flagged)}" if flagged else ""),
        reason="لكل عامل (ماء، صقيع، حرارة، تربة) درجة انتماء ضبابية بين 0 و1 على مدى موسم المحصول نفسه؛ والملاءمة = أصغر درجة "
               "(قانون ليبيغ للحد الأدنى) فيظهر العامل الأكثر تقييداً بدل أن يخفيه المتوسط.",
        sources=["قاعدة معرفة المحاصيل (FAO-56)", "مناخ المحافظة (أرشيف Open-Meteo إن نُزِّل، وإلا تقدير تقريبي)"], evidence=0.4,
        limitations=["قيم المناخ تقريبية للمحافظة كلها وليست لحقلك بالذات.",
                     "تُراعى التربة بقوامها فقط (لا ملوحة ولا عمق)، ولا الأسعار ولا الدورة الزراعية.",
                     "الأهلية من جدول يربط المحافظة بمناطق الاستقرار الزراعي؛ المحافظة تمتد على عدة مناطق فالحكم تقريبي، ويظهر كتحذير فقط.",
                     "الكتالوج مسودة تحتاج مراجعة مهندس زراعي.", "القرار النهائي للمزارع أو المختص."],
        model_version="fuzzy-liebig-v1+eligibility-v1", details={"ranking": ranked}, ranking=ranked)
