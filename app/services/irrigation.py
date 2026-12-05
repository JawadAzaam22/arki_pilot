from ml import inference

from .catalog import STAGE_AR
from .context import FarmContext, data_as_of, quality, water_state
from .explainer import explain, unavailable
from .ml_bridge import balance_rows

ASSUMED_EFFICIENCY = 0.70
HORIZON = 7


def _evidence(q, irrigated):
    e = 0.15
    e += 0.25 if q["weather_fresh"] else 0
    e += 0.25 if q["sensor_fresh"] else 0
    e += 0.15 if (q["irrigation_logged"] or not irrigated) else 0
    e += 0.05 if q["sat_fresh"] else 0
    return e


def _ml_forecast(ctx, bal):
    from .context import sensor_anchors
    anchors = sensor_anchors(ctx)
    if not anchors:
        return None
    return inference.forecast_moisture(rows_anchored=bal["rows"], rows_physics=balance_rows(ctx, use_sensors=False), sensor_by_day=anchors,
                                       today=ctx.today, soil=ctx.farm.soil_texture, irrigated=bool(ctx.farm.is_irrigated),
                                       gov=ctx.farm.governorate)


def advise(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك وتاريخ زراعته أولاً", "لا يوجد موسم نشط لهذه الأرض")
    bal = water_state(ctx)
    if bal is None:
        return unavailable("حدّث بيانات الطقس ثم أعد المحاولة", "لا توجد بيانات طقس كافية لحساب الميزان المائي",
                           ["Open-Meteo"])
    rows = bal["rows"]
    obs = [r for r in rows if not r["is_forecast"] and r["day"] <= ctx.today]
    fut = [r for r in rows if r["is_forecast"] or r["day"] > ctx.today][:HORIZON]
    if not obs:
        return unavailable("لا ملاحظات طقس حتى اليوم", "الموسم لم يبدأ بعد أو لا توجد بيانات", ["Open-Meteo"])
    now = obs[-1]
    q = quality(ctx, bal)
    irrigated = ctx.farm.is_irrigated
    ev = _evidence(q, irrigated)
    stage = STAGE_AR.get(now["stage"], now["stage"])
    rain_f = sum(r["rain"] for r in fut)
    pct = 100 * now["dr"] / now["taw"]

    limits = [
        "تقدير نظري بمنهجية FAO-56 وليس قياساً ميدانياً؛ نوع التربة والعمق الجذري افتراضيان.",
        "القرار النهائي للمزارع أو المختص؛ هذه إشارة لمراجعة الري وليست أمراً.",
    ]
    if not q["sensor_fresh"]:
        limits.append("لا قراءة حساس حديثة (<48 ساعة): رطوبة التربة محسوبة نظرياً فقط.")
    if irrigated and not q["irrigation_logged"]:
        limits.append("لا سجل ري: التقدير يفترض أنك لم تروِ منذ بدء الحساب — سجّل مرات الري لتحسينه.")
    if bal["partial"]:
        limits.append("بيانات الطقس لا تغطي بداية الموسم كاملة؛ الحالة الابتدائية للتربة افتراضية.")
    if bal["gaps"]:
        limits.append(f"{bal['gaps']} يوم ناقص في بيانات الطقس عُوّض بقيم تقريبية.")
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")

    sources = ["ميزان مائي FAO-56", "طقس Open-Meteo (هوية النموذج غير محفوظة في الأرشيف القديم)"]
    if now["anchored"] or bal["anchors_used"]:
        sources.append("حساس رطوبة التربة (تصحيح الحالة)")
    details = {
        "stage": stage, "kc": round(now["kc"], 2), "et0_mm": round(now["et0"], 2), "etc_mm": round(now["etc"], 2),
        "depletion_mm": round(now["dr"], 1), "taw_mm": round(now["taw"], 1), "raw_mm": round(now["raw"], 1),
        "depletion_pct_of_taw": round(pct), "ks": round(now["ks"], 2), "root_depth_m": round(now["zr"], 2),
        "rain_next7_mm": round(rain_f, 1), "sensor_anchored_days": bal["anchors_used"],
        "forecast_depletion": [{"day": str(r["day"]), "dr": round(r["dr"], 1)} for r in fut],
    }
    reason = (f"المرحلة: {stage}. استنزاف الماء في منطقة الجذور {now['dr']:.0f} من {now['taw']:.0f} مم "
              f"(حد الإجهاد {now['raw']:.0f} مم). الاستهلاك ≈ {now['etc']:.1f} مم/يوم "
              f"(ET0 {now['et0']:.1f} × Kc {now['kc']:.2f}). مطر متوقع خلال 7 أيام: {rain_f:.0f} مم.")

    if now["stage"] == "finished":
        return explain(action="انتهى الموسم وفق تاريخ الزراعة المسجّل", reason=reason, sources=sources,
                       evidence=ev, limitations=limits, data_as_of=data_as_of(q), details=details,
                       days_until_irrigation=None)

    if not irrigated:
        if now["ks"] < 1:
            act = f"أرض بعلية: المحصول تحت عجز مائي (Ks={now['ks']:.2f}). لا ري متاح؛ راقب الحقل ميدانياً."
        elif rain_f >= 10:
            act = "أرض بعلية: لا عجز حالياً، ومطر متوقع يحسّن الوضع."
        else:
            act = "أرض بعلية: لا عجز حالياً؛ تابع الأمطار، فالاستنزاف يزداد دون مطر."
        return explain(action=act, reason=reason, sources=sources, evidence=ev, limitations=limits,
                       data_as_of=data_as_of(q), details=details, days_until_irrigation=None, rainfed=True)

    if now["dr"] >= now["raw"]:
        days, net = 0, now["dr"]
    else:
        trig = next((r for r in fut if r["dr"] >= r["raw"]), None)
        days, net = ((max(0, (trig["day"] - ctx.today).days), trig["dr"]) if trig else (None, None))
        mlf = _ml_forecast(ctx, bal)
        if mlf:
            details["ml_forecast"] = mlf
            reason += f" تنبؤ التعلم الآلي (مصحَّح بقراءات الحساس، انحراف النموذج {mlf['last_residual']:+.3f}): "
            h = mlf["days_until_threshold"]
            reason += f"بلوغ حد الإجهاد خلال {h} أيام." if h else "لا بلوغ لحد الإجهاد خلال 7 أيام."
            limits.append("التصحيح بالتعلم الآلي يعمل فقط مع قراءات حساس حديثة ونموذج مُختبَر؛ وإلا فالحساب فيزيائي بحت.")
            if h:
                days, net = h, fut[min(h, len(fut)) - 1]["dr"]
            else:
                days, net = None, None
    if days is None:
        act = f"لا حاجة للري خلال الأيام السبعة القادمة وفق التقدير (استنزاف {pct:.0f}% من الماء المتاح)."
        urgency = "منخفض"
    else:
        gross = net / ASSUMED_EFFICIENCY
        when = "اليوم" if days == 0 else f"خلال {days} أيام"
        act = (f"راجع الري {when}: الكمية التقريبية {net:.0f} مم صافي "
               f"(≈{gross:.0f} مم عند كفاءة ري {int(ASSUMED_EFFICIENCY*100)}%).")
        urgency = "مرتفع" if days <= 1 else "متوسط" if days <= 3 else "منخفض"
        details["net_mm"] = round(net, 1)
        details["gross_mm_assumed_eff"] = round(gross, 1)
    details["urgency"] = urgency
    return explain(action=act, reason=reason, sources=sources, evidence=ev, limitations=limits,
                   data_as_of=data_as_of(q), details=details, days_until_irrigation=days, urgency=urgency)
