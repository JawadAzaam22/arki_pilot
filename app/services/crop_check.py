from __future__ import annotations

from statistics import StatisticsError, correlation

from .catalog import CropSpec, all_crops
from .context import FarmContext, data_as_of, quality
from .explainer import explain, unavailable

CEREALS = {"wheat", "barley"}
PEAK = {"wheat": 0.80, "barley": 0.75, "maize": 0.85, "cotton": 0.75}


def expected_ndvi(crop: CropSpec, t: int) -> float:
    sd, peak = crop.stage_days, PEAK.get(crop.key, 0.8)
    if t < 0:
        return 0.15
    if t < sd.ini:
        return 0.15 + 0.05 * t / sd.ini
    if t < sd.ini + sd.dev:
        return 0.20 + (peak - 0.20) * (t - sd.ini) / sd.dev
    if t < sd.ini + sd.dev + sd.mid:
        return peak
    f = min(1.0, (t - sd.ini - sd.dev - sd.mid) / sd.late)
    return peak - (peak - 0.25) * f


def _r(crop: CropSpec, pts: list[tuple[int, float]]) -> float | None:
    try:
        return correlation([expected_ndvi(crop, t) for t, _ in pts], [v for _, v in pts])
    except StatisticsError:
        return None


def check(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك أولاً", "لا يوجد موسم نشط")
    crop, planting = ctx.crop, ctx.season.planting_date
    q = quality(ctx, None)
    if crop.kind == "tree" or planting is None:
        return explain(
            action="المحصول معتمد كما صرّحت به (شجرة معمّرة)",
            reason="الأشجار المعمّرة لا تُصنَّف بمنحنى موسمي؛ نعتمد تصريحك.",
            sources=["تصريح المزارع"], evidence=0.5,
            limitations=["لا تحقق آلي من نوع الأشجار في هذه النسخة."], data_as_of=data_as_of(q), declared=crop.key)
    pts = sorted({(s.obs_date - planting).days: s.ndvi for s in ctx.sat
                  if s.ndvi is not None and s.obs_date >= planting}.items())
    base_limits = ["لا يستطيع التمييز بين القمح والشعير (منحنياهما متقاربان).",
                   "مقارنة شكل المنحنى فقط؛ ليس مصنّفاً مدرَّباً على بيانات معلَّمة."]
    if q["synthetic"]:
        base_limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    if len(pts) < 4:
        return explain(action=f"المحصول المصرّح: {crop.name_ar}. نحتاج 4 قراءات قمر صناعي على الأقل للتحقق",
                       reason=f"توفّر {len(pts)} قراءة صالحة فقط منذ الزراعة", sources=["تصريح المزارع", "Sentinel-2"],
                       evidence=0.2, limitations=base_limits + ["الغيوم تقلّل القراءات الصالحة."],
                       data_as_of=data_as_of(q), declared=crop.key, consistency=None)
    scores = {k: _r(c, pts) for k, c in all_crops().items() if c.kind == "field"}
    mine = scores.get(crop.key)

    twins = CEREALS if crop.key in CEREALS else {crop.key}
    others = {k: v for k, v in scores.items() if k not in twins and v is not None}
    best_k, best_v = max(others.items(), key=lambda kv: kv[1], default=(None, None))
    if mine is None:
        label, action = "غير محدد", f"تعذّر الحكم (منحنى NDVI شبه ثابت). المحصول المصرّح: {crop.name_ar}"
    elif best_v is not None and best_v - mine > 0.15:
        label = "غير متّسق"
        action = f"راجع: منحنى النبات أقرب إلى {all_crops()[best_k].name_ar} منه إلى {crop.name_ar}"
    elif mine >= 0.7:
        label, action = "متّسق", f"حقلك يبدو {crop.name_ar} فعلاً (المنحنى متّسق مع تصريحك)"
    elif mine >= 0.4:
        label, action = "متّسق جزئياً", f"المنحنى متّسق جزئياً مع {crop.name_ar}؛ قد يكون التأخر بسبب موعد الزراعة أو الغيوم"
    else:
        label, action = "غير متّسق", f"المنحنى لا يطابق {crop.name_ar} المصرّح؛ تحقق من تاريخ الزراعة والمحصول"
    reason = (f"ارتباط منحنى NDVI المرصود (n={len(pts)}) مع المنحنى المتوقع لـ{crop.name_ar}: "
              + ("—" if mine is None else f"{mine:.2f}") + ". النتيجة: " + label)
    ev = min(0.65, 0.25 + 0.05 * len(pts))
    return explain(action=action, reason=reason, sources=["تصريح المزارع", "Sentinel-2 (NDVI)"], evidence=ev,
                   limitations=base_limits, data_as_of=data_as_of(q), model_version="ndvi-template-v0",
                   details={"correlation": {k: (None if v is None else round(v, 2)) for k, v in scores.items()}},
                   declared=crop.key, consistency=label)
