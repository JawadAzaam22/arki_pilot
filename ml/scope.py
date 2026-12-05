"""What each part of the system rests on, in one table for the UI and docs. There is no simulator in this project.

basis:  real      fitted and validated on observed official statistics
        physics   deterministic agronomic equations (FAO-56 / FAO-33)
        rules     transparent rules over climate/soil/crop tables
        ml        machine-learning model; its state comes from ml.model_status
"""
from __future__ import annotations

from . import weather_store, yield_admin
from .data_sources import centroids

APP_GOVS = ("hasakah", "aleppo", "hama", "suwayda", "tartus")


def components() -> dict:
    from .model_status import all_models

    m = all_models()
    wx_missing = [g for g in APP_GOVS if not weather_store.has_archive(g)]
    wx_ok = not wx_missing
    y = {f"{g['crop']}_{g['regime']}": g for g in m["models"]["yield_admin"]["groups"]}
    items = [
        dict(key="yield_level", basis="physics", ready=True, name_ar="مستوى الغلة المتوقع (حقل)", name_en="Expected yield level (field)",
             note_ar="تقدير إرشادي بمعادلات FAO-56/33 ومعايرة إدارية؛ ليس نموذج تعلم آلي محققاً على مستوى الحقل.",
             note_en="FAO-56/33-style advisory calibrated against administrative data; not a field-validated ML model."),
        dict(key="yield_range", basis="real", ready=True, name_ar="مدى الغلة المحتمل", name_en="Likely yield range",
             note_ar="من تقييم إحصاءات المحافظة؛ لا يعبّر عن مدى متحقق حقلياً.", note_en="From governorate-statistics evaluation; not a field-validated interval."),
        dict(key="irrigation", basis="physics", ready=True, name_ar="الري والاحتياج المائي", name_en="Irrigation and water need",
             note_ar="ميزان ماء FAO-56 بلا تعلّم آلي.", note_en="FAO-56 water balance, no machine learning."),
        dict(key="season_weather", basis="physics", ready=wx_ok, name_ar="طقس الموسم (سيناريوهات)", name_en="Season weather (scenarios)",
             note_ar=("أرشيف طقس تاريخي شبكي محفوظ محلياً؛ هوية نموذج المزود غير محفوظة في الملفات القديمة، وليس قياس محطة." if wx_ok else "أرشيف الطقس التاريخي غير متاح — خطة الموسم تتطلبه (لا يُولَّد طقس بديل)."),
             note_en=("Cached historical gridded weather; the legacy provider model identity is not recorded, and it is not a station measurement." if wx_ok else "Historical weather archive not downloaded — the season plan needs it (no weather is ever generated)."),
             detail={"missing": wx_missing}),
        dict(key="suitability", basis="rules", ready=True, name_ar="ملاءمة المحصول", name_en="Crop suitability",
             note_ar="قواعد ضبابية + مناطق الاستقرار الزراعي.", note_en="Fuzzy rules + agricultural stability zones."),
        dict(key="stage_risk", basis="rules", ready=True, name_ar="خطر الإجهاد حسب المرحلة", name_en="Stress risk by stage",
             note_ar="نسبة السنوات المناخية التي تجاوزت فيها العتبات (عتبات مسودة).", note_en="Share of climate years crossing thresholds (draft thresholds)."),
    ]
    names = {"yield_field": ("غلة الحقل (أثر النموذج)", "Field yield (model artifact)"),
             "yield_admin": ("تقييم الغلة الإداري (محافظة)", "Administrative yield evaluation (governorate)"),
             "crop_classification": ("تصنيف المحصول (أثر تجريبي)", "Crop classification (experimental artifact)"),
             "stress": ("إشارات الإجهاد", "Stress signals"),
             "soil_moisture_field": ("تصحيح رطوبة التربة بالحساس", "Sensor-residual soil-moisture correction"),
             "soil_moisture_regional": ("رطوبة التربة الإقليمية", "Regional soil moisture"),
             "environmental_anomaly": ("شذوذ الطقس البيئي", "Environmental weather anomaly")}
    for k, (ar, en) in names.items():
        st = m["models"][k]
        items.append(dict(key=f"ml_{k}", basis="ml", state=st["state"], ready=st.get("inference_enabled", False),
                          name_ar=ar, name_en=en, detail={kk: vv for kk, vv in st.items() if kk != "state"},
                          note_ar=_note(st, "ar"), note_en=_note(st, "en")))
    return {"components": items, "models": m["models"], "yield_groups": y, "governorates": list(centroids())}


def _note(st: dict, lang: str) -> str:
    s = st["state"]
    ar = {"rule_based": "التشغيل الحالي من قواعد أو حساب فيزيائي؛ لا يوجد نموذج حقلي معتمد للاستدلال.",
          "collecting_data": "توجد سجلات لكنها لا تحقق شروط التدريب بعد.", "unavailable": "لا بيانات كافية بعد.",
          "experimental_model": "يوجد أثر تجريبي لكنه غير معتمد للاستدلال؛ تُستخدم القواعد أو المعادلات.",
          "evaluated_model": "اجتاز التقييم المحدد؛ راجع نطاق التقييم قبل أي استخدام ميداني."}
    en = {"rule_based": "Current inference uses rules or physics; no approved field model is enabled.",
          "collecting_data": "Records exist but do not meet training conditions yet.", "unavailable": "Not enough data yet.",
          "experimental_model": "An experimental artifact exists but is not approved for inference; rules/physics remain active.",
          "evaluated_model": "Passed its stated evaluation; check the evaluation scope before field use."}
    return (ar if lang == "ar" else en)[s]


__all__ = ["components", "yield_admin"]
