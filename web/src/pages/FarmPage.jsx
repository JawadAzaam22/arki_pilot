import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Cloud, Download, Droplets, Layers, Mountain, MapPin, Radar, RefreshCw, Ruler, Calendar, Wheat, Sprout, CalendarDays } from "lucide-react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { defaultPlanting, seasonLabel, useAsync } from "../hooks.js";
import { Card, Chip, ErrorBox, Field, Integrity, Loading, Ltr, Note } from "../components/ui.jsx";
import MapPicker from "../components/MapPicker.jsx";
import { ClimateChart } from "../components/Charts.jsx";
import PlanTab, { SetupCard } from "../components/PlanTab.jsx";
import MonitorTab from "../components/MonitorTab.jsx";

export default function FarmPage({ id }) {
  const { t, crop, gov, soil, soilHint, feat, num, lang } = useI18n();
  const base = useAsync(async () => {
    const [farm, sums, cat] = await Promise.all([api.farm(id), api.summary(), api.catalog()]);
    return { farm, sum: sums.find((s) => s.farm_id === id), cat };
  }, [id]);
  const [tab, setTab] = useState("plan");
  const [sel, setSel] = useState({ crop: "", planting: "", seedQuantity: "", seedUnit: "kg/ha" });
  const [applied, setApplied] = useState(null);
  const [plan, setPlan] = useState({ loading: false, data: null, error: null });
  const sum = base.data?.sum, farm = base.data?.farm;

  useEffect(() => {
    const s = sum?.season;
    if (s) { const v = { crop: s.crop, planting: s.planting_date, seedQuantity: s.seed_quantity || "", seedUnit: s.seed_unit || "kg/ha" }; setSel(v); setApplied(v); }
  }, [base.data]);

  const load = () => {
    if (!applied) return () => {};
    let live = true;
    setPlan({ loading: true, data: null, error: null });
    api.plan(id, {
      crop: applied.crop,
      planting_date: applied.planting,
      ...(applied.seedQuantity ? {
        seed_quantity: applied.seedQuantity,
        seed_unit: applied.seedUnit,
      } : {}),
    })
      .then((data) => live && setPlan({ loading: false, data, error: null }))
      .catch((error) => live && setPlan({ loading: false, data: null, error }));
    return () => { live = false; };
  };
  useEffect(load, [applied, id]);

  if (base.loading) return <Loading />;
  if (base.error) return <ErrorBox error={base.error} onRetry={base.reload} />;
  const fields = base.data.cat.crops.filter((c) => c.kind === "field");
  const Back = lang === "ar" ? ArrowRight : ArrowLeft;
  const needsArchive = plan.error?.message?.includes("weather_archive_missing");
  const stage = sum?.season?.stage;

  return (
    <>
      <div className="row between">
        <a href="#/" className="row" style={{ gap: 6, color: "var(--text-muted)", fontWeight: 500 }}><Back size={16} />{t("back_lands")}</a>
        <div className="row"><Integrity kind="obs">{t("verified_boundary")}</Integrity><span className="chip exp mono">ID: #{farm.id}</span></div>
      </div>

      <div className="card"><div className="row between" style={{ alignItems: "flex-start" }}>
        <div className="col" style={{ gap: 12 }}><h1 className="h-xl">{farm.name}</h1>
          <div className="row"><Chip icon={MapPin}>{gov(farm.governorate)}</Chip><Chip icon={Ruler}>{num(farm.area_ha, 2)} {t("ha")}</Chip>
            <Chip tone={farm.is_irrigated ? "info" : "gold"} icon={Droplets}>{farm.is_irrigated ? t("irrigated_short") : t("rainfed_short")}</Chip><Chip icon={Mountain}>{soil(farm.soil_texture)}</Chip>
            <span className="cap"><Ltr mono>{farm.centroid_lat.toFixed(4)}°N, {farm.centroid_lon.toFixed(4)}°E</Ltr></span></div></div>
        <div className="row">
          {sum?.season && <div className="inset row" style={{ gap: 10 }}><Sprout size={18} color="var(--primary)" /><span><span className="lbl-sm" style={{ display: "block" }}>{sum.season.status === "planned" ? t("planned_season") : t("active_season")}</span>
            <b>{crop(sum.season.crop)} {seasonLabel()}</b>{stage?.phase && stage.phase !== "pre" && stage.phase !== "done" && <span className="cap"> · {t(`stage_${stage.phase}`)}</span>}</span></div>}
          <a className="btn sec" href={api.reportUrl(farm.id)}><Download size={16} />{t("export_csv")}</a></div>
      </div></div>

      <div className="tabs" role="tablist">
        {[["plan", Calendar, "tab_plan"], ["wx", Cloud, "tab_wx"], ["mon", Radar, "tab_mon"]].map(([k, I, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}><I size={16} />{t(l)}{k === "mon" && <span className="chip exp">{t("exp_short")}</span>}</button>))}
      </div>

      {tab !== "mon" && (
        <div className="card"><div className="grid g4" style={{ alignItems: "end" }}>
          <Field label={t("selected_crop")}><select className="sel" value={sel.crop} onChange={(e) => setSel({ crop: e.target.value, planting: defaultPlanting(fields.find((c) => c.key === e.target.value)?.planting_months) })}>
            <option value="">{t("choose")}</option>{fields.map((c) => <option key={c.key} value={c.key}>{crop(c.key)}</option>)}</select></Field>
          <Field label={t("planting_date")}><input className="in" type="date" value={sel.planting || ""} onChange={(e) => setSel({ ...sel, planting: e.target.value })} /></Field>
          <Field label={t("seed_quantity")}><div className="row"><input className="in" type="number" min="0" step="0.1" value={sel.seedQuantity || ""} onChange={(e) => setSel({ ...sel, seedQuantity: e.target.value })} />
            <select className="sel" style={{ width: 110 }} value={sel.seedUnit || "kg/ha"} onChange={(e) => setSel({ ...sel, seedUnit: e.target.value })}><option value="kg/ha">{t("kg_ha")}</option><option value="kg">{t("kg")}</option></select></div></Field>
          <Field label={t("season_cycle")}><div className="in row" style={{ background: "var(--muted)" }}><CalendarDays size={16} />{seasonLabel()}</div></Field>
          <button className="btn" disabled={!sel.crop || !sel.planting} onClick={() => (applied && sel.crop === applied.crop && sel.planting === applied.planting ? load() : setApplied({ ...sel }))}><RefreshCw size={16} />{t("recalc")}</button>
        </div></div>
      )}

      {tab === "plan" && (!applied ? <Card className="empty"><Wheat size={40} color="var(--primary)" /><p className="mut">{t("set_crop_first")}</p></Card>
        : plan.loading ? <Loading /> : needsArchive ? <SetupCard onDone={load} /> : plan.error ? <ErrorBox error={plan.error} onRetry={load} />
        : plan.data && <PlanTab data={plan.data} farm={farm} sat={sum?.satellite} />)}

      {tab === "wx" && (
        <div className="stack" style={{ gap: 24 }}>
          <div className="grid g2">
            <Card title={t("soil_card")}><div className="stack" style={{ gap: 8 }}><b className="h-md">{soil(farm.soil_texture)}</b><p className="mut">{soilHint(farm.soil_texture)}</p>
              {farm.soil_notes && <div className="row">{farm.soil_notes.split(",").filter(Boolean).map((k) => <Chip key={k}>{feat(k)}</Chip>)}</div>}
              {sum?.soil_fc && <div className="inset"><div className="cap">{t("soil_water")} <Integrity kind="est">{t("int_estimated")}</Integrity></div><div className="mono">FC {Math.round(sum.soil_fc * 100)}% · WP {Math.round(sum.soil_wp * 100)}% · AWC {Math.round((sum.soil_fc - sum.soil_wp) * 100)}%</div></div>}</div></Card>
            <div className="mapbox" style={{ minHeight: 240 }}><MapPicker thumb geometry={farm.geometry} /></div>
          </div>
          {plan.error && needsArchive ? <SetupCard onDone={load} /> : plan.data ? (
            <Card title={t("climate_card")} badge={<Chip tone="info">{plan.data.plan.basis.n_analog_years} {t("analog_years")}</Chip>}>
              <ClimateChart cal={plan.data.plan.scenarios.average.calendar} /><Note tone="info" icon={Cloud}>{t("weather_note")}</Note></Card>) : !applied ? <Card className="empty"><p className="mut">{t("set_crop_first")}</p></Card> : <Loading />}
        </div>
      )}

      {tab === "mon" && <MonitorTab farm={farm} sum={sum} onRefresh={base.reload} />}
      <span hidden><Layers /></span>
    </>
  );
}
