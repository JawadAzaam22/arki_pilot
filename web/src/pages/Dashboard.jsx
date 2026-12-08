import { useMemo, useState } from "react";
import { ArrowRight, BarChart3, Calendar, ChevronDown, Droplets, Layers, LayoutGrid, List, Leaf, Map as MapIcon, MapPin, Mountain, Plus, Ruler, Satellite, Search, Sprout, Sun, Wind, CloudRain, Thermometer, Radio } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { go } from "../App.jsx";
import { CROP_COLORS, moistureStatus, seasonLabel, useAsync } from "../hooks.js";
import { Card, Chip, ErrorBox, Integrity, Kpi, Loading, Ltr, Note } from "../components/ui.jsx";
import MapPicker from "../components/MapPicker.jsx";

const fmtCoord = (lat, lon) => `${Math.abs(lat).toFixed(4)}°${lat >= 0 ? "N" : "S"}  ${Math.abs(lon).toFixed(4)}°${lon >= 0 ? "E" : "W"}`;

function StageBadge({ season }) {
  const { t } = useI18n();
  if (!season) return <span className="tr chip line" style={{ position: "absolute" }}>{t("land_registered")}</span>;
  const st = season.stage;
  if (season.status === "planned" || st?.phase === "pre") return <span className="tr" style={{ color: "var(--water)" }}>{t("planned_pending")}</span>;
  if (!st || st.phase === "done") return <span className="tr">{t("season_done")}</span>;
  return <span className="tr" style={{ color: st.sensitive ? "var(--gold)" : "var(--success)" }}>● {t("active_growth")} · {t(`stage_${st.phase}`)}</span>;
}

function ParcelCard({ f, s }) {
  const { t, crop, gov, soil, num, date, lang } = useI18n();
  const season = s?.season;
  const ms = s?.sensor ? moistureStatus(s.sensor.soil_moisture, s.soil_fc, s.soil_wp) : null;
  return (
    <article className="card parcel">
      <div className="thumb">
        <MapPicker thumb geometry={f.geometry} color={season?.status === "planned" ? "#4da3d4" : season ? "#ffd54a" : "#d9d9d9"} />
        <span className="tl mono">#{f.id}</span><StageBadge season={season} />
        <span className="bl mono"><Ltr mono>{fmtCoord(f.centroid_lat, f.centroid_lon)}</Ltr></span>
      </div>
      <div className="body">
        <div><h3 className="h-md">{f.name}</h3>
          <div className="cap row" style={{ gap: 6 }}><MapPin size={13} />{f.governorate ? gov(f.governorate) : "—"} · <span className={`chip ${f.is_irrigated ? "info" : "gold"}`}>{f.is_irrigated ? t("irrigated_short") : t("rainfed_short")}</span></div></div>
        <div className="row">
          <Chip icon={Ruler}>{num(f.area_ha)} {t("ha")}</Chip>
          {season && <Chip icon={Sprout}>{crop(season.crop)}</Chip>}
          <Chip icon={Mountain}>{soil(f.soil_texture)}</Chip>
        </div>
        {season?.status === "planned" && <div className="inset row between"><span className="row"><Calendar size={15} />{t("target_sowing")}: <b>{date(season.planting_date, { day: "numeric", month: "short", year: "numeric" })}</b></span><span className="cap">{season.stage?.days_to_start} {t("days")}</span></div>}
        {!season && <div className="note"><Sprout size={18} /><div>{t("no_crop_plan")} <a href={`#/farm/${f.id}`} style={{ fontWeight: 600, textDecoration: "underline" }}>{t("plan_now")} →</a></div></div>}
        {(ms || s?.satellite) && (
          <div className="inset row between">
            {ms ? <span className="row" style={{ gap: 6 }}><Droplets size={15} />{t("soil_moisture")}: <b>{num(s.sensor.soil_moisture * 100, 1)}%</b> <span className={`riskc ${ms === "ok" ? "low" : "medium"}`}>{t(`ms_${ms}`)}</span></span> : <span />}
            {s.satellite && <span className="row" style={{ gap: 6 }}>NDVI: <b className="mono">{s.satellite.ndvi.toFixed(2)}</b></span>}
          </div>
        )}
      </div>
      <div className="foot2">
        <span className="row" style={{ gap: 6 }}>
          {s?.satellite ? <><Satellite size={14} />{t("updated")} {date(s.satellite.date)} · {s.satellite.source}</>
            : s?.sensor ? <><Radio size={14} />{t("updated")} {date(s.sensor.ts)}</>
            : <><Calendar size={14} />{t("registered")} {date(f.created_at, { day: "numeric", month: "short", year: "numeric" })}</>}
        </span>
        <a href={`#/farm/${f.id}`} className="row" style={{ gap: 6, color: "var(--text)", fontWeight: 600, fontSize: 14 }}>{t("open_workspace")}<ArrowRight size={16} style={{ transform: lang === "ar" ? "scaleX(-1)" : "none" }} /></a>
      </div>
    </article>
  );
}

function Context({ govs }) {
  const { t, gov, num } = useI18n();
  const [open, setOpen] = useState(true);
  const [g, setG] = useState(govs[0]);
  const ctx = useAsync(() => api.regional([g]), [g]);
  const d = ctx.data?.governorates?.[g];
  const a = d?.archive, fc = d?.forecast;
  const cell = (label, val, sub, chip) => <div className="inset"><div className="cap">{label}</div><div className="h-md row" style={{ gap: 8 }}><span>{val}</span>{chip}</div><div className="cap">{sub}</div></div>;
  return (
    <Card title={t("regional_title")} badge={<Integrity kind="est">{t("int_modeled")}</Integrity>}
      actions={<div className="row"><select className="sel" style={{ width: 160, height: 36 }} value={g} onChange={(e) => setG(e.target.value)}>{govs.map((x) => <option key={x} value={x}>{gov(x)}</option>)}</select>
        <button className="btn sec sm" onClick={() => setOpen(!open)} aria-label={t("toggle_section")}><ChevronDown size={16} style={{ transform: open ? "rotate(180deg)" : "none" }} /></button></div>}>
      {open && (ctx.loading ? <Loading /> : (
        <div className="grid g4">
          {cell(t("gdd"), a ? <><Ltr>{num(a.gdd_c_days, 0)}</Ltr> <small className="mut">°C·d</small></> : "—", a ? (a.gdd_vs_normal_pct != null ? `${a.gdd_vs_normal_pct > 0 ? "+" : ""}${a.gdd_vs_normal_pct}% ${t("vs_normal")}` : t("since_sep")) : t("needs_archive"))}
          {cell(t("et0_mean"), a ? <><Ltr>{num(a.et0_mean_7d)}</Ltr> <small className="mut">{t("mm_day")}</small></> : "—", a ? `${t("data_until")} ${a.data_until}` : t("needs_archive"))}
          {cell(t("rain_fc7"), fc ? <><Ltr>{num(fc.rain_7d_mm)}</Ltr> <small className="mut">{t("mm")}</small></> : "—", fc ? t("fc_source") : t("fc_unavailable"), fc && <CloudRain size={16} color="var(--water)" />)}
          {cell(t("tmin_fc7"), fc ? <><Ltr>{num(fc.tmin_min_7d)}</Ltr> <small className="mut">°C</small></> : "—", fc ? (fc.tmin_min_7d <= 0 ? t("frost_possible") : t("no_frost_fc")) : t("fc_unavailable"), fc && <Thermometer size={16} color="var(--warning)" />)}
        </div>
      ))}
    </Card>
  );
}

export default function Dashboard() {
  const { t, crop, gov, num, list: joinList } = useI18n();
  const st = useAsync(async () => {
    const [farms, sums] = await Promise.all([api.farms(), api.summary()]);
    return { farms, sums: Object.fromEntries(sums.map((s) => [s.farm_id, s])) };
  }, []);
  const [q, setQ] = useState(""), [fg, setFg] = useState(""), [fi, setFi] = useState(""), [fc, setFc] = useState(""), [view, setView] = useState("grid");

  const all = st.data?.farms || [];
  const sums = st.data?.sums || {};
  const cropOf = (f) => sums[f.id]?.season?.crop;
  const list = useMemo(() => all.filter((f) => (!q || f.name.toLowerCase().includes(q.toLowerCase())) && (!fg || f.governorate === fg)
    && (!fi || (fi === "irr") === f.is_irrigated) && (!fc || (fc === "none" ? !cropOf(f) : cropOf(f) === fc))), [all, q, fg, fi, fc, sums]);

  const k = useMemo(() => {
    const area = all.reduce((a, f) => a + f.area_ha, 0), irr = all.filter((f) => f.is_irrigated).reduce((a, f) => a + f.area_ha, 0);
    const byCrop = {}; let active = 0, planned = 0, unassigned = 0;
    for (const f of all) {
      const s = sums[f.id]?.season;
      if (!s) { unassigned += f.area_ha; continue; }
      s.status === "planned" ? planned++ : active++;
      byCrop[s.crop] = (byCrop[s.crop] || 0) + f.area_ha;
    }
    const counts = {}; all.forEach((f) => { const c = cropOf(f); if (c) counts[c] = (counts[c] || 0) + 1; });
    return { area, irr, rain: area - irr, byCrop, active, planned, unassigned, counts };
  }, [all, sums]);

  if (st.loading) return <Loading />;
  if (st.error) return <ErrorBox error={st.error} onRetry={st.reload} />;
  const govs = [...new Set(all.map((f) => f.governorate).filter(Boolean))];

  const slices = [...Object.entries(k.byCrop).map(([c, v]) => [crop(c), v, CROP_COLORS[c] || "#999"]), ...(k.unassigned > 0 ? [[t("unassigned"), k.unassigned, "#BFC9C1"]] : [])];
  let acc = 0;
  const grad = slices.length ? slices.map(([, v, c]) => { const a = (acc / k.area) * 100; acc += v; return `${c} ${a}% ${(acc / k.area) * 100}%`; }).join(",") : "#EDF2ED 0 100%";

  return (
    <>
      <div className="row between" style={{ alignItems: "flex-end" }}>
        <div className="col" style={{ gap: 4 }}><h1 className="h-xl">{t("my_lands")}</h1><p className="mut">{t("lands_sub")}</p></div>
        <a className="btn" href="#/add"><Plus size={18} />{t("register_parcel")}</a>
      </div>

      {all.length === 0 ? (
        <Card className="empty"><MapIcon size={44} color="var(--primary)" /><h2 className="h-lg">{t("empty_title")}</h2><p className="mut" style={{ maxWidth: 480 }}>{t("empty_text")}</p><a className="btn lg" href="#/add"><Plus size={18} />{t("add_land")}</a></Card>
      ) : (
        <>
          <div className="grid g4">
            <Kpi label={t("kpi_parcels")} icon={LayoutGrid} value={all.length} unit={t("parcels")} sub={<><Layers size={14} color="var(--success)" />{t("boundaries_ok")}</>} />
            <Kpi label={t("kpi_area")} icon={Ruler} value={num(k.area)} unit={t("ha")} sub={`${num(k.irr)} ${t("ha")} ${t("irrigated_short")} · ${num(k.rain)} ${t("ha")} ${t("rainfed_short")}`} />
            <Kpi label={t("kpi_crops")} icon={Sprout} value={Object.keys(k.counts).length ? joinList(Object.entries(k.counts).map(([c, n]) => `${crop(c)} (${n})`)) : "—"} sub={k.unassigned > 0 ? `${all.filter((f) => !cropOf(f)).length} ${t("without_crop")}` : t("all_assigned")} />
            <Kpi label={t("kpi_cycle")} icon={Leaf} value={k.active} unit={t("active_cycles")} sub={<><b>{seasonLabel()}</b> · {k.planned} {t("planned_cycles")}</>} />
          </div>

          <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(300px,1fr))" }}>
            <div className="card filters" style={{ gridColumn: "span 2" }}>
              <div className="search"><Search size={18} /><input className="in" placeholder={t("search_ph")} value={q} onChange={(e) => setQ(e.target.value)} /></div>
              <select className="sel" value={fg} onChange={(e) => setFg(e.target.value)}><option value="">{t("f_gov")}</option>{govs.map((g) => <option key={g} value={g}>{gov(g)}</option>)}</select>
              <select className="sel" value={fi} onChange={(e) => setFi(e.target.value)}><option value="">{t("f_irr")}</option><option value="irr">{t("irrigated_short")}</option><option value="rain">{t("rainfed_short")}</option></select>
              <select className="sel" value={fc} onChange={(e) => setFc(e.target.value)}><option value="">{t("f_crop")}</option>{["wheat", "barley", "maize", "cotton"].map((c) => <option key={c} value={c}>{crop(c)}</option>)}<option value="none">{t("without_crop_opt")}</option></select>
            </div>
            <div className="card row" style={{ gap: 16, flexWrap: "nowrap" }}>
              <div className="donut" style={{ background: `conic-gradient(${grad})` }}><div className="mono">{num(k.area)}</div></div>
              <div className="col" style={{ gap: 4, fontSize: 13 }}><b>{t("allocation")}</b>
                {slices.map(([n, v, c]) => <span key={n}><i className="dot" style={{ background: c }} />{n} {num(v)} {t("ha")}</span>)}</div>
            </div>
          </div>

          <div className="row between">
            <div className="row"><h2 className="h-lg">{t("registered_lands")}</h2><span className="cap">· {list.length} {t("found")}</span></div>
            <div className="seg row" style={{ width: "auto" }}>
              {[["grid", LayoutGrid], ["list", List], ["map", MapIcon]].map(([v, I]) => <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)} aria-label={t(`view_${v}`)}><I size={16} /></button>)}
            </div>
          </div>

          {list.length === 0 ? <Card className="empty"><p className="mut">{t("no_match")}</p></Card> : view === "grid" ? (
            <div className="grid g2" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(min(100%,440px),1fr))" }}>{list.map((f) => <ParcelCard key={f.id} f={f} s={sums[f.id]} />)}</div>
          ) : view === "list" ? (
            <Card flat><div className="scroll"><table className="tbl"><thead><tr><th>{t("land_name")}</th><th>{t("governorate")}</th><th>{t("area")}</th><th>{t("water_regime")}</th><th>{t("crop")}</th></tr></thead><tbody>
              {list.map((f) => <tr key={f.id} style={{ cursor: "pointer" }} onClick={() => go(`/farm/${f.id}`)}><td><b>{f.name}</b></td><td>{gov(f.governorate)}</td><td>{num(f.area_ha)} {t("ha")}</td><td>{f.is_irrigated ? t("irrigated_short") : t("rainfed_short")}</td><td>{cropOf(f) ? crop(cropOf(f)) : "—"}</td></tr>)}</tbody></table></div></Card>
          ) : (
            <div className="mapbox" style={{ height: 460 }}><MapPicker geometry={{ type: "MultiPolygon", coordinates: list.flatMap((f) => (f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates)) }} /></div>
          )}

          {govs.length > 0 && <Context govs={govs} />}
          {govs.length === 0 && <Note tone="info" icon={BarChart3}>{t("no_gov_context")}</Note>}
        </>
      )}
    </>
  );
}
export { Sun, Wind };
