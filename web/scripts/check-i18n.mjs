import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { D } from "../src/dict.js";

const files = [];
(function walk(d) { for (const f of readdirSync(d)) { const p = join(d, f); statSync(p).isDirectory() ? walk(p) : /\.(jsx?|mjs)$/.test(f) && f !== "dict.js" && files.push(p); } })("src");
const used = new Set();
for (const f of files) {
  const s = readFileSync(f, "utf8");
  for (const m of s.matchAll(/\bt\("([a-z0-9_]+)"/g)) used.add(m[1]);
  for (const m of s.matchAll(/"((?:m_|tab_|step\d|tag_|int_|needs_|model_|state_|basis_|lvl_|risk_|sc_|f_|el_|a_|fit_|ms_|rel_|stage_)[a-z0-9_]*)"/g)) used.add(m[1]);
}
const dyn = ["stage_ini", "stage_dev", "stage_mid", "stage_late", ...["rule_based", "collecting_data", "unavailable", "experimental_model", "evaluated_model"].map((x) => `state_${x}`), ...["real", "physics", "rules", "ml"].map((x) => `basis_${x}`),
  ...["crop_classification", "stress", "soil_moisture_regional"].map((x) => `model_${x}`), ...["grid", "list", "map"].map((x) => `view_${x}`), ...["additive", "ratio"].map((x) => `interval_${x}`),
  ...["cotton", "wheat", "wheat_other", "wheat_rice", "wheat_maize", "orchard", "rice", "fallow"].map((x) => `cawa_${x}`),
  "ms_ok", "ms_low", "ms_wet", "f_water", "f_cold", "f_heat", "f_soil", "el_risky", "el_not_recommended", "risk_low", "risk_medium", "risk_high", "lvl_critical", "lvl_important", "lvl_info"];
dyn.forEach((k) => used.add(k));
const miss = [];
for (const k of used) for (const l of ["ar", "en"]) if (!(k in D[l])) miss.push(`${l}:${k}`);
const diff = [...new Set([...Object.keys(D.ar), ...Object.keys(D.en)])].filter((k) => !(k in D.ar) || !(k in D.en));
if (miss.length || diff.length) { console.error("i18n problems:", miss.filter((m) => !/^(ar|en):(a_|el_|f_|fit_|ms_|rel_|tag_|int_)?$/.test(m)), diff); process.exit(1); }
console.log(`i18n ok: ${used.size} keys used, ${Object.keys(D.ar).length} defined`);
