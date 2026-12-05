"""Farmer-facing season advice, built from the season plan. Structured items (code + params) so any UI language can render them."""
from __future__ import annotations


def build(plan: dict, crop: str, irrigated: bool) -> list[dict]:
    out: list[dict] = []
    s = plan["season"]
    st = {x["stage"]: x for x in s["stages"]}
    if not s["planting_window_ok"]:
        out.append({"code": "planting_window", "level": "important", "params": {"months": s["usual_planting_months"]}})
    mid = st.get("mid")
    if mid:
        out.append({"code": "critical_stage", "level": "important", "params": {"start": mid["start"], "end": mid["end"]}})
    risk = plan.get("stage_risk", {})
    for key, code in (("p_frost", "frost_watch"), ("p_heat", "heat_watch"), ("p_water", "water_watch")):
        best = max(((k, v) for k, v in risk.items() if v[key] >= 0.2), key=lambda kv: kv[1][key], default=None)
        if best:
            k, v = best
            out.append({"code": code, "level": "critical" if v[key] >= 0.5 and v["sensitive"] else "important",
                        "params": {"stage": k, "start": st[k]["start"], "end": st[k]["end"], "share": round(v[key], 2)}})
    irr = plan["irrigation"]
    if irrigated:
        out.append({"code": "irrigation_total", "level": "important", "params": {"mm": irr["mean_mm"], "p10": irr["p10_mm"], "p90": irr["p90_mm"]}})
    else:
        out.append({"code": "rainfed_note", "level": "info", "params": {"supplemental_mm": irr["mean_mm"]}})
    mg = plan.get("management", {})
    if mg.get("sowing_delay", {}).get("days_after_window", 0) > 0:
        out.append({"code": "late_sowing", "level": "important", "params": {"days": mg["sowing_delay"]["days_after_window"]}})
    if mg.get("seed", {}).get("status") in ("below_optimum", "above_optimum"):
        out.append({"code": "seed_rate", "level": "info", "params": {"status": mg["seed"]["status"], "rate": mg["seed"]["rate_kg_ha"], "optimum": round(mg["seed"]["optimum_kg_ha"])}})
    out.append({"code": "harvest", "level": "info", "params": {"date": s["harvest"]}})
    order = {"critical": 0, "important": 1, "info": 2}
    return sorted(out, key=lambda a: order[a["level"]])
