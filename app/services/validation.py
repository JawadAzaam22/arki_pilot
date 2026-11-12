from __future__ import annotations

import math

from .context import FarmContext, data_as_of, quality, sensor_anchors, water_state
from .explainer import explain, unavailable

TARGET_RMSE = 0.05


def validate(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك أولاً", "لا يوجد موسم نشط")
    sensors = sensor_anchors(ctx)
    bal = water_state(ctx, use_sensors=False)
    if not sensors or bal is None:
        return unavailable("لا قراءات حساس للمقارنة", "لا توجد قراءات رطوبة تربة مقيسة", ["حساس رطوبة التربة"])
    model = {r["day"]: r["theta"] for r in bal["rows"] if not r["is_forecast"]}
    pairs = [(model[d], s, d) for d, s in sensors.items() if d in model]
    if len(pairs) < 5:
        return unavailable("نحتاج 5 أيام مقارنة على الأقل", f"عدد أيام المقارنة المتاحة: {len(pairs)}", ["حساس رطوبة التربة"])
    errs = [m - s for m, s, _ in pairs]
    rmse = math.sqrt(sum(e * e for e in errs) / len(errs))
    bias = sum(errs) / len(errs)
    ok = rmse <= TARGET_RMSE
    q = quality(ctx, bal)
    limits = ["عقدة حساس واحدة لا تمثّل الحقل كله ولا تعاير نموذجاً وطنياً؛ هي إثبات جدوى فقط.",
              "جودة المقارنة تعتمد على معايرة الحساس لنوع تربتك.",
              "الأخطاء تشمل خطأ الحساس نفسه وخطأ الافتراضات (قوام التربة، العمق الجذري)."]
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — النتيجة لا تعبّر عن أداء حقيقي.")
    return explain(
        action=("النموذج النظري قريب من الحساس" if ok else "النموذج النظري يبتعد عن الحساس — يحتاج معايرة (قوام التربة/العمق الجذري)"),
        reason=f"على {len(pairs)} يوماً: RMSE={rmse:.3f} و bias={bias:+.3f} (m³/m³). الهدف المبدئي RMSE ≤ {TARGET_RMSE}.",
        sources=["ميزان مائي FAO-56", "حساس رطوبة التربة"], evidence=min(0.8, 0.3 + 0.02 * len(pairs)),
        limitations=limits, data_as_of=data_as_of(q), model_version="validation-v0",
        details={"n": len(pairs), "rmse": round(rmse, 4), "bias": round(bias, 4), "target_rmse": TARGET_RMSE},
        meets_target=ok)
