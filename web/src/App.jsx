import { useEffect, useState } from "react";
import { Info, Plus } from "lucide-react";
import { useI18n } from "./i18n.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import AddFarm from "./pages/AddFarm.jsx";
import FarmPage from "./pages/FarmPage.jsx";
import About from "./pages/About.jsx";

function useRoute() {
  const [h, setH] = useState(location.hash || "#/");
  useEffect(() => {
    const f = () => { setH(location.hash || "#/"); window.scrollTo(0, 0); };
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  return h.replace(/^#/, "").split("/").filter(Boolean);
}
export const go = (path) => { location.hash = path; };

function Logo() {
  return (
    <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">
      <rect width="36" height="36" rx="10" fill="#276749" />
      <path d="M18 7c-4 4-6 8-6 12a6 6 0 0 0 12 0c0-4-2-8-6-12z" fill="#E5F1E9" />
      <path d="M18 14v14M18 20l-3-3M18 23l3-3" stroke="#276749" strokeWidth="1.6" strokeLinecap="round" fill="none" />
    </svg>
  );
}

export default function App() {
  const { t, lang, setLang, expert, setExpert } = useI18n();
  const [p0, p1] = useRoute();
  let page = <Dashboard />;
  if (p0 === "add") page = <AddFarm />;
  else if (p0 === "farm" && p1) page = <FarmPage key={p1} id={+p1} />;
  else if (p0 === "about") page = <About />;
  return (
    <>
      <header className="hdr">
        <div className="hdr-in">
          <div className="row" style={{ gap: 24, flexWrap: "nowrap", minWidth: 0 }}>
            <a className="brand" href="#/"><Logo /><span style={{ minWidth: 0 }}><b>AgriPilot</b><small>{t("tagline")}</small></span></a>
            <nav className="nav">
              <a href="#/" className={!p0 || p0 === "farm" || p0 === "add" ? "on" : ""}>{t("nav_lands")}</a>
              <a href="#/about" className={p0 === "about" ? "on" : ""}>{t("nav_how")}</a>
            </nav>
          </div>
          <div className="hdr-r">
            <div className="exp">
              <span style={{ lineHeight: 1.1 }}><b style={{ fontSize: 12 }}>{t("expert")}</b></span>
              <button className="sw" role="switch" aria-checked={expert} aria-label={t("expert")} onClick={() => setExpert(!expert)} />
              <span className="cap" style={{ minWidth: 42, textAlign: "center" }}>{expert ? t("expert_on") : t("expert_off")}</span>
            </div>
            <div className="langsw" role="group" aria-label={t("lang_switch")}>
              <button className={lang === "en" ? "on" : ""} onClick={() => setLang("en")}>EN</button>
              <button className={lang === "ar" ? "on" : ""} onClick={() => setLang("ar")}>عربي</button>
            </div>
            <a className="btn" href="#/add"><Plus size={18} /><span className="add-l">{t("add_land")}</span></a>
          </div>
        </div>
      </header>
      <main><div className="wrap">{page}</div></main>
      <footer className="foot"><div className="foot-in"><span className="row" style={{ gap: 8, flexWrap: "nowrap" }}><Info size={16} /><span>{t("disclaimer")}</span></span><span className="mono">v0.9.1</span></div></footer>
    </>
  );
}
