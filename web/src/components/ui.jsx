import { useState } from "react";
import { ChevronDown, Info, AlertTriangle, CheckCircle2, FlaskConical } from "lucide-react";
import { useI18n } from "../i18n.jsx";

export function Ltr({ children, mono = false, className = "" }) {
  return <span dir="ltr" className={`ltr ${mono ? "mono" : ""} ${className}`}>{children}</span>;
}

export function Integrity({ kind, children }) {
  const { t } = useI18n();
  const label = children ?? t(`int_${kind}`);
  return <span className={`chip ${kind}`}>{label}</span>;
}

export function Chip({ tone = "line", icon: Icon, children }) {
  return <span className={`chip ${tone}`}>{Icon && <Icon size={13} />}{children}</span>;
}

export function Note({ tone = "", icon, children }) {
  const I = icon || (tone === "dng" ? AlertTriangle : tone === "ok" ? CheckCircle2 : tone === "info" ? Info : FlaskConical);
  return <div className={`note ${tone}`}><I size={18} /><div>{children}</div></div>;
}

export function Kpi({ label, icon: Icon, value, unit, sub, children }) {
  return (
    <div className="card kpi">
      <div className="top"><span className="lbl-sm">{label}</span>{Icon && <Icon size={20} />}</div>
      <div className="v"><span>{value}</span>{unit && <small>{unit}</small>}</div>
      {sub && <div className="sub">{sub}</div>}
      {children}
    </div>
  );
}

export function Card({ title, badge, actions, children, flat, className = "" }) {
  return (
    <section className={`card ${flat ? "flat" : ""} ${className}`}>
      {(title || badge || actions) && (
        <div className="card-h"><div className="row"><h2 className="h-md">{title}</h2>{badge}</div>{actions}</div>
      )}
      {children}
    </section>
  );
}

export function Accordion({ title, sub, children, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="acc">
      <button onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="row" style={{ gap: 12 }}><FlaskConical size={20} color="var(--primary)" /><span><b className="h-sm">{title}</b>{sub && <div className="cap">{sub}</div>}</span></span>
        <ChevronDown size={20} style={{ transform: open ? "rotate(180deg)" : "none", transition: ".15s" }} />
      </button>
      {open && <div className="acc-b">{children}</div>}
    </div>
  );
}

export function Loading() {
  const { t } = useI18n();
  return <div className="row" style={{ padding: 24 }}><div className="spin" /><span className="mut">{t("loading")}</span></div>;
}

export function ErrorBox({ error, onRetry }) {
  const { t } = useI18n();
  return (
    <Note tone="dng"><b>{t("error")}</b> — {error?.message}{onRetry && <> <button className="btn sec sm" onClick={onRetry} style={{ marginInlineStart: 8 }}>{t("retry")}</button></>}</Note>
  );
}

export function Field({ label, children, hint }) {
  return <label className="fld"><span>{label}</span>{children}{hint && <span className="cap">{hint}</span>}</label>;
}
