import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, CheckCircle2, Copy, Crosshair, Navigation, PenTool, Satellite, Sparkles, Trash2, Undo2, Upload, MapPinned } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { go } from "../App.jsx";
import { defaultPlanting, useAsync } from "../hooks.js";
import { Card, ErrorBox, Field, Integrity, Loading, Ltr, Note } from "../components/ui.jsx";
import MapPicker, { flatRing } from "../components/MapPicker.jsx";

const dms = (v, pos, neg) => `${Math.abs(v).toFixed(5)}° ${v >= 0 ? pos : neg}`;
const fit = (x) => (x >= 0.7 ? "fit_high" : x >= 0.45 ? "fit_mid" : "fit_low");

function BoundaryStep({ value, onChange, onNext }) {
  const { t, num, lang } = useI18n();
  const [mode, setMode] = useState("draw");
  const [verts, setVerts] = useState([]);
  const [closed, setClosed] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);

  const validate = (v) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      setErr("");
      try { onChange(await api.parseBoundary({ mode: "manual", text: JSON.stringify(v) })); } catch (e) { onChange(null); setErr(e.message); }
    }, 250);
  };
  const adopt = (res) => {
    onChange(res);
    if (res.geometry.type === "Polygon") { setVerts(res.geometry.coordinates[0].slice(0, -1)); setClosed(true); }
  };
  const readFile = async () => {
    setBusy(true); setErr("");
    try { adopt(await api.parseBoundary({ mode: "file", filename: file.name, text: await file.text() })); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const readManual = async () => {
    setBusy(true); setErr("");
    try { adopt(await api.parseBoundary({ mode: "manual", text })); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const clear = () => { setVerts([]); setClosed(false); onChange(null); setErr(""); };
  const undo = () => { if (closed) { setClosed(false); onChange(null); } else setVerts((a) => a.slice(0, -1)); };
  const move = (i, p) => { const n = verts.map((v, j) => (j === i ? p : v)); setVerts(n); if (closed) validate(n); };
  const close = () => { setClosed(true); validate(verts); };

  const center = useMemo(() => {
    const pts = value?.geometry ? flatRing(value.geometry) : verts;
    if (!pts.length) return null;
    return [pts.reduce((a, p) => a + p[1], 0) / pts.length, pts.reduce((a, p) => a + p[0], 0) / pts.length];
  }, [verts, value]);
  const ro = value && value.geometry.type !== "Polygon";

  return (
    <div className="split">
      <div className="stack">
        <div className="mapbox tall">
          <MapPicker vertices={ro ? [] : verts} geometry={ro ? value.geometry : undefined} onAdd={!closed && !ro ? (v) => setVerts((a) => [...a, v]) : undefined} onMove={!ro ? move : undefined} />
          {center && <div className="float tl row" style={{ flexWrap: "nowrap", gap: 10 }}><Navigation size={16} color="var(--primary)" />
            <span><span className="lbl-sm" style={{ display: "block" }}>{t("center_coord")}</span><Ltr mono>{dms(center[0], "N", "S")}, {dms(center[1], "E", "W")}</Ltr></span>
            <button className="btn sec sm" aria-label={t("copy_coord")} onClick={() => navigator.clipboard?.writeText(`${center[0].toFixed(6)}, ${center[1].toFixed(6)}`)}><Copy size={14} /></button></div>}
          <div className="float bl">
            <button className="btn sec sm" onClick={undo} disabled={!verts.length}><Undo2 size={15} />{t("undo")}</button>
            <button className="btn danger sm" onClick={clear} disabled={!verts.length && !value}><Trash2 size={15} />{t("clear")}</button>
            <button className="btn sm" onClick={close} disabled={verts.length < 3 || closed}><PenTool size={15} />{t("close_boundary")}</button>
          </div>
          <div className="float br row" style={{ gap: 8 }}><span className={`dot`} style={{ background: verts.length >= 3 ? "var(--success)" : "var(--warning)", margin: 0 }} /><b>{ro ? "—" : verts.length}</b><span className="cap">{t("points")}</span></div>
        </div>
        <Note tone="info" icon={Crosshair}><b>{t("tip_title")}</b> {t("tip_text")}</Note>
      </div>

      <div className="stack">
        <Card>
          <div className="lbl-sm" style={{ marginBottom: 4 }}>{t("method")}</div>
          <h2 className="h-md" style={{ marginBottom: 12 }}>{t("geom_source")}</h2>
          <div className="seg">{[["draw", PenTool, "m_draw"], ["file", Upload, "m_file"], ["manual", MapPinned, "m_coords"]].map(([k, I, l]) => <button key={k} className={mode === k ? "on" : ""} onClick={() => { setMode(k); setErr(""); }}><I size={18} />{t(l)}</button>)}</div>
          {mode === "draw" && <p className="cap" style={{ marginTop: 12 }}>{t("draw_hint")}</p>}
          {mode === "file" && <div className="stack" style={{ marginTop: 12 }}><p className="cap">{t("file_hint")}</p><input className="in" type="file" accept=".geojson,.json,.kml" style={{ paddingTop: 9 }} onChange={(e) => setFile(e.target.files[0])} /><button className="btn" disabled={!file || busy} onClick={readFile}>{t("parse")}</button></div>}
          {mode === "manual" && <div className="stack" style={{ marginTop: 12 }}><p className="cap">{t("manual_hint")}</p><textarea className="ta mono" dir="ltr" rows={5} placeholder="[[36.74, 35.12], [36.745, 35.12], [36.745, 35.125]]" value={text} onChange={(e) => setText(e.target.value)} /><button className="btn" disabled={!text.trim() || busy} onClick={readManual}>{t("parse")}</button></div>}
        </Card>

        {err && <Note tone="dng">{err}</Note>}

        {value && (
          <Card title={t("boundary_validated")} badge={<Integrity kind="obs">{t("verified_wgs84")}</Integrity>}>
            <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
              <div className="inset"><div className="lbl-sm">{t("calc_area")}</div><div className="h-lg"><Ltr>{num(value.area_ha, 2)}</Ltr> <small className="cap">{t("ha")}</small></div><div className="cap"><Ltr>≈ {num(value.area_ha * 10000, 0)} {t("sqm")}</Ltr></div></div>
              <div className="inset"><div className="lbl-sm">{t("perimeter")}</div><div className="h-lg"><Ltr>{num(value.perimeter_m, 0)}</Ltr> <small className="cap">{t("meter")}</small></div><div className="cap">{value.segments} {t("segments")}</div></div>
            </div>
            <Note tone="" icon={CheckCircle2}><b>{t("carto_rule")}</b> {t("carto_text")}</Note>
          </Card>
        )}

        {verts.length > 0 && (
          <Card title={t("coord_seq")} badge={<span className="cap mono">EPSG:4326</span>} flat>
            <div className="scroll" style={{ maxHeight: 220 }}><table className="tbl coords"><thead><tr><th>{t("vertex")}</th><th>{t("lat")}</th><th>{t("lon")}</th></tr></thead>
              <tbody>{verts.map((v, i) => <tr key={i}><td>P{i + 1}</td><td>{dms(v[1], "N", "S")}</td><td>{dms(v[0], "E", "W")}</td></tr>)}</tbody></table></div>
          </Card>
        )}

        <Card>
          <div className="row between"><span className="mut">{t("boundary_status")}</span>{value ? <span className="chip ok"><CheckCircle2 size={14} />{t("ready_step2")}</span> : <span className="chip exp">{t("boundary_needed")}</span>}</div>
          <div className="row between" style={{ marginTop: 16 }}><button className="btn sec" onClick={() => go("/")}>{t("cancel")}</button>
            <button className="btn" disabled={!value} onClick={onNext}>{t("next_details")}{lang === "ar" ? <ArrowLeft size={16} /> : <ArrowRight size={16} />}</button></div>
        </Card>
      </div>
    </div>
  );
}

export default function AddFarm() {
  const { t, crop, gov, soil, soilHint, feat, lang, list } = useI18n();
  const cat = useAsync(() => api.catalog(), []);
  const [step, setStep] = useState(0);
  const [b, setB] = useState(null);
  const [f, setF] = useState({ name: "", governorate: "", irrigated: false, soil: "loam", notes: [] });
  const [c, setC] = useState({ crop: "", planting: "", seedQuantity: "", seedUnit: "kg/ha" });
  const [rank, setRank] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const fields = useMemo(() => (cat.data?.crops || []).filter((x) => x.kind === "field"), [cat.data]);
  const pick = (k) => setC((old) => ({ ...old, crop: k, planting: defaultPlanting(fields.find((y) => y.key === k)?.planting_months) }));
  useEffect(() => setRank(null), [f.governorate, f.irrigated, f.soil]);

  const lookupSoil = async () => {
    setMsg(null);
    try { const r = await api.soilLookup(b.centroid_lat, b.centroid_lon); if (r.soil_texture) set("soil", r.soil_texture); setMsg({ tone: "ok", text: t("soil_found") }); }
    catch { setMsg({ tone: "dng", text: t("soil_fail") }); }
  };
  const suggest = async () => {
    setMsg(null);
    try { setRank((await api.suggest({ governorate: f.governorate, irrigated: f.irrigated, soil_texture: f.soil })).ranking); } catch (e) { setMsg({ tone: "dng", text: e.message }); }
  };
  const save = async (withCrop) => {
    setBusy(true); setMsg(null);
    try {
      const farm = await api.createFarm({ name: f.name.trim(), geometry: b.geometry, is_irrigated: f.irrigated, governorate: f.governorate, soil_texture: f.soil, soil_notes: f.notes });
      if (withCrop) await api.createSeason(farm.id, {
        crop: c.crop,
        planting_date: c.planting,
        seed_quantity: c.seedQuantity ? Number(c.seedQuantity) : null,
        seed_unit: c.seedQuantity ? c.seedUnit : null,
      });
      go(`/farm/${farm.id}`);
    } catch (e) { setMsg({ tone: "dng", text: e.message }); setBusy(false); }
  };
  const selected = fields.find((x) => x.key === c.crop);

  return (
    <>
      <div className="col" style={{ gap: 4 }}><span className="lbl-sm">{t("new_plot")}</span><h1 className="h-xl">{t("add_title")}</h1></div>
      <div className="steps">{[["step1", "step1_sub"], ["step2", "step2_sub"], ["step3", "step3_sub"]].map(([a, bb], i) => (
        <div key={a} className={`step ${i === step ? "on" : i < step ? "done" : ""}`}><span className="n">{i < step ? "✓" : i + 1}</span><span><b>{t(a)}</b><div className="cap">{t(bb)}</div></span></div>))}</div>

      {cat.loading ? <Loading /> : cat.error ? <ErrorBox error={cat.error} onRetry={cat.reload} /> : (
        <>
          {step === 0 && <BoundaryStep value={b} onChange={setB} onNext={() => setStep(1)} />}

          {step === 1 && (
            <div style={{ maxWidth: 860 }}><Card title={t("step2")}>
              <div className="grid g2">
                <Field label={t("land_name")}><input className="in" value={f.name} maxLength={200} onChange={(e) => set("name", e.target.value)} /></Field>
                <Field label={t("governorate")}><select className="sel" value={f.governorate} onChange={(e) => set("governorate", e.target.value)}><option value="">{t("choose")}</option>{cat.data.regions.map((r) => <option key={r.key} value={r.key}>{gov(r.key)}</option>)}</select></Field>
              </div>
              <div className="seg" style={{ margin: "16px 0" }}>
                <button className={!f.irrigated ? "on" : ""} onClick={() => set("irrigated", false)}>{t("rainfed")}</button>
                <button className={f.irrigated ? "on" : ""} onClick={() => set("irrigated", true)}>{t("irrigated")}</button>
              </div>
              <Field label={t("soil")} hint={soilHint(f.soil)}><select className="sel" value={f.soil} onChange={(e) => set("soil", e.target.value)}>{cat.data.soils.map((k) => <option key={k} value={k}>{soil(k)}</option>)}</select></Field>
              <div className="row" style={{ margin: "12px 0 16px" }}><button className="btn sec sm" onClick={lookupSoil}><Satellite size={15} />{t("soil_lookup")}</button><span className="cap">{t("soil_lookup_hint")}</span></div>
              <div className="lbl-sm" style={{ marginBottom: 8 }}>{t("soil_features")}</div>
              <div className="row" style={{ gap: 16, marginBottom: 16 }}>{cat.data.soil_features.map((x) => (
                <label key={x.key} className="chk"><input type="checkbox" checked={f.notes.includes(x.key)} onChange={(e) => set("notes", e.target.checked ? [...f.notes, x.key] : f.notes.filter((k) => k !== x.key))} />{feat(x.key)}</label>))}</div>
              {msg && <Note tone={msg.tone}>{msg.text}</Note>}
              <div className="row between" style={{ marginTop: 16 }}><button className="btn sec" onClick={() => setStep(0)}>{t("back")}</button>
                <button className="btn" disabled={!f.name.trim() || !f.governorate} onClick={() => setStep(2)}>{t("next_crop")}</button></div>
            </Card></div>
          )}

          {step === 2 && (
            <div style={{ maxWidth: 860 }}><Card title={t("step3")} actions={<button className="btn sec" onClick={suggest}><Sparkles size={16} />{t("suggest")}</button>}>
              {!rank && <p className="cap" style={{ marginBottom: 12 }}>{t("pick_crop")}</p>}
              <div className="stack" style={{ gap: 8 }}>{(rank || fields.map((x) => ({ crop: x.key }))).map((r) => (
                <div key={r.crop} role="radio" aria-checked={c.crop === r.crop} tabIndex={0} className="adv" style={{ cursor: "pointer", borderColor: c.crop === r.crop ? "var(--primary)" : undefined, background: c.crop === r.crop ? "var(--soft-green)" : undefined }}
                  onClick={() => pick(r.crop)} onKeyDown={(e) => e.key === "Enter" && pick(r.crop)}>
                  <div className="ic green"><CheckCircle2 size={18} style={{ opacity: c.crop === r.crop ? 1 : 0.25 }} /></div>
                  <div style={{ flex: 1 }}><b className="h-sm">{crop(r.crop)}</b>
                    {r.score != null && <div className="cap">{t(fit(r.score))} · {t("limited_by")}: {t(`f_${r.limiting_factor}`)}</div>}
                    {r.eligibility && ["risky", "not_recommended"].includes(r.eligibility) && <span className="chip est" style={{ marginTop: 4 }}>{t(`el_${r.eligibility}`)}</span>}</div>
                  {r.score != null && <span className="chip exp">{t("int_rules")}</span>}
                </div>))}</div>
              {selected && <div className="grid g2" style={{ marginTop: 16 }}>
                <Field label={t("planting_date")} hint={`${t("months_usual")}: ${list(selected.planting_months)}`}><input className="in" type="date" value={c.planting} onChange={(e) => setC({ ...c, planting: e.target.value })} /></Field>
                <Field label={t("seed_quantity")} hint={t("seed_quantity_hint")}>
                  <div className="row"><input className="in" type="number" min="0" step="0.1" value={c.seedQuantity} onChange={(e) => setC({ ...c, seedQuantity: e.target.value })} />
                    <select className="sel" style={{ width: 110 }} value={c.seedUnit} onChange={(e) => setC({ ...c, seedUnit: e.target.value })}><option value="kg/ha">{t("kg_ha")}</option><option value="kg">{t("kg")}</option></select></div>
                </Field>
              </div>}
              {msg && <div style={{ marginTop: 12 }}><Note tone={msg.tone}>{msg.text}</Note></div>}
              <div className="row between" style={{ marginTop: 16 }}><button className="btn sec" onClick={() => setStep(1)}>{t("back")}</button>
                <div className="row"><button className="btn sec" disabled={busy} onClick={() => save(false)}>{t("skip_crop")}</button><button className="btn" disabled={busy || !c.crop || !c.planting} onClick={() => save(true)}>{t("save_land")}</button></div></div>
            </Card></div>
          )}
        </>
      )}
      <span hidden>{lang}</span>
    </>
  );
}
