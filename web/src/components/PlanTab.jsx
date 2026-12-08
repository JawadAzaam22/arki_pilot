import { useEffect, useState } from "react";
import { AlertTriangle, CalendarCheck, CheckCircle2, Cloud, Droplets, FlaskConical, Gauge, Leaf, Package, Snowflake, Sprout, Sun, Timer, TrendingUp, Tractor, Wheat, Waves, Wind, Download } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Accordion, Card, Chip, Integrity, Kpi, Ltr, Note } from "./ui.jsx";
import { ClimateChart, HistoryChart } from "./Charts.jsx";
import { seasonLabel } from "../hooks.js";

const ADV = {
  irrigation_total: ["water", Droplets, "tag_irrigation"], critical_stage: ["gold", Wheat, "tag_phenology"], frost_watch: ["crit", Snowflake, "tag_risk"],
  heat_watch: ["risk", Sun, "tag_risk"], water_watch: ["crit", Droplets, "tag_risk"], planting_window: ["risk", AlertTriangle, "tag_planting"],
  late_sowing: ["risk", Timer, "tag_planting"], seed_rate: ["green", Sprout, "tag_seed"], harvest: ["gold", Tractor, "tag_harvest"], rainfed_note: ["water", Cloud, "tag_irrigation"],
};

function adviceText(t, date, a, lang) {
  const p = { ...a.params };
  for (const k of ["start", "end"]) if (p[k]) p[k] = date(p[k]);
  if (p.date) p.date = date(p.date, { day: "numeric", month: "long", year: "numeric" });
  if (p.stage) p.stage = t(`stage_${p.stage}`);
  if (p.share != null) p.pct = `${Math.round(p.share * 100)}%`;
  if (p.months) p.months = p.months.join(lang === "ar" ? "، " : ", ");
  if (p.status) p.dir = t(p.status === "below_optimum" ? "a_seed_below" : "a_seed_above");
  for (const k of ["mm", "p10", "p90", "supplemental_mm"]) if (p[k] != null) p[k] = Math.round(p[k]);
  return t(`a_${a.code}`, p);
}

export function SetupCard({ onDone }) {
  const { t, gov } = useI18n();
  const [job, setJob] = useState(null);
  useEffect(() => {
    if (!job?.running) return;
    const id = setInterval(async () => { const s = await api.dataStatus().catch(() => null); if (s) { setJob(s.job); if (!s.job.running) { clearInterval(id); onDone?.(); } } }, 3000);
    return () => clearInterval(id);
  }, [job?.running]);
  const start = async () => { await api.startWeather(); setJob((await api.dataStatus()).job); };
  return (
    <Card className="empty"><Cloud size={44} color="var(--water)" /><h2 className="h-lg">{t("setup_title")}</h2><p className="mut" style={{ maxWidth: 560 }}>{t("setup_text")}</p>
      {job?.running ? <div className="row"><div className="spin" /><span>{t("downloading")} {job.done}/{job.total || "…"} {job.step?.startsWith("weather:") ? gov(job.step.slice(8)) : job.step}</span></div>
        : <button className="btn lg" onClick={start}><Download size={18} />{t("setup_btn")}</button>}
      {job?.error && <Note tone="dng">{job.error}</Note>}
      <p className="cap mono">python -m ml.pipeline weather</p></Card>
  );
}

export default function PlanTab({ data, farm, sat }) {
  const { t, num, date, crop, gov, expert, lang, list } = useI18n();
  const [sc, setSc] = useState("average");
  const pl = data.plan, y = pl.yield, avg = pl.scenarios.average, s = pl.scenarios[sc];
  // Backend warnings are Arabic; in English rebuild the same warning set from structured plan data.
  const warningNotes = lang === "ar" ? data.warnings : (() => {
    const out = [];
    const c = crop(pl.inputs.crop);
    if (!pl.season.planting_window_ok)
      out.push(t("w_planting_window", { crop: c, months: list(pl.season.usual_planting_months) }));
    const el = data.eligibility;
    if (el && ["risky", "not_recommended"].includes(el.status)) {
      const reason = el.reason_en ? ` — ${el.reason_en}` : "";
      out.push(t("w_eligibility", { crop: c, regime: t(pl.inputs.irrigated ? "irrigated_short" : "rainfed_short"), status: `${t(`el_${el.status}`)}${reason}` }));
    }
    const mg = pl.management || {};
    if (mg.sowing_delay?.days_after_window > 0)
      out.push(t("w_sowing_delay", { days: mg.sowing_delay.days_after_window, factor: mg.sowing_delay.factor }));
    if (["below_optimum", "above_optimum"].includes(mg.seed?.status))
      out.push(t("w_seed_rate", {
        rate: mg.seed.rate_kg_ha, dir: t(mg.seed.status === "below_optimum" ? "a_seed_below" : "a_seed_above"),
        optimum: Math.round(mg.seed.optimum_kg_ha), factor: mg.seed.factor,
      }));
    return out;
  })();
  const today = new Date().toISOString().slice(0, 10);
  const hist = y.history;
  const dev = hist?.available && hist.median_t_ha ? Math.round((y.expected_t_ha / hist.median_t_ha - 1) * 100) : null;
  const daysLeft = Math.round((new Date(pl.season.harvest) - new Date(today)) / 864e5);
  const mx = (st) => Math.max(st.p_water, st.p_heat, st.p_frost);
  const kind = (st) => (st.p_frost >= st.p_heat && st.p_frost >= st.p_water ? "frost" : st.p_heat >= st.p_water ? "heat" : "water");

  return (
    <div className="stack" style={{ gap: 24 }}>
      <Note tone="" icon={FlaskConical}><b>{t("advisory_estimate")}</b> · {t("engine_line")} · {t("baseline")} {seasonLabel()}</Note>
      {warningNotes.map((w, i) => <Note key={i} tone="">{w}</Note>)}

      <div className="grid g4">
        <Kpi label={t("exp_yield")} icon={TrendingUp} value={num(y.expected_t_ha, 2)} unit={t("t_ha")}
          sub={avg.yield_lo != null ? <span>{t("likely_range")}: <Ltr>{num(avg.yield_lo, 2)}–{num(avg.yield_hi, 2)}</Ltr> {t("t_ha")}</span> : null}><Integrity kind="est" /></Kpi>
        <Kpi label={t("land_total")} icon={Package} value={num(y.expected_t_ha * farm.area_ha, 1)} unit={t("ton")}
          sub={<span>{t("land_basis")}: {num(farm.area_ha, 2)} {t("ha")}{dev != null && <> · {t("vs_gov")}: <b>{dev > 0 ? "+" : ""}{dev}%</b></>}</span>} />
        <Kpi label={t("harvest_on")} icon={CalendarCheck} value={date(pl.season.harvest, { day: "numeric", month: "short" })} unit={new Date(pl.season.harvest).getFullYear()}
          sub={daysLeft > 0 ? `${daysLeft} ${t("days_remaining")}` : t("season_done")} />
        <Kpi label={t("water_need")} icon={Droplets} value={pl.irrigation.required ? num(pl.irrigation.mean_mm, 0) : t("none_label")} unit={pl.irrigation.required ? t("mm") : ""}
          sub={<span>{pl.irrigation.required ? <><Ltr>{num(pl.irrigation.mean_mm * 10, 0)}</Ltr> {t("m3")}/{t("ha")} · </> : null}{t("rain_credit")}: {num(avg.season_rain_mm, 0)} {t("mm")}</span>} />
      </div>

      {hist?.available && (
        <div className="inset row" style={{ gap: 12 }}><Gauge size={18} color="var(--primary)" /><div style={{ flex: 1 }}>
          <b>{t("hist_avg", { gov: gov(farm.governorate) })}: <Ltr>{num(hist.median_t_ha, 2)}</Ltr> {t("t_ha")}</b><div className="cap">{t("hist_note")}</div></div>
          <span className="chip exp mono">{t("baseline_tag")}: {pl.inputs.irrigated ? t("irrigated_short") : t("rainfed_short")}</span></div>)}

      <Card title={t("phen_title")} badge={null}>
        <div className="stages">{pl.season.stages.map((st, i) => {
          const done = today > st.end, cur = today >= st.start && today <= st.end, rk = pl.stage_risk[st.stage];
          return (
            <div key={st.stage} className={`stg ${cur ? "cur" : !done && st.sensitive ? "crit" : !done && !cur && today < st.start && false ? "pend" : ""}`}>
              <div className="row between"><span className="chip line">{done ? <CheckCircle2 size={13} /> : i + 1}</span>
                {cur ? <span className="chip ok">{t("current")}</span> : done ? <span className="chip exp">{t("completed")}</span> : st.sensitive ? <span className="chip est"><AlertTriangle size={12} />{t("critical")}</span> : <span className="chip exp">{t("pending")}</span>}</div>
              <b className="h-sm">{t(`stage_${st.stage}`)}</b>
              <div className="inset" style={{ background: "rgba(255,255,255,.7)" }}>
                <div className="kv"><span>{t("window")}</span><b>{date(st.start)} – {date(st.end)}</b></div>
                {rk && <div className="kv"><span>{t("risk_profile")}</span><b>{t(`risk_${mx(rk) >= 0.5 ? "high" : mx(rk) >= 0.2 ? "medium" : "low"}`)}{mx(rk) >= 0.2 ? ` · ${t(kind(rk))}` : ""}</b></div>}
              </div>
            </div>);
        })}</div>
      </Card>

      <div className="grid g-main">
        <Card title={t("advice")} badge={<Integrity kind="est" />}>
          <div className="stack" style={{ gap: 12 }}>{data.advice.map((a, i) => {
            const [tone, I, tag] = ADV[a.code] || ["green", Leaf, "tag_info"];
            return <div key={i} className="adv"><div className={`ic ${tone}`}><I size={18} /></div>
              <div style={{ flex: 1 }}><div className="row between"><span className="lbl-sm">{t(tag)}</span><span className={`chip ${a.level === "critical" ? "dng" : a.level === "important" ? "est" : "exp"}`}>{t(`lvl_${a.level}`)}</span></div>
                <div style={{ marginTop: 4 }}>{adviceText(t, date, a, lang)}</div></div></div>;
          })}</div>
        </Card>
        <Card title={t("canopy_title")} badge={<Integrity kind="exp">{t("optional")}</Integrity>}>
          {sat ? <div className="stack" style={{ gap: 12 }}><div className="row between"><span className="mut">NDVI</span><b className="h-lg mono">{sat.ndvi.toFixed(2)}</b></div>
            <div className="gauge"><i style={{ insetInlineStart: `${Math.max(0, Math.min(1, sat.ndvi)) * 100}%` }} /></div>
            <p className="cap">{t("last_pass")}: {date(sat.date)} · {sat.source}</p></div>
            : <p className="mut">{t("canopy_none")}</p>}
        </Card>
      </div>

      <Card title={t("scen_title")} badge={<Chip tone="info">{data.plan.basis.n_analog_years} {t("analog_years")}</Chip>}
        actions={<div className="seg row" style={{ width: "auto" }}>{["dry", "average", "wet"].map((k) => <button key={k} className={sc === k ? "on" : ""} onClick={() => setSc(k)}>{t(`sc_${k}`)}</button>)}</div>}>
        <p className="mut" style={{ marginBottom: 16 }}>{t("scen_sub")}</p>
        <div className="grid g-main"><ClimateChart cal={s.calendar} />
          <div className="inset stack" style={{ gap: 12 }}><b className="h-sm">{t("scen_outcomes")}</b>
            <div className="row between"><span className="mut">{t("season_rain")}</span><b className="mono">{num(s.season_rain_mm, 0)} {t("mm")}</b></div>
            <div className="row between"><span className="mut">{t("season_gives")}</span><b className="mono">{num(s.yield_t_ha, 2)} {t("t_ha")}</b></div>
            <div className="row between"><span className="mut">{t("suppl_irr")}</span><b className="mono">{pl.irrigation.required ? `${num(s.irrigation_total_mm, 0)} ${t("mm")}` : "—"}</b></div></div></div>
        <Note tone="info" icon={Cloud}>{t("weather_note")}</Note>
        {pl.irrigation.required && s.irrigation_events.length > 0 && (
          <div style={{ marginTop: 16 }}><b className="h-sm">{t("irrigation")}</b><div className="scroll"><table className="tbl"><thead><tr><th>{t("irr_date")}</th><th>{t("irr_amount")}</th></tr></thead><tbody>
            {s.irrigation_events.map((e) => <tr key={e.day}><td>{date(e.day, { day: "numeric", month: "short" })}</td><td className="mono">{num(e.mm, 0)}</td></tr>)}</tbody></table></div><p className="cap">{t("irr_note")}</p></div>)}
      </Card>

      <Card title={t("risk_matrix")} flat>
        <div className="scroll"><table className="tbl"><thead><tr><th>{t("growth_stage")}</th><th>{t("timeline")}</th><th>{t("water")}</th><th>{t("heat")}</th><th>{t("frost")}</th></tr></thead><tbody>
          {pl.season.stages.map((st) => { const rk = pl.stage_risk[st.stage]; return (
            <tr key={st.stage}><td><b>{t(`stage_${st.stage}`)}</b>{st.sensitive && <span className="chip est" style={{ marginInlineStart: 8 }}>{t("critical")}</span>}</td><td className="cap">{date(st.start)} – {date(st.end)}</td>
              {["p_water", "p_heat", "p_frost"].map((k) => { const l = rk[k] >= 0.5 ? "high" : rk[k] >= 0.2 ? "medium" : "low"; return <td key={k}><span className={`riskc ${l}`}>{l !== "low" && "▲ "}{t(`risk_${l}`)}</span></td>; })}</tr>); })}</tbody></table></div>
        <p className="cap" style={{ padding: "8px 16px" }}>{t("risk_basis")}</p>
      </Card>

      {hist?.available && <Card title={t("history")} badge={<Chip tone="exp">{t("moa_source")}</Chip>}><HistoryChart history={hist} expected={y.expected_t_ha} /><p className="cap">{t("history_note")}</p></Card>}

      {expert && (
        <Accordion title={t("expert_title")} sub={t("expert_sub")} defaultOpen>
          <div className="cellx"><span className="lbl-sm">{t("weather_basis")}</span><b>{t("weather_openmeteo_archive")}</b><span>{pl.basis.n_analog_years} {t("analog_years")}{pl.basis.analog_range ? ` (${pl.basis.analog_range[0]}–${pl.basis.analog_range[1]})` : ""}</span></div>
          <div className="cellx"><span className="lbl-sm">{t("engine")}</span><b>{t("engine_name")}</b><span className="mono">{pl.basis.model_version}</span><span>{pl.basis.interval_source ? `${t("interval_line")}: ${t(`interval_${pl.basis.interval_kind}`)}, ${t("coverage")} ${Math.round((pl.basis.interval_coverage || 0) * 100)}% (n=${pl.basis.interval_n})` : t("no_interval")}</span></div>
          <div className="cellx"><span className="lbl-sm">{t("crop_params")} <span className="chip est">{t("draft")}</span></span>
            <span className="mono">Ky {pl.crop_params.ky} · Kc {pl.crop_params.kc.ini}/{pl.crop_params.kc.mid}/{pl.crop_params.kc.end}</span>
            <span className="mono">Tmax ≥ {pl.crop_params.heat_c}°C · Tmin ≤ {pl.crop_params.frost_c}°C</span><span className="mono">{Object.values(pl.crop_params.stage_days).join(" / ")} {t("days")}</span></div>
          <div className="cellx"><span className="lbl-sm">{t("evidence_cal")}</span>{Object.entries(data.blocks).slice(0, 1).map(([k, b]) => <span key={k}>{b.sources.join(" · ")}</span>)}
            <ul style={{ margin: 0, paddingInlineStart: 18 }}>{Object.values(data.blocks)[0]?.limitations.slice(0, 4).map((l, i) => <li key={i}>{l}</li>)}</ul></div>
        </Accordion>)}
      <span hidden>{lang}{Waves.name}{Wind.name}</span>
    </div>
  );
}
