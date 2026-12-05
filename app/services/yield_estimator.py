from ml import inference

from .catalog import STAGE_AR
from .context import FarmContext, data_as_of, quality, water_state
from .explainer import explain, unavailable
from .ml_bridge import sat_tuples, weather_rows

MGMT_FACTOR = 0.65


def estimate(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك أولاً", "لا يوجد موسم نشط")
    if ctx.crop.kind != "field":
        return unavailable("تقدير إنتاجية الأشجار غير مدعوم بعد",
                           "محاصيل الأشجار تحتاج نموذجاً مختلفاً (حمل متناوب، عمر الأشجار) غير متوفر في هذه النسخة",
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
    ml = inference.predict_yield(crop_key=c.key, rows=bal["rows"], weather=weather_rows(ctx), sat=sat_tuples(ctx), cutoff=ctx.today,
                                 gov=ctx.farm.governorate, irrigated=bool(ctx.farm.is_irrigated), soil=ctx.farm.soil_texture,
                                 lat=float(ctx.farm.centroid_lat), lon=float(ctx.farm.centroid_lon))
    if ml is not None:
        return _ml_result(ctx, c, ml, est, ceiling, ratio, progress, area, q)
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


def _ml_result(ctx, c, ml, fao_est, ceiling, ratio, progress, area, q):
    y, lo, hi = round(ml["yield_t_ha"], 2), round(ml["lo"], 2), round(ml["hi"], 2)
    n_real, cov = ml["n_real"], int(ml["coverage"] * 100)
    limits = ["الإنتاج المتوقع من نموذج تعلّم آلي (انحدار معزَّز بالأشجار) لم يُدرَّب على سجلات حصاد حقلية كافية بعد؛ "
              "الرقم إرشادي حتى تتراكم سجلات حقيقية." if n_real == 0 else
              f"النموذج تعلّم من {n_real} سجل حصاد حقيقي بالإضافة إلى المعرفة المبدئية.",
              f"المدى ({lo}–{hi}) فترة تنبؤ مطابقة (Conformal) بتغطية {cov}% تتسع مبكراً في الموسم وتضيق مع تقدّمه.",
              "لا يرى الأمراض ولا التسميد ولا الإدارة؛ سجّل الإنتاج الفعلي عند الحصاد ليتعلّم النموذج من خطئه."]
    if ml["bias_n"]:
        limits.append(f"طُبّق تصحيح انحياز محلي للمحافظة من {ml['bias_n']} موسماً حقيقياً.")
    if ctx.farm.is_irrigated and not q["irrigation_logged"]:
        limits.append("لا سجل ري: افتُرض عدم الري، وهذا يقلّل التقدير في الأراضي المروية.")
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    ev = min(0.8, 0.25 + 0.3 * progress + (0.15 if n_real >= 20 else 0.0))
    if n_real == 0:
        ev = min(ev, 0.35)
    prior_only = "تقدير مبدئي (لم يُعايَر بحصاد حقيقي بعد): " if n_real == 0 else "تقدير الإنتاج المتوقع: "
    return explain(
        action=f"{prior_only}{y:.1f} ({lo:.1f}–{hi:.1f}) طن/هكتار بنسبة ثقة {cov}% ≈ {y*area:.0f} طن للأرض كلها",
        reason=(f"دمج مؤشرات الخضرة (NDVI) والطقس والتربة والميزان المائي (ETa/ETc = {ratio:.2f}) في نموذج وطني واحد. "
                f"تقدّم الموسم {progress*100:.0f}%. مرجع FAO-33 الأبسط يعطي {fao_est:.1f} طن/هكتار للمقارنة."),
        sources=["Sentinel-2 (NDVI)", "طقس Open-Meteo (هوية النموذج غير محفوظة في الأرشيف القديم)", "ميزان مائي FAO-56", "نموذج وطني + معايرة محلية"], evidence=ev,
        limitations=limits, data_as_of=data_as_of(q), model_version=f"yield-gbm-{ml['model_version']}",
        details={"progress": round(progress, 2), "raw_model_t_ha": round(ml["raw_t_ha"], 2), "bias_log": round(ml["bias_log"], 3),
                 "fao33_t_ha": round(fao_est, 2), "ceiling_t_ha": round(ceiling, 2), "ml_features": ml["features"]},
        yield_t_ha=y, yield_lo=lo, yield_hi=hi, area_ha=area, ml=True)
