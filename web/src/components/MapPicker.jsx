import { useEffect, useMemo } from "react";
import L from "leaflet";
import { CircleMarker, LayersControl, MapContainer, Marker, Polygon, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { useI18n } from "../i18n.jsx";

const SAT = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

export const flatRing = (g) => (g.type === "Polygon" ? [g.coordinates] : g.coordinates).flatMap((p) => p[0]);
export const toLL = (ring) => ring.map(([x, y]) => [y, x]);

export function haversine([x1, y1], [x2, y2]) {
  const R = 6371008.8, r = Math.PI / 180;
  const a = Math.sin(((y2 - y1) * r) / 2) ** 2 + Math.cos(y1 * r) * Math.cos(y2 * r) * Math.sin(((x2 - x1) * r) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

function Clicks({ onAdd }) {
  useMapEvents({ click: (e) => onAdd([e.latlng.lng, e.latlng.lat]) });
  return null;
}
function Fit({ points, once }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(toLL(points), { padding: [30, 30], maxZoom: 17 });
    if (once) setTimeout(() => map.invalidateSize(), 50);
  }, [points.length]);
  return null;
}
const dragIcon = L.divIcon({ className: "", html: '<div style="width:16px;height:16px;border-radius:50%;background:#fff;border:3px solid #276749;box-shadow:0 1px 4px rgba(0,0,0,.4)"></div>', iconSize: [16, 16], iconAnchor: [8, 8] });
const lblIcon = (txt) => L.divIcon({ className: "", html: `<div class="seglabel">${txt}</div>`, iconSize: [0, 0] });

export default function MapPicker({ vertices = [], onAdd, onMove, geometry, thumb = false, color = "#ffd54a", children }) {
  const { t } = useI18n();
  const polys = useMemo(() => (geometry ? (geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates) : []), [geometry]);
  const pts = geometry ? flatRing(geometry) : vertices;
  const closed = vertices.length >= 3;
  const segs = useMemo(() => {
    if (!closed && vertices.length < 2) return [];
    const ring = closed ? [...vertices, vertices[0]] : vertices;
    return ring.slice(0, -1).map((a, i) => ({ mid: [(a[1] + ring[i + 1][1]) / 2, (a[0] + ring[i + 1][0]) / 2], m: haversine(a, ring[i + 1]) }));
  }, [vertices, closed]);
  const props = thumb ? { zoomControl: false, dragging: false, scrollWheelZoom: false, doubleClickZoom: false, touchZoom: false, keyboard: false, attributionControl: false } : { scrollWheelZoom: true };
  return (
    <MapContainer center={[35.0, 38.0]} zoom={7} style={{ height: "100%", width: "100%" }} {...props}>
      {thumb ? <TileLayer url={SAT} /> : (
        <LayersControl position="topright">
          <LayersControl.BaseLayer checked name={t("map_satellite")}><TileLayer attribution="Esri" url={SAT} /></LayersControl.BaseLayer>
          <LayersControl.BaseLayer name={t("map_street")}><TileLayer attribution="© OpenStreetMap" url={OSM} /></LayersControl.BaseLayer>
        </LayersControl>
      )}
      {onAdd && <Clicks onAdd={onAdd} />}
      {closed && <Polygon positions={toLL(vertices)} pathOptions={{ color, weight: 3, fillOpacity: 0.18 }} />}
      {!closed && vertices.length > 1 && <Polyline positions={toLL(vertices)} pathOptions={{ color, weight: 3 }} />}
      {vertices.map((v, i) => onMove
        ? <Marker key={i} position={[v[1], v[0]]} draggable icon={dragIcon} eventHandlers={{ dragend: (e) => { const p = e.target.getLatLng(); onMove(i, [p.lng, p.lat]); } }} />
        : <CircleMarker key={i} center={[v[1], v[0]]} radius={5} pathOptions={{ color: "#fff", fillColor: "#ffb300", fillOpacity: 1 }} />)}
      {!thumb && segs.map((s, i) => <Marker key={`s${i}`} position={s.mid} icon={lblIcon(`${s.m.toFixed(1)} ${t("meter")}`)} interactive={false} />)}
      {polys.map((p, i) => <Polygon key={i} positions={toLL(p[0])} pathOptions={{ color, weight: thumb ? 2.5 : 3, fillOpacity: 0.2 }} />)}
      <Fit points={pts} once />
      {children}
    </MapContainer>
  );
}
export { Tooltip };
