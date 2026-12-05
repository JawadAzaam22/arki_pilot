from __future__ import annotations

from statistics import mean

from ml import inference

from .catalog import STAGE_AR, CropSpec
from .context import FarmContext, data_as_of, quality, water_state
from .explainer import explain, unavailable
from .ml_bridge import sat_tuples, weather_rows


def _sat_signals(crop: CropSpec, stage: str, sat: list) -> tuple[list, list]:
    sig, miss = [], []
    if crop.kind != "field":
        return sig, ["مؤشرات NDVI/NDMI لا تُستخدم للأشجار في هذه النسخة"]
    if stage in ("late", "finished"):
        return sig, ["تراجع NDVI في مرحلة النضج طبيعي — لم يُعتمد كإشارة"]
    pts = [s for s in sat if s.ndvi is not None]
    if len(pts) < 2:
        return sig, ["أقل من قراءتي قمر صناعي صالحتين"]
    last, prev = pts[-1], pts[-4:-1]
    if (last.obs_date - prev[-1].obs_date).days > 25:
        return sig, ["الفجوة بين آخر قراءتين للقمر الصناعي كبيرة (>25 يوماً)"]
    drop = max(p.ndvi for p in prev) - last.ndvi
    if drop > 0.08:
        sig.append({"key": "ndvi_drop", "label": f"تراجع NDVI بمقدار {drop:.2f} عن القراءات السابقة",
                    "weight": 0.25})
    nd_prev = [p.ndmi for p in prev if p.ndmi is not None]
    if last.ndmi is not None and nd_prev and mean(nd_prev) - last.ndmi > 0.05:
        sig.append({"key": "ndmi_drop", "label": f"انخفاض رطوبة الغطاء النباتي NDMI بمقدار {mean(nd_prev)-last.ndmi:.2f}",
                    "weight": 0.2})
    return sig, miss


def detect(ctx: FarmContext) -> dict:
    crop, bal = ctx.crop, water_state(ctx)
    obs = [r for r in (bal["rows"] if bal else []) if not r["is_forecast"] and r["day"] <= ctx.today]
    now = obs[-1] if obs else None
    stage = now["stage"] if now else "ini"
    sensitive = (stage in crop.sensitive_stages) if crop.kind == "field" else (ctx.today.month in crop.sensitive_months)
    mult = 1.3 if sensitive else 1.0
    signals, missing = [], []

    if now:
        ks = now["ks"]
        if ks < 1.0:
            w = 0.5 if ks < 0.6 else 0.35 if ks < 0.85 else 0.15
            signals.append({"key": "water", "label": f"عجز مائي في منطقة الجذور (Ks={ks:.2f}، استنزاف {now['dr']:.0f}/{now['taw']:.0f} مم)",
                            "weight": w * mult})
    else:
        missing.append("لا ميزان مائي (بيانات طقس ناقصة)")

    s_sig, s_miss = _sat_signals(crop, stage, ctx.sat)
    signals += s_sig
    missing += s_miss

    recent = [w for w in ctx.weather if not w.is_forecast and w.day <= ctx.today][-5:]
    if len(recent) >= 3:
        hot = sum(1 for w in recent if w.tmax_c is not None and w.tmax_c >= crop.heat_threshold_c)
        if hot >= 2:
            signals.append({"key": "heat", "label": f"{hot} أيام من آخر {len(recent)} بحرارة عظمى ≥ {crop.heat_threshold_c:.0f}°C",
                            "weight": 0.35 if sensitive else 0.15})
        cold = sum(1 for w in recent[-3:] if w.tmin_c is not None and w.tmin_c <= crop.frost_threshold_c)
        if cold:
            signals.append({"key": "frost", "label": f"حرارة دنيا ≤ {crop.frost_threshold_c:.0f}°C خلال آخر 3 أيام",
                            "weight": 0.4 if sensitive else 0.2})
    else:
        missing.append("بيانات طقس حديثة غير كافية لفحص الحرارة/الصقيع")
    fut = [w for w in ctx.weather if w.day > ctx.today][:3]
    if any(w.tmin_c is not None and w.tmin_c <= crop.frost_threshold_c for w in fut):
        signals.append({"key": "frost_forecast", "label": f"تنبؤ بصقيع (≤ {crop.frost_threshold_c:.0f}°C) خلال 3 أيام",
                        "weight": 0.35 if sensitive else 0.2})

    score = min(1.0, sum(s["weight"] for s in signals))
    severity = "لا إشارات" if score < 0.2 else "منخفض" if score < 0.4 else "متوسط" if score < 0.65 else "مرتفع"
    q = quality(ctx, bal)
    ev = 0.1 + (0.3 if now else 0) + (0.2 if q["sat_fresh"] else 0) + (0.1 if q["weather_fresh"] else 0) + (0.15 if q["sensor_fresh"] else 0)
    return {"score": score, "severity": severity, "alert": score >= 0.4, "signals": signals, "missing": missing,
            "stage": stage, "sensitive": sensitive, "evidence": min(0.85, ev), "q": q, "bal": bal}


CAUSE_AR = {"none": "لا إجهاد", "water": "إجهاد مائي", "heat": "إجهاد حراري", "frost": "إجهاد صقيع"}


def _ml_stress(ctx: FarmContext, r: dict) -> dict | None:
    bal = r["bal"]
    if not bal or ctx.crop is None:
        return None
    return inference.diagnose_stress(crop_key=ctx.crop.key, rows=bal["rows"], weather=weather_rows(ctx), sat=sat_tuples(ctx), day=ctx.today)


def advise(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك وتاريخ زراعته أولاً", "لا يوجد موسم نشط لهذه الأرض")
    r = detect(ctx)
    q = r["q"]
    ml = _ml_stress(ctx, r)
    stage_ar = STAGE_AR.get(r["stage"], r["stage"])
    if r["signals"]:
        reason = "؛ ".join(s["label"] for s in r["signals"])
    else:
        reason = "لا توجد إشارات إجهاد وفق القواعد الحالية"
    if r["sensitive"]:
        reason += f" — والحقل الآن في مرحلة حسّاسة ({stage_ar})."
    action = {"مرتفع": "تحقق ميدانياً من الحقل اليوم وراجع خطة الري",
              "متوسط": "تحقق ميدانياً من الحقل خلال أيام وراجع الري إن أمكن",
              "منخفض": "راقب الحقل؛ إشارة ضعيفة",
              "لا إشارات": "استمر بالمراقبة"}[r["severity"]]
    sources = ["ميزان مائي FAO-56", "طقس Open-Meteo (هوية النموذج غير محفوظة في الأرشيف القديم)"]
    if r["bal"] and r["bal"]["anchors_used"]:
        sources.append("حساس رطوبة التربة")
    if q["sat_fresh"]:
        sources.append("Sentinel-2 (NDVI/NDMI)")
    limits = ["إشارة احتمالية وليست تشخيصاً مؤكداً (لا يميّز بين العطش والمرض والملوحة وغيرها).",
              "القواعد والعتبات مسودة وتحتاج معايرة بملاحظات ميدانية.", "لا تُغني عن الزيارة الميدانية."]
    limits += [f"بيانات ناقصة: {m}" for m in r["missing"]]
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    details = {"score": round(r["score"], 2), "stage": stage_ar, "signals": r["signals"]}
    version, alert, severity = "stress-rules-v0", r["alert"], r["severity"]
    if ml:
        risk = 1 - ml["proba"]["none"]
        cause = CAUSE_AR[ml["top"]]
        severity = "مرتفع" if risk >= 0.65 else "متوسط" if risk >= 0.4 else "منخفض" if risk >= 0.2 else "لا إشارات"
        alert = r["alert"] or risk >= 0.5
        action = ((f"{cause} محتمل بثقة {ml['confidence']:.0%}" + (" (مؤشر مبدئي)" if ml["n_real"] == 0 else ""))
                  if ml["top"] != "none" else "لا إجهاد محتمل حالياً") + \
                 " — " + {"مرتفع": "تحقق ميدانياً اليوم", "متوسط": "تحقق ميدانياً خلال أيام", "منخفض": "راقب الحقل",
                          "لا إشارات": "استمر بالمراقبة"}[severity]
        reason += " | احتمالات النموذج: " + "، ".join(f"{CAUSE_AR[k]} {v:.0%}" for k, v in sorted(ml["proba"].items(), key=lambda kv: -kv[1]) if v >= 0.05)
        sources.append("نموذج تصنيف الإجهاد (تعلّم آلي)")
        limits.insert(0, "الاحتمالات من نموذج دُرّب على تسميات شبه مؤكَّدة وليس على تشخيصات حقلية؛ صحّح السبب الحقيقي من زر التقييم ليُسجَّل كعيّنة موثوقة."
                      if ml["n_real"] == 0 else f"النموذج تعلّم من {ml['n_real']} تصحيحاً حقيقياً.")
        details["ml"] = {"proba": {k: round(v, 3) for k, v in ml["proba"].items()}, "features": ml["features"]}
        version = f"stress-ml-{ml['model_version']}+rules"
    return explain(action=action, reason=reason, sources=sources, evidence=r["evidence"], limitations=limits,
                   data_as_of=data_as_of(q), model_version=version, details=details,
                   alert=alert, severity=severity, stage=r["stage"])
