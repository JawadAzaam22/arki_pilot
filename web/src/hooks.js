import { useCallback, useEffect, useState } from "react";

export function useAsync(fn, deps) {
  const [s, setS] = useState({ loading: true, data: null, error: null });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setS((x) => ({ ...x, loading: true, error: null }));
    fn().then((data) => live && setS({ loading: false, data, error: null })).catch((error) => live && setS({ loading: false, data: null, error }));
    return () => { live = false; };
  }, [...deps, tick]);
  const reload = useCallback(() => setTick((x) => x + 1), []);
  return { ...s, reload };
}

export const CROP_COLORS = { wheat: "#9A6B16", barley: "#276749", maize: "#287DA5", cotton: "#7A5C9E" };

export function seasonLabel(d = new Date()) {
  const y = d.getMonth() >= 8 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}/${y + 1}`;
}
export const iso = (d) => d.toISOString().slice(0, 10);

export function defaultPlanting(months) {
  const now = new Date();
  if (!months?.length || months.includes(now.getMonth() + 1)) return iso(now);
  for (let k = 1; k <= 12; k++) {
    const d = new Date(now.getFullYear(), now.getMonth() + k, 15);
    if (months.includes(d.getMonth() + 1)) return iso(d);
  }
  return iso(now);
}

export function moistureStatus(theta, fc, wp) {
  if (theta == null || fc == null || wp == null) return null;
  const f = (theta - wp) / (fc - wp);
  return f < 0.4 ? "low" : f > 1.05 ? "wet" : "ok";
}
