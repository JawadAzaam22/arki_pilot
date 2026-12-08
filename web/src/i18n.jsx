import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { CROP, D, FEAT, GOV, SOIL, SOIL_HINT } from "./dict.js";

const Ctx = createContext(null);

export function I18nProvider({ children }) {
  const [lang, setLang] = useState(() => localStorage.getItem("lang") || "ar");
  const [expert, setExpert] = useState(() => localStorage.getItem("expert") === "1");
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    localStorage.setItem("lang", lang);
  }, [lang]);
  useEffect(() => localStorage.setItem("expert", expert ? "1" : "0"), [expert]);
  const value = useMemo(() => {
    const t = (k, p) => {
      let s = D[lang][k] ?? D.en[k] ?? k;
      if (p) for (const [a, b] of Object.entries(p)) s = s.replaceAll(`{${a}}`, String(b));
      return s;
    };
    const loc = lang === "ar" ? "ar-SY-u-nu-latn" : "en-GB";
    return {
      lang, setLang, expert, setExpert, t, dir: lang === "ar" ? "rtl" : "ltr",
      list: (arr) => (arr || []).join(lang === "ar" ? "، " : ", "),
      crop: (k) => CROP[lang][k] ?? k, gov: (k) => GOV[lang][k] ?? k, soil: (k) => SOIL[lang][k] ?? k,
      soilHint: (k) => SOIL_HINT[lang][k] ?? "", feat: (k) => FEAT[lang][k] ?? k,
      stage: (k) => t(`stage_${k}`),
      date: (s, o = { day: "numeric", month: "long" }) => (s ? new Date(s + (String(s).length <= 10 ? "T00:00:00" : "")).toLocaleDateString(loc, o) : ""),
      month: (ym) => { const [y, m] = ym.split("-"); return new Date(+y, +m - 1, 1).toLocaleDateString(loc, { month: "short" }); },
      num: (x, d = 1) => (x == null ? "—" : Number(x).toLocaleString(loc, { maximumFractionDigits: d })),
    };
  }, [lang, expert]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
export const useI18n = () => useContext(Ctx);
