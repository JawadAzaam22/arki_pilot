from __future__ import annotations

from statistics import StatisticsError, correlation

from ml import eligibility, inference

from .catalog import CropSpec, all_crops
from .context import FarmContext, data_as_of, quality
from .explainer import explain, unavailable
from .ml_bridge import agri_year_obs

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
    """Crop check + regional eligibility warning (R4): a declared crop that is unrealistic for the governorate is flagged, never blocked."""
    r = _check_core(ctx)
    gov = ctx.farm.governorate
    if r.get("available", True) and ctx.crop and gov:
        e = eligibility.evaluate(ctx.crop.key, gov, bool(ctx.farm.is_irrigated))
        r.setdefault("details", {})["eligibility"] = e
        if e["status"] in ("risky", "not_recommended"):
            r["limitations"] = [f"⚠️ {e['status_ar']}: {ctx.crop.name_ar} — {e['reason_ar']} (تحذير فقط، والقرار لك)"] + list(r["limitations"])
    return r


def _check_core(ctx: FarmContext) -> dict:
    if not (ctx.season and ctx.crop):
        return unavailable("سجّل محصولك أولاً", "لا يوجد موسم نشط")
    crop, planting = ctx.crop, ctx.season.planting_date
    q = quality(ctx, None)
    if crop.kind == "tree":
        return explain(
            action="المحصول معتمد كما صرّحت به (شجرة معمّرة)",
            reason="الأشجار المعمّرة لا تُصنَّف بمنحنى موسمي؛ نعتمد تصريحك.",
            sources=["تصريح المزارع"], evidence=0.5,
            limitations=["لا تحقق آلي من نوع الأشجار في هذه النسخة."], data_as_of=data_as_of(q), declared=crop.key)
    if planting is None:
        return explain(
            action=f"المحصول المصرّح: {crop.name_ar}. أضف تاريخ الزراعة للتحقق من المنحنى",
            reason="لا يوجد تاريخ زراعة لمقارنة منحنى NDVI الموسمي.",
            sources=["تصريح المزارع"], evidence=0.2,
            limitations=["لا يمكن التحقق الموسمي دون تاريخ زراعة."], data_as_of=data_as_of(q),
            declared=crop.key, consistency=None)
    ml = _ml_check(ctx, q)
    if ml is not None:
        return ml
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


def _ml_check(ctx: FarmContext, q: dict) -> dict | None:
    """Time-constrained DTW against reference NDVI signatures (ml/dtw_classifier.py). None -> use the curve-template fallback."""
    obs = agri_year_obs(ctx)
    if len(obs) < 4:
        return None
    planting_month = ctx.season.planting_date.month if ctx.season and ctx.season.planting_date else None
    regime = "irrigated" if bool(ctx.farm.is_irrigated) else "rainfed"
    res = inference.classify_crop(obs, ctx.crop.key, ctx.farm.governorate,
                                  regime=regime, soil_texture=ctx.farm.soil_texture,
                                  sowing_month=planting_month)
    if res is None:
        return None
    names = {k: c.name_ar for k, c in all_crops().items()}
    names["fallow"] = "أرض بدون محصول قائم (بور/تربة/أعشاب)"
    top, pt = res["top"], res["proba"][res["top"]]
    ranked = sorted(res["proba"].items(), key=lambda kv: -kv[1])[:3]
    if res["status"] != "ok":
        return _ml_undecided(ctx, q, res, names, ranked)
    verdict = {"consistent": "متّسق", "partial": "متّسق جزئياً", "inconsistent": "غير متّسق"}[res["verdict"]]
    if res["ambiguous_cereal"]:
        pc = res["proba"].get("wheat", 0) + res["proba"].get("barley", 0)
        guess = f"المنحنى أقرب نسبياً إلى الحبوب الشتوية (قمح أو شعير) بمؤشر مطابقة {pc:.0%} — لا يمكن الفصل بينهما بثقة"
    else:
        guess = f"المنحنى أقرب إلى {names[top]} بمؤشر مطابقة نسبي {pt:.0%} (ليس احتمالاً معايراً)"
    if res["verdict"] == "consistent":
        action = guess + f" — متّسق مع تصريحك ({ctx.crop.name_ar})"
    elif res["verdict"] == "partial":
        action = guess + f". تصريحك ({ctx.crop.name_ar}) محتمل جزئياً ({res['p_declared']:.0%}) — راجع تاريخ الزراعة"
    else:
        action = guess + f". لا يطابق تصريحك ({ctx.crop.name_ar}: {res['p_declared'] or 0:.0%}) — تحقق ميدانياً"
    real = res["n_real_refs"] > 0
    limits = ["لا تتوفر بعد حقول سورية معلَّمة بكمية كافية؛ تتحسن النتيجة كلما أُكِّدت محاصيل حقيقية." if not real
              else f"يستند إلى {res['n_real_refs']} سلسلة موسمية لحقول موسومة ومتحقق منها.",
              "كلما اكتمل الموسم كان الحكم أدق؛ في بداية الموسم يتشابه القمح والشعير وكذلك الذرة والقطن.",
              "الغيوم تقلّل القراءات الصالحة، والمنحنى يُنقّى بمرشّح غاوسي قبل المقارنة."]
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    ev = min(0.85 if real else 0.6, pt * (0.85 if real else 0.6))
    return explain(action=action, reason="مطابقة المنحنى الزمني لـNDVI (n=%d قراءة) مع بصمات مرجعية بخوارزمية DTW المقيّدة زمنياً (±30 يوماً). الأقرب: %s."
                   % (len(obs), "، ".join(f"{names[k]} {v:.0%}" for k, v in ranked)),
                   sources=["تصريح المزارع", "Sentinel-2 (NDVI)", "بصمات مرجعية (DTW)"], evidence=ev, limitations=limits,
                   data_as_of=data_as_of(q), model_version=f"dtw-{res['model_version']}",
                   details={"relative_match_scores": {k: round(v, 3) for k, v in res["proba"].items()}, "score_semantics": res.get("probability_semantics"), "distances": res["distances"],
                            "n_signatures": res["n_prototypes"], "n_verified_training_fields_for_top": res["n_real_refs"],
                            "context_used": res.get("context_used", []), "context_not_applied": res.get("context_not_applied", [])},
                   declared=ctx.crop.key, consistency=verdict, predicted_crop=top, ml=True)


def _ml_undecided(ctx: FarmContext, q: dict, res: dict, names: dict, ranked: list) -> dict:
    """The model declines to name a crop: too early in the season, unlike any reference curve, or two classes too close."""
    st = res["status"]
    top3 = "، ".join(f"{names[k]} {v:.0%}" for k, v in ranked)
    if st == "insufficient_season":
        action = (f"لا يمكن الجزم بنوع المحصول بعد: القراءات تغطي حتى {res['last_obs_date']} فقط — يلزم قراءات حتى نهاية يناير على الأقل "
                  "(والأفضل حتى مايو)")
        why = "في أول الموسم (سبتمبر–ديسمبر) تتشابه الحقول كلها: تربة عارية أو بقايا حصاد أو زراعة حديثة، فلا يكفي المنحنى للتمييز."
    elif st == "out_of_distribution":
        action = "منحنى الحقل لا يشبه أي بصمة مرجعية بوضوح — تحقق ميدانياً من المحصول"
        why = "أقرب بصمة بعيدة عن المنحنى المرصود (مصدر ضجيج، أو غيوم، أو محصول/إدارة غير ممثَّلة في المرجع)."
    else:
        action = f"النتيجة غير حاسمة: أقرب احتمالين متقاربان ({top3})"
        why = "الفارق بين المحتمَلَين صغير فلا يصح إعلان محصول واحد."
    limits = ["لا يُعرض محصول مقترح لأن الثقة غير كافية؛ التخمين هنا مضلّل أكثر من أن يكون مفيداً.",
              "الأشجار المتباعدة (بساتين فتيّة أو بعل) تعطي NDVI منخفضاً قريباً من التربة العارية لأن بكسل Sentinel-2 (10 م) يخلط الأشجار بالتربة.",
              "لا توجد بعد بصمات من حقول سورية مؤكَّدة؛ أكّد المحصول من الواجهة لتُسجَّل عيّنة حقيقية."]
    if q["synthetic"]:
        limits.insert(0, "⚠️ بيانات تجريبية (synthetic) — لأغراض العرض فقط.")
    return explain(action=action, reason=f"{why} أقرب النتائج (للشفافية فقط): {top3}.",
                   sources=["تصريح المزارع", "Sentinel-2 (NDVI)", "بصمات مرجعية (DTW)"], evidence=0.1, limitations=limits,
                   data_as_of=data_as_of(q), model_version=f"dtw-{res['model_version']}",
                   details={"status": st, "n_obs": res["n_obs"], "last_obs_date": res["last_obs_date"], "mean_ndvi": round(res["mean_ndvi"], 3),
                            "relative_match_scores": {k: round(v, 3) for k, v in res["proba"].items()}, "score_semantics": res.get("probability_semantics"), "distances": res["distances"]},
                   declared=ctx.crop.key, consistency="غير حاسم", predicted_crop=None, ml=True)
