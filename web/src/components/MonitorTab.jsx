import { useState } from "react";
import { Droplets, FlaskConical, Radio, RefreshCw, Satellite, Save, Snowflake, Thermometer, Tractor, Waves, Wheat } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { iso, moistureStatus, useAsync } from "../hooks.js";
import { Card, Field, Integrity, Ltr, Note } from "./ui.jsx";

const Exp = () => <Integrity kind="exp" />;

export default function MonitorTab({ farm, sum, onRefresh }) {
  const { t, num, date } = useI18n();
  const season = sum?.season;
  const [irr, setIrr] = useState({ day: iso(new Date()), mm: "" });
  const [hv, setHv] = useState("");
  const [key, setKey] = useState("");
  const [rows, setRows] = useState(null);
  const [msg, setMsg] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [refreshingSatellite, setRefreshingSatellite] = useState(false);
  const regional = useAsync(() => (farm.governorate ? api.regional([farm.governorate]) : Promise.resolve(null)), [farm.id]);
  const models = useAsync(() => api.models(), []);
  const run = async (fn) => { setMsg(null); try { await fn(); setMsg({ tone: "ok", text: t("logged") }); } catch (e) { setMsg({ tone: "dng", text: e.message }); } };
  const analyzeStoredData = async () => {
    setAnalyzing(true);
    const kinds = ["suitability", "stress", "irrigation", "yield", "validation"];
    const results = await Promise.all(kinds.map(async (kind) => {
      try {
        return [kind, { data: await api.analysis(farm.id, kind) }];
      } catch (error) {
        return [kind, { error }];
      }
    }));
    setAnalysis(Object.fromEntries(results));
    setAnalyzing(false);
  };
  const refreshSatellite = async () => {
    setRefreshingSatellite(true);
    setMsg(null);
    try {
      const result = await api.refreshSatellite(farm.id);
      onRefresh?.();
      setMsg({ tone: "ok", text: t("satellite_refresh_done", { count: result.rows }) });
    } catch (error) {
      setMsg({ tone: "dng", text: error.message });
    } finally {
      setRefreshingSatellite(false);
    }
  };
  const sat = sum?.satellite, sen = sum?.sensor;
  const ms = sen ? moistureStatus(sen.soil_moisture, sum.soil_fc, sum.soil_wp) : null;
  const fc = regional.data?.governorates?.[farm.governorate]?.forecast;
  const yst = models.data?.models?.yield_field;
  const m3 = irr.mm ? Math.round(+irr.mm * 10 * farm.area_ha) : 0;
  const analysisLabels = { suitability: "analysis_suitability", stress: "analysis_stress", irrigation: "analysis_irrigation", yield: "analysis_yield", validation: "analysis_validation" };

  return (
    <div className="stack" style={{ gap: 24 }}>
      <Note tone="" icon={FlaskConical}><b>{t("mon_notice_title")}</b> <Integrity kind="exp" /> {t("mon_notice")}</Note>
      {msg && <Note tone={msg.tone}>{msg.text}</Note>}

      <section className="stack"><h2 className="h-lg">{t("record_ops")}</h2>
        <div className="grid g2">
          <Card title={t("log_irrig")}>
            <div className="grid g2"><Field label={t("irr_date_l")}><input className="in" type="date" value={irr.day} onChange={(e) => setIrr({ ...irr, day: e.target.value })} /></Field>
              <Field label={t("amount_mm")}><input className="in" type="number" min="1" step="0.5" value={irr.mm} onChange={(e) => setIrr({ ...irr, mm: e.target.value })} /></Field></div>
            {m3 > 0 && <div className="inset" style={{ margin: "12px 0" }}><Droplets size={14} /> {t("equiv_volume")}: <b><Ltr>{m3.toLocaleString()}</Ltr> {t("m3")}</b> / {num(farm.area_ha, 1)} {t("ha")}</div>}
            <button className="btn" style={{ marginTop: 8 }} disabled={!irr.mm} onClick={() => run(() => api.logIrrigation(farm.id, { day: irr.day, mm: +irr.mm }))}><Save size={16} />{t("save_irrig")}</button>
          </Card>
          <Card title={t("record_harvest")} badge={<span className="chip gold">{t("ground_truth")}</span>}>
            {season?.status === "active" ? (<>
              <Note tone="" icon={Tractor}>{t("harvest_note")}</Note>
              <div style={{ margin: "12px 0" }}><Field label={t("actual_yield")}><input className="in" type="number" step="0.01" min="0.01" placeholder="4.85" value={hv} onChange={(e) => setHv(e.target.value)} /></Field></div>
              <button className="btn gold" disabled={!hv} onClick={() => run(() => api.harvest(farm.id, season.id, { actual_t_ha: +hv }))}><Wheat size={16} />{t("confirm_harvest")}</button></>)
              : <p className="mut">{t("harvest_when_active")}</p>}
          </Card>
        </div>
      </section>

      <Card title={t("phase2_analyze")} badge={<Exp />}>
        <p className="mut" style={{ marginBottom: 12 }}>{t("phase2_analysis_note")}</p>
        <button className="btn" disabled={analyzing} onClick={analyzeStoredData}>
          <FlaskConical size={16} />{analyzing ? t("analyzing") : t("analyze_stored_data")}
        </button>
        {analysis && <div className="grid g2" style={{ marginTop: 16 }}>
          {Object.entries(analysis).map(([kind, result]) => (
            <Card key={kind} title={t(analysisLabels[kind])} className="inset">
              {result.error ? <Note tone="dng">{t("analysis_error")}: {result.error.message}</Note> : <>
                <p>{result.data.available === false ? t("analysis_unavailable") : t("analysis_available")}</p>
                {(result.data.action || result.data.reason) && <p className="cap" style={{ marginTop: 8 }}>{result.data.action || result.data.reason}</p>}
                {result.data.data_as_of && <p className="cap" style={{ marginTop: 8 }}>{t("analysis_as_of")}: {result.data.data_as_of}</p>}
                {result.data.model_version && <p className="cap mono" style={{ marginTop: 4 }}>{t("analysis_version")}: {result.data.model_version}</p>}
                {Array.isArray(result.data.sources) && result.data.sources.length > 0 && <p className="cap" style={{ marginTop: 8 }}>{t("analysis_sources")}: {result.data.sources.join(", ")}</p>}
                {Array.isArray(result.data.limitations) && result.data.limitations.length > 0 && <ul className="cap" style={{ marginTop: 8 }}>{result.data.limitations.map((limitation, i) => <li key={i}>{limitation}</li>)}</ul>}
              </>}
            </Card>
          ))}
        </div>}
      </Card>

      <Card title={t("sensors")} badge={<Exp />} actions={<div className="row"><input className="in" type="password" style={{ width: 200, height: 36 }} placeholder={t("device_key")} value={key} onChange={(e) => setKey(e.target.value)} />
        <button className="btn sm" disabled={!key} onClick={() => run(async () => setRows(await api.sensors(farm.id, key)))}><RefreshCw size={14} />{t("refresh")}</button></div>}>
        <p className="mut" style={{ marginBottom: 16 }}>{t("sensors_sub")}</p>
        {sen ? (
          <div className="grid g4" style={{ marginBottom: 16 }}>
            <div className="inset"><div className="lbl-sm">{t("soil_moisture")}</div><div className="h-lg">{num(sen.soil_moisture * 100, 1)}%</div>{ms && <span className={`riskc ${ms === "ok" ? "low" : "medium"}`}>{t(`ms_${ms}`)}</span>}
              {sum.soil_fc && <div className="cap" style={{ marginTop: 6 }}>FC {Math.round(sum.soil_fc * 100)}% · WP {Math.round(sum.soil_wp * 100)}% <Integrity kind="est">{t("int_estimated")}</Integrity></div>}</div>
            <div className="inset"><div className="lbl-sm">{t("air_temp")}</div><div className="h-lg">{sen.air_temp_c != null ? `${num(sen.air_temp_c, 1)}°C` : "—"}</div></div>
            <div className="inset"><div className="lbl-sm">{t("humidity")}</div><div className="h-lg">{sen.humidity_pct != null ? `${num(sen.humidity_pct, 0)}%` : "—"}</div></div>
            <div className="inset"><div className="lbl-sm">{t("last_reading")}</div><div className="h-sm">{date(sen.ts, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</div><Integrity kind="obs" /></div>
          </div>) : <p className="mut">{t("no_sensor_yet")}</p>}
        {rows && (rows.length === 0 ? <p className="mut">{t("no_readings")}</p> : <div className="scroll"><table className="tbl"><thead><tr><th>{t("date")}</th><th>{t("soil_moisture")}</th><th>{t("air_temp")}</th></tr></thead><tbody>
          {rows.map((r, i) => <tr key={i}><td className="mono">{date(r.ts, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td><td className="mono">{r.soil_moisture != null ? num(r.soil_moisture * 100, 1) + "%" : "—"}</td><td className="mono">{r.air_temp_c != null ? num(r.air_temp_c, 1) : "—"}</td></tr>)}</tbody></table></div>)}
      </Card>

      <section className="stack"><div className="row between"><div className="row"><h2 className="h-lg">{t("sat_tools")}</h2><Exp /></div>
        <button className="btn sec sm" disabled={refreshingSatellite} onClick={refreshSatellite}>
          <RefreshCw size={14} />{refreshingSatellite ? t("satellite_refreshing") : t("refresh_satellite")}
        </button></div>
        <div className="grid g2">
          <Card title="NDVI" badge={<Satellite size={18} color="var(--primary)" />}>
            {sat ? <><div className="row between"><span className="h-xl mono">{sat.ndvi.toFixed(2)}</span><Integrity kind="obs" /></div><div className="gauge" style={{ margin: "12px 0" }}><i style={{ insetInlineStart: `${Math.max(0, Math.min(1, sat.ndvi)) * 100}%` }} /></div>
              <p className="cap">{t("last_pass")}: {date(sat.date)} · {sat.source}</p></> : <p className="mut">{t("no_scene_yet")}</p>}
          </Card>
          <Card title={t("ndmi_title")} badge={<Waves size={18} color="var(--water)" />}>
            {sat?.ndmi != null ? <><div className="row between"><span className="h-xl mono">{sat.ndmi.toFixed(2)}</span><Integrity kind="obs" /></div><p className="cap" style={{ marginTop: 12 }}>{t("last_pass")}: {date(sat.date)} · {t("ndmi_not_soil_moisture")}</p></> : <p className="mut">{t("no_scene_yet")}</p>}
          </Card>
          <Card title={t("yield_model_status")} badge={<Wheat size={18} color="var(--gold)" />}>
            <p className="mut">{t("yield_model_note", { state: t(`state_${yst?.state || "unavailable"}`) })}</p>
            {yst?.artifact?.reason && <p className="cap" style={{ marginTop: 8 }}>{yst.artifact.reason}</p>}
          </Card>
          <Card title={t("frost_card")} badge={<Thermometer size={18} color="var(--warning)" />}>
            {fc ? <><div className="row between"><span className="h-xl mono">{num(fc.tmin_min_7d, 1)}°C</span><Integrity kind="est">{t("int_forecast")}</Integrity></div>
              <p style={{ marginTop: 12 }}>{fc.tmin_min_7d <= 0 ? <><Snowflake size={14} /> {t("frost_possible")}</> : t("no_frost_fc")}</p></> : <p className="mut">{t("fc_unavailable")}</p>}
          </Card>
        </div>
      </section>
      <Note tone="info" icon={Radio}><b>{t("integrity_notice")}</b> {t("integrity_text")}</Note>
    </div>
  );
}
