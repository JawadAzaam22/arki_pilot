const BASE = import.meta.env.VITE_API_BASE || "";

async function req(path, { method = "GET", body, headers } = {}) {
  const res = await fetch(BASE + path, {
    method,
    headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {}
    const e = new Error(msg);
    e.status = res.status;
    throw e;
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("json") ? res.json() : res.text();
}

const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "")).toString();

export const api = {
  catalog: () => req("/farms/meta/catalog"),
  overview: () => req("/farms/overview"),
  summary: () => req("/farms/summary"),
  regional: (govs) => req(`/farms/meta/regional-context?governorates=${govs.join(",")}`),
  models: () => req("/ml/models"),
  anomaly: (b) => req("/ml/experimental/weather-anomaly", { method: "POST", body: b }),
  regionalMoisture: (b) => req("/ml/experimental/regional-moisture", { method: "POST", body: b }),
  cawa: (b = {}) => req("/ml/experimental/cawa-crop", { method: "POST", body: b }),
  yieldReport: () => req("/ml/yield-report"),
  dataStatus: () => req("/ml/data/status"),
  startWeather: () => req("/ml/data/weather", { method: "POST" }),
  farms: () => req("/farms"),
  farm: (id) => req(`/farms/${id}`),
  createFarm: (b) => req("/farms", { method: "POST", body: b }),
  seasons: (id) => req(`/farms/${id}/seasons`),
  createSeason: (id, b) => req(`/farms/${id}/seasons`, { method: "POST", body: b }),
  plan: (id, p) => req(`/farms/${id}/plan?${qs(p)}`),
  suggest: (p) => req(`/farms/meta/suggest-crops?${qs(p)}`),
  parseBoundary: (b) => req("/farms/meta/parse-boundary", { method: "POST", body: b }),
  soilLookup: (lat, lon) => req(`/farms/meta/soil-lookup?${qs({ lat, lon })}`),
  scope: () => req("/ml/scope"),
  analysis: (id, kind) => req(`/farms/${id}/${kind}`),
  logIrrigation: (id, b) => req(`/farms/${id}/irrigation-events`, { method: "POST", body: b }),
  harvest: (id, sid, b) => req(`/farms/${id}/seasons/${sid}/harvest`, { method: "POST", body: b }),
  sensors: (id, key) => req(`/sensors/${id}/latest?limit=30`, { headers: { "X-Device-Key": key } }),
  refreshWeather: (id) => req(`/farms/${id}/refresh-weather`, { method: "POST" }),
  refreshSatellite: (id) => req(`/farms/${id}/refresh-satellite`, { method: "POST" }),
  reportUrl: (id) => `${BASE}/farms/${id}/report.csv`,
};
