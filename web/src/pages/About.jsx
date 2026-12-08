import { useState } from "react";
import { CheckCircle2, Cloud, Database, Download } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { useAsync } from "../hooks.js";
import { Card, Chip, ErrorBox, Loading, Note } from "../components/ui.jsx";
import { SetupCard } from "../components/PlanTab.jsx";

const BASIS = { real: "ok", physics: "info", rules: "exp", ml: "gold" };
const STATE_TONE = { rule_based: "exp", collecting_data: "est", unavailable: "dng", experimental_model: "gold", evaluated_model: "ok" };

function grade(wape) { return wape <= 0.25 ? "rel_moderate" : wape <= 0.4 ? "rel_low_mod" : "rel_low"; }

function Reliability({ rep }) {
  const { t, num, crop } = useI18n();
  const [c, setC] = useState("wheat");
  const rows = rep.results.filter((r) => r.crop === c && r.available);
  return (
    <Card title={t("rel_title")} badge={<Chip tone="exp">{t("moa_source")}</Chip>} actions={<div className="seg row" style={{ width: "auto" }}>{["wheat", "barley", "maize", "cotton"].map((k) => <button key={k} className={c === k ? "on" : ""} onClick={() => setC(k)}>{crop(k)}</button>)}</div>}>
      <p className="mut" style={{ marginBottom: 16 }}>{t("rel_sub")}</p>
      <div className="stack" style={{ gap: 20 }}>{rows.map((r) => {
        const b = r.loyo.gov_median, sel = r.loyo[r.selected];
        return (
          <div key={r.regime} className="inset stack" style={{ gap: 12 }}>
            <div className="row between"><b className="h-md">{crop(r.crop)} — {t(r.regime === "rainfed" ? "rainfed_short" : "irrigated_short")}</b>
              <span className={`chip ${grade(sel.wape) === "rel_low" ? "dng" : "est"}`}>{t("reliability")}: {t(grade(sel.wape))}</span></div>
            <div className="grid g4">
              <div><div className="lbl-sm">{t("records")}</div><b className="h-md">{r.n}</b><div className="cap">{r.governorates} {t("govs")} · {r.years.length} {t("years_n")}</div></div>
              <div><div className="lbl-sm">{t("typical_yield")}</div><b className="h-md">{num(r.mean_t_ha, 2)} {t("t_ha")}</b></div>
              <div><div className="lbl-sm">{t("typical_error")}</div><b className="h-md">±{num(sel.mae_t_ha, 2)} {t("t_ha")}</b><div className="cap">{Math.round(sel.wape * 100)}% {t("of_yield")}</div></div>
              <div><div className="lbl-sm">{t("range80")}</div><b className="h-md">{r.interval ? `${Math.round(r.interval.crossfit_coverage * 100)}%` : "—"}</b><div className="cap">{t("range80_sub")}</div></div>
            </div>
            <div className="scroll"><table className="tbl"><thead><tr><th>{t("candidate")}</th><th>{t("mae_loyo")}</th><th>R²</th><th>{t("dir_acc")}</th><th>{t("mae_logo")}</th><th /></tr></thead><tbody>
              {Object.entries(r.loyo).sort((x, y) => x[1].mae_t_ha - y[1].mae_t_ha).map(([k, v]) => (
                <tr key={k}><td className="mono">{k === "gov_median" ? t("baseline_name") : k}</td><td className="mono">{num(v.mae_t_ha, 3)}</td><td className="mono">{v.r2 != null ? num(v.r2, 2) : "—"}</td>
                  <td className="mono">{v.direction_accuracy != null ? `${Math.round(v.direction_accuracy * 100)}%` : "—"}</td><td className="mono">{r.logo[k] ? num(r.logo[k].mae_t_ha, 3) : "—"}</td>
                  <td>{k === r.selected ? <span className="chip ok"><CheckCircle2 size={12} />{t("chosen")}</span> : k === r.best_candidate && k !== "gov_median" ? <span className="chip exp">{t("not_robust")}</span> : null}</td></tr>))}</tbody></table></div>
            <p className="cap">{r.selected === "gov_median" ? t("verdict_baseline") : t("verdict_model")} {b.n} {t("test_cases")}.</p>
          </div>);
      })}</div>
      <div style={{ marginTop: 16 }}><Note tone="info">{t("rel_how_to_read")}</Note></div>
    </Card>
  );
}

export default function About() {
  const { t, lang, gov, num } = useI18n();
  const cawaLabel = (k) => {
    if (!k) return "—";
    const key = `cawa_${k.replaceAll("-", "_")}`;
    const label = t(key);
    return label === key ? k : label;
  };
  const countryLabel = (c) => (c && c.toLowerCase() !== "tajikistan" ? c : t("tajikistan"));
  const scope = useAsync(() => api.scope(), []);
  const rep = useAsync(() => api.yieldReport(), []);
  const data = useAsync(() => api.dataStatus(), []);
  const [anomaly, setAnomaly] = useState({ governorate: "hama", day: "", tmax_c: "", tmin_c: "", rain_mm: "", et0_mm: "" });
  const [anomalyResult, setAnomalyResult] = useState(null);
  const [moistureResult, setMoistureResult] = useState(null);
  const [cawaResult, setCawaResult] = useState(null);
  const [running, setRunning] = useState("");
  const runAnomaly = async () => {
    setRunning("anomaly");
    try {
      setAnomalyResult(await api.anomaly({
        governorate: anomaly.governorate, day: anomaly.day,
        tmax_c: Number(anomaly.tmax_c), tmin_c: Number(anomaly.tmin_c),
        rain_mm: Number(anomaly.rain_mm), et0_mm: Number(anomaly.et0_mm),
      }));
    } catch (error) { setAnomalyResult({ state: "unavailable", limitation: error.message }); }
    setRunning("");
  };
  const runMoisture = async () => {
    setRunning("moisture");
    try { setMoistureResult(await api.regionalMoisture({ horizon: 3, governorate: "hama", features: {} })); }
    catch (error) { setMoistureResult({ state: "unavailable", limitation: error.message }); }
    setRunning("");
  };
  const runCawa = async () => {
    setRunning("cawa");
    try { setCawaResult(await api.cawa({})); }
    catch (error) { setCawaResult({ state: "unavailable", limitation: error.message }); }
    setRunning("");
  };
  const L = (o, k) => o[`${k}_${lang}`];
  if (scope.loading || rep.loading) return <Loading />;
  if (scope.error || rep.error) return <ErrorBox error={scope.error || rep.error} />;
  const models = scope.data.models;
  return (
    <>
      <div className="col" style={{ gap: 4 }}><h1 className="h-xl">{t("about_title")}</h1><p className="mut">{t("about_intro")}</p></div>

      <Card title={t("what_basis")} flat><div className="scroll"><table className="tbl"><tbody>
        {scope.data.components.map((c) => (
          <tr key={c.key}><td style={{ width: "28%" }}><b>{L(c, "name")}</b></td>
            <td style={{ width: "22%" }}><span className={`chip ${BASIS[c.basis]}`}>{t(`basis_${c.basis}`)}</span>{c.state && <span className={`chip ${STATE_TONE[c.state]}`} style={{ marginInlineStart: 6 }}>{t(`state_${c.state}`)}</span>}</td>
            <td className="cap">{L(c, "note")}</td></tr>))}</tbody></table></div></Card>

      <Reliability rep={rep.data} />

      <Card title={t("models_title")}>
        <div className="grid g2">{[["yield_field", "needs_yield_field"], ["yield_admin", "needs_yield_admin"], ["crop_classification", "needs_crop"], ["stress", "needs_stress"], ["stress_proxy", "needs_stress_proxy"], ["soil_moisture_field", "needs_moisture_field"], ["soil_moisture_regional", "needs_moisture"], ["environmental_anomaly", "needs_anomaly"]].map(([k, n]) => {
          const m = models[k];
          const cawa = m.external_candidates?.cawa;
          return <div key={k} className="inset stack" style={{ gap: 8 }}><div className="row between"><b>{t(`model_${k}`)}</b><span className={`chip ${STATE_TONE[m.state]}`}>{t(`state_${m.state}`)}</span></div>
            <p className="cap">{t(n)}</p>
            {m.artifact && <p className="cap mono">{m.artifact.version || t("state_unavailable")} · n_real={m.artifact.n_real} · {m.artifact.inference_enabled ? t("inference_enabled") : t("inference_disabled")}</p>}
            {cawa && <p className="cap">{t("cawa_candidate_note", { samples: num(cawa.samples || 0), f1: cawa.macro_f1?.random_forest == null ? "—" : num(cawa.macro_f1.random_forest, 3) })}</p>}
            {m.coverage && m.coverage.n > 0 && <p className="cap mono">n={m.coverage.n} · {m.coverage.governorates} {t("govs")}</p>}</div>;
        })}</div>
        <div style={{ marginTop: 16 }}><Note tone="info">{t("no_simulator_note")}</Note></div>
      </Card>

      <Card title={t("ml_experiments_title")} badge={<Chip tone="exp">{t("exp_short")}</Chip>}>
        <div className="grid g2">
          <div className="inset stack" style={{ gap: 10 }}>
            <b>{t("ml_anomaly_title")}</b>
            <p className="cap">{t("ml_anomaly_hint")}</p>
            <div className="grid g2">
              <select className="sel" value={anomaly.governorate} onChange={(e) => setAnomaly({ ...anomaly, governorate: e.target.value })}>
                {["hama", "aleppo", "tartus", "hasakah", "suwayda"].map((g) => <option key={g} value={g}>{gov(g)}</option>)}
              </select>
              <input className="in" type="date" value={anomaly.day} onChange={(e) => setAnomaly({ ...anomaly, day: e.target.value })} />
              {["tmax_c", "tmin_c", "rain_mm", "et0_mm"].map((k) => <input key={k} className="in" type="number" step="0.1" placeholder={t(`ml_${k}`)} value={anomaly[k]} onChange={(e) => setAnomaly({ ...anomaly, [k]: e.target.value })} />)}
            </div>
            <button className="btn sec sm" disabled={running === "anomaly" || !anomaly.day || ["tmax_c", "tmin_c", "rain_mm", "et0_mm"].some((k) => anomaly[k] === "")} onClick={runAnomaly}>{t("run_experiment")}</button>
            {anomalyResult && <div className="inset">
              {anomalyResult.prediction ? <><b>{t("ml_anomaly_score")}: {anomalyResult.prediction.anomaly_score.toFixed(4)}</b><p className="cap">{t("ml_threshold")}: {anomalyResult.prediction.threshold.toFixed(4)} · {anomalyResult.prediction.detected_unusual_condition ? t("ml_unusual") : t("ml_not_unusual")}</p></>
                : <p className="cap">{anomalyResult.limitation || anomalyResult.reason}</p>}
              {anomalyResult.limitation && <p className="cap">{anomalyResult.limitation}</p>}
            </div>}
          </div>

          <div className="inset stack" style={{ gap: 10 }}>
            <b>{t("ml_moisture_title")}</b>
            <p className="cap">{t("ml_moisture_hint")}</p>
            <button className="btn sec sm" disabled={running === "moisture"} onClick={runMoisture}>{t("inspect_real_input")}</button>
            {moistureResult && <div className="inset">
              {moistureResult.prediction ? <><b>{t("ml_moisture_estimate")}: {moistureResult.prediction.estimate.toFixed(5)} {t("m3")}/{t("m3")}</b><p className="cap">{moistureResult.prediction.input_source}</p></> : <p className="cap">{moistureResult.limitation}</p>}
            </div>}
          </div>

          <div className="inset stack" style={{ gap: 10 }}>
            <b>{t("ml_cawa_title")}</b>
            <p className="cap">{t("ml_cawa_hint")}</p>
            <button className="btn sec sm" disabled={running === "cawa"} onClick={runCawa}>{t("run_real_tajik_sample")}</button>
            {cawaResult && <div className="inset">
              {cawaResult.prediction?.class ? <><b>{t("ml_prediction")}: {cawaLabel(cawaResult.prediction.class)}</b><p className="cap">{t("ml_reference")}: {cawaLabel(cawaResult.prediction.sample?.reference_class)} · {countryLabel(cawaResult.prediction.sample?.country)}</p></> : <p className="cap">{cawaResult.limitation}</p>}
            </div>}
          </div>
        </div>
      </Card>

      <Card title={t("data_setup")} badge={<Database size={18} color="var(--primary)" />}>
        <p className="mut" style={{ marginBottom: 12 }}>{t("data_setup_sub")}</p>
        {data.data && <div className="row" style={{ marginBottom: 16 }}>{Object.entries(data.data.weather).map(([g, ok]) => <span key={g} className={`chip ${ok ? "ok" : "exp"}`}>{ok ? <CheckCircle2 size={12} /> : <Cloud size={12} />}{gov(g)}</span>)}</div>}
        {data.data && Object.values(data.data.weather).some((v) => !v) && <SetupCard onDone={data.reload} />}
        {data.data && Object.values(data.data.weather).every(Boolean) && <Note tone="ok" icon={Download}>{t("archive_ready")}</Note>}
      </Card>
    </>
  );
}
