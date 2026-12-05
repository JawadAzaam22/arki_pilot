import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useI18n } from "../i18n.jsx";

export function ClimateChart({ cal, height = 280 }) {
  const { t, month, lang } = useI18n();
  const data = cal.months.map((m, i) => ({ m: month(m), rain: cal.rain[i], tmax: cal.tmax[i], tmin: cal.tmin[i] }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#DCE5DD" />
        <XAxis dataKey="m" fontSize={12} stroke="#637269" reversed={lang === "ar"} />
        <YAxis yAxisId="r" fontSize={12} stroke="#637269" orientation={lang === "ar" ? "right" : "left"} />
        <YAxis yAxisId="t" orientation={lang === "ar" ? "left" : "right"} fontSize={12} unit="°" stroke="#637269" />
        <Tooltip />
        <Legend />
        <Bar yAxisId="r" dataKey="rain" name={t("rain")} fill="#287DA5" radius={[4, 4, 0, 0]} />
        <Line yAxisId="t" dataKey="tmax" name={t("tmax")} stroke="#A83F3A" dot={false} strokeWidth={2} />
        <Line yAxisId="t" dataKey="tmin" name={t("tmin")} stroke="#5b8bd9" dot={false} strokeWidth={2} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function HistoryChart({ history, expected }) {
  const { t } = useI18n();
  return (
    <ResponsiveContainer width="100%" height={200}>
      <BarChart data={history.series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#DCE5DD" />
        <XAxis dataKey="year" fontSize={12} stroke="#637269" />
        <YAxis fontSize={12} stroke="#637269" />
        <Tooltip formatter={(v) => `${v} ${t("t_ha")}`} />
        <Bar dataKey="t_ha" name={t("t_ha")} fill="#276749" radius={[4, 4, 0, 0]} />
        {expected != null && <ReferenceLine y={expected} stroke="#A65C13" strokeDasharray="5 4" />}
      </BarChart>
    </ResponsiveContainer>
  );
}
