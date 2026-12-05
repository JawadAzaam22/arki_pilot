"""Season-ahead planning (Phase 1): wraps ml.planner and attaches reason / sources / limitations to every output."""
from __future__ import annotations

import datetime as dt
from functools import lru_cache

from ml import eligibility, management, planner

from . import soils
from .catalog import get_crop
from .explainer import explain

SRC_AR = {"open-meteo-archive": "أرشيف Open-Meteo الشبكي (هوية النموذج غير مسجلة في الملفات القديمة)",
          "regions.yaml-parametric": "معدلات مناخية تقديرية للمحافظة (لم يُنزَّل الأرشيف الفعلي بعد)"}
LEVEL_AR = {"low": "منخفض", "medium": "متوسط", "high": "مرتفع"}


def _stamp() -> float:
    return 0.0


@lru_cache(maxsize=128)
def _cached(gov: str, crop: str, soil: str, irrigated: bool, planting: str, seed_rate: float | None, stamp: float) -> dict:
    del stamp
    return planner.plan_season(gov=gov, crop_key=crop, soil=soil, irrigated=irrigated, planting=dt.date.fromisoformat(planting),
                               seed_rate_kg_ha=seed_rate)


def build(*, gov: str, crop: str, soil: str, irrigated: bool, planting: dt.date, seed_rate_kg_ha: float | None = None) -> dict:
    if seed_rate_kg_ha is not None and not management.seed_rate_valid(crop, irrigated, seed_rate_kg_ha, gov):
        opt = management.seed_optimum(crop, irrigated, gov)
        lo, hi = management.SEED_RATE_BOUNDS
        raise ValueError(f"معدل البذار خارج المجال المقبول لهذا المحصول ({lo * opt:.0f}–{hi * opt:.0f} كغ/هكتار)")
    plan = _cached(gov, crop, soil, irrigated, planting.isoformat(), None if seed_rate_kg_ha is None else round(seed_rate_kg_ha, 1), _stamp())
    spec = get_crop(crop)
    soil_ar = {s["key"]: s["name_ar"] for s in soils.soil_options()}.get(soil, soil)
    basis, y, irr = plan["basis"], plan["yield"], plan["irrigation"]
    archive = basis["weather_source"] == "open-meteo-archive"
    elig = eligibility.evaluate(crop, gov, irrigated)
    warnings = []
    if not plan["season"]["planting_window_ok"]:
        warnings.append(f"تاريخ الزراعة خارج النافذة المعتادة لـ{spec.name_ar} (أشهر الزراعة المعتادة: {plan['season']['usual_planting_months']}).")
    if elig["status"] in ("risky", "not_recommended"):
        warnings.append(f"أهلية {spec.name_ar} في هذه المحافظة ({'مروية' if irrigated else 'بعلية'}): {elig['status_ar']} — {elig['reason_ar']}")
    mg = plan["management"]
    if mg["sowing_delay"]["days_after_window"] > 0:
        warnings.append(f"الزراعة متأخرة نحو {mg['sowing_delay']['days_after_window']} يوماً عن النافذة المعتادة: خُفِّض التقدير بمعامل {mg['sowing_delay']['factor']} (افتراض أولي).")
    if mg["seed"]["status"] in ("below_optimum", "above_optimum"):
        warnings.append(f"معدل البذار {mg['seed']['rate_kg_ha']} كغ/هكتار {'أقل' if mg['seed']['status'] == 'below_optimum' else 'أعلى'} من المعدل المرجعي "
                        f"({mg['seed']['optimum_kg_ha']:.0f}): عُدِّل التقدير بمعامل {mg['seed']['factor']} (افتراض أولي).")
    evidence = (0.5 if archive else 0.3) - (0.1 if warnings else 0.0)
    common_limits = [
        "تخطيط استرشادي: يعيد تشغيل الموسم على سنوات مناخية مماثلة وليس توقعاً للطقس الفعلي لهذا الموسم.",
        "معاملات المحصول (Kc, Ky, العتبات) مسودة أولية بانتظار مراجعة مهندس زراعي.",
        "لا توجد قياسات حقلية: مستوى الغلة مُثبَّت على إحصاءات وزارة الزراعة للمحافظة (متوسطات محافظة لا حقولاً)، والمجال من تقييم إحصاءات المحافظة وليس مدى تحقق حقلي.",
        "أثر معدل البذار وموعد الزراعة افتراض أولي بانتظار قيم من تجارب منشورة.",
        "افتراض مبدئي: طبقات التربة العميقة جافة غالباً عند الزراعة البعلية ومرطّبة جزئياً في المروية.",
    ]
    sources = [SRC_AR[basis["weather_source"]], f"تربة {soil_ar}", "ميزان الماء FAO-56", "استجابة الإنتاج للماء FAO-33 (Ky)",
               "إحصاءات وزارة الزراعة للغلة حسب المحافظة 2011–2023"]
    s = plan["scenarios"]
    yb = explain(
        action=f"الإنتاجية المتوقعة لمحصول {spec.name_ar}: نحو {y['expected_t_ha']} طن/هكتار (بين {y['p10']} و{y['p90']} حسب المواسم)",
        reason=(f"أعدنا تشغيل الموسم (زراعة {plan['season']['planting']}، حصاد ≈ {plan['season']['harvest']}) على {basis['n_analog_years']} موسماً مناخياً مماثلاً. "
                f"في الموسم الجاف ≈ {s['dry']['yield_t_ha']} وفي المتوسط ≈ {s['average']['yield_t_ha']} وفي الرطب ≈ {s['wet']['yield_t_ha']} طن/هكتار."),
        sources=sources, evidence=evidence, limitations=common_limits + ([] if archive else ["أرشيف الطقس الفعلي غير مُنزَّل؛ شغّل python -m ml.pipeline weather."]),
        model_version=basis.get("model_version") or "fao33-physics", details={"yield": y, "scenarios": {k: {kk: vv for kk, vv in v.items() if kk != "calendar"} for k, v in s.items()}},
    )
    if irrigated:
        action = (f"الري المقدَّر: نحو {irr['mean_mm']:.0f} مم صافية في الموسم (بين {irr['p10_mm']:.0f} و{irr['p90_mm']:.0f} حسب المواسم)")
        reason = "عند وصول نقص الماء في منطقة الجذور إلى حد الإجهاد (RAW) يُقترح ري يعيد التربة إلى السعة الحقلية. الجدول التفصيلي لكل سيناريو."
    else:
        action = "زراعة بعلية: لا يوجد ري مخطط. المطر هو المصدر الوحيد للماء"
        reason = f"عجز الماء المتوقع في مرحلة الإزهار والامتلاء يختلف بحسب الموسم: انظر خطر الإجهاد. الري التكميلي المقدَّر لو توفر ≈ {irr['mean_mm']:.0f} مم."
    ib = explain(action=action, reason=reason, sources=sources[:3], evidence=evidence, limitations=common_limits + ["الكميات صافية ولا تشمل كفاءة منظومة الري."],
                 model_version="fao56-rule-v1", details={"scenarios": {k: {"total_mm": v["irrigation_total_mm"], "events": v["irrigation_events"]} for k, v in s.items()}})
    worst = max(plan["stage_risk"].items(), key=lambda kv: (["low", "medium", "high"].index(kv[1]["level"]), kv[1]["sensitive"]))
    st, sr = worst
    parts = [f"مائي {sr['p_water']:.0%}", f"حراري {sr['p_heat']:.0%}", f"صقيع {sr['p_frost']:.0%}"]
    rb = explain(
        action=f"أعلى خطر إجهاد في مرحلة «{sr['stage_ar']}»: {LEVEL_AR[sr['level']]}",
        reason="نسبة المواسم المناخية المماثلة التي حدث فيها الإجهاد في تلك المرحلة: " + "، ".join(parts) + ". المراحل الحساسة تؤثر أكثر على الإنتاج.",
        sources=[SRC_AR[basis["weather_source"]], "ميزان الماء FAO-56", f"عتبات {spec.name_ar} (مسودة)"], evidence=evidence, limitations=common_limits,
        model_version="rules-v1", details={"stage_risk": plan["stage_risk"]})
    from . import advice as ADV
    return {"plan": plan, "advice": ADV.build(plan, crop, irrigated), "blocks": {"yield": yb, "irrigation": ib, "stress": rb}, "warnings": warnings, "eligibility": elig,
            "crop_name_ar": spec.name_ar, "soil_ar": soil_ar}
