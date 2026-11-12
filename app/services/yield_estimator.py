from .catalog import STAGE_AR
from .context import FarmContext, data_as_of, quality, water_state
from .explainer import explain, unavailable

MGMT_FACTOR = 0.65


def estimate(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك أولاً", "لا يوجد موسم نشط")
    if ctx.crop.kind != "field":
        return unavailable("تقدير إنتاجية الأشجار غير مدعوم بعد",
                           "الزيتون يحتاج نموذجاً مختلفاً (حمل متناوب، عمر الأشجار) غير متوفر في هذه النسخة",
                           ["تصريح المزارع"])
    bal = water_state(ctx)
    if bal is None:
        return unavailable("حدّث بيانات الطقس", "لا بيانات كافية", ["Open-Meteo"])
    rows = [r for r in bal["rows"] if not r["is_forecast"] and r["day"] <= ctx.today]
    if len(rows) < 10:
        return unavailable("مبكر جداً للتقدير", "أقل من 10 أيام من بيانات الموسم", ["ميزان مائي FAO-56"])
    etc, eta = sum(r["etc"] for r in rows), sum(r["eta"] for r in rows)
    ratio = eta / etc if etc > 0 else 1.0
    c = ctx.crop
    rel = max(0.1, min(1.0, 1 - c.ky * (1 - ratio)))
    ceiling = c.max_yield_t_ha * MGMT_FACTOR
    est = ceiling * rel
    progress = min(1.0, len(rows) / c.stage_days.total)
    u = 0.40 - 0.20 * progress
    lo, hi = max(0.0, est * (1 - u)), min(ceiling, est * (1 + u))
    area = float(ctx.farm.area_ha)
    q = quality(ctx, bal)
    limits = ["تقدير إرشادي لأثر الماء فقط؛ يتجاهل الأمراض والتسميد والصقيع والحرارة وإدارة المزارع.",
              f"السقف المستخدم ({ceiling:.1f} طن/هكتار) = {int(MGMT_FACTOR*100)}% من الإنتاج الأقصى المرجعي ({c.max_yield_t_ha}) — افتراض من الكتالوج وليس من سجلات محلية.",
              "لا يمكن التحقق منه قبل الحصاد؛ سجّل الإنتاج الفعلي لتحسين التقدير."]
    if ctx.farm.is_irrigated and not q["irrigation_logged"]:
        limits.append("لا سجل ري: افتُرض عدم الري، وهذا يقلّل التقدير في الأراضي المروية.")
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    return explain(
        action=f"تقدير إرشادي: {est:.1f} طن/هكتار (نطاق {lo:.1f}–{hi:.1f}) ≈ {est*area:.0f} طن للأرض كلها",
        reason=(f"من بداية الموسم: ETa/ETc = {ratio:.2f} (استهلاك فعلي {eta:.0f} من {etc:.0f} مم ممكنة). "
                f"Ky={c.ky}. تقدّم الموسم {progress*100:.0f}% ({STAGE_AR.get(rows[-1]['stage'])})."),
        sources=["ميزان مائي FAO-56", "FAO Irrigation & Drainage Paper 33 (Ky)"],
        evidence=min(0.4, 0.15 + 0.25 * progress), limitations=limits, data_as_of=data_as_of(q),
        model_version="fao33-v0",
        details={"eta_over_etc": round(ratio, 3), "rel_yield": round(rel, 3), "progress": round(progress, 2), "ceiling_t_ha": round(ceiling, 2)},
        yield_t_ha=round(est, 2), yield_lo=round(lo, 2), yield_hi=round(hi, 2), area_ha=area)
