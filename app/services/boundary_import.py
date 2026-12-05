"""Boundary import helpers for GeoJSON, KML and manually supplied coordinates."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from typing import Any


def _polygon_from_kml(element: ET.Element) -> list[list[list[float]]]:
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    rings: list[list[list[float]]] = []
    for tag in ("outerBoundaryIs", "innerBoundaryIs"):
        for boundary in element.findall(f"k:{tag}", ns):
            node = boundary.find(".//k:coordinates", ns)
            if node is None or not (node.text or "").strip():
                continue
            ring = []
            for token in node.text.strip().split():
                parts = token.split(",")
                if len(parts) < 2:
                    continue
                ring.append([float(parts[0]), float(parts[1])])
            if len(ring) >= 4:
                if ring[0] != ring[-1]:
                    ring.append(ring[0])
                rings.append(ring)
    if not rings:
        raise ValueError("لم نعثر على حلقة حدود صالحة داخل ملف KML")
    return rings


def parse_boundary(data: bytes, filename: str) -> dict[str, Any]:
    suffix = filename.lower().rsplit(".", 1)[-1]
    if suffix in {"json", "geojson"}:
        payload = json.loads(data.decode("utf-8-sig"))
        if payload.get("type") == "Feature":
            payload = payload.get("geometry") or {}
        elif payload.get("type") == "FeatureCollection":
            geoms = [f.get("geometry") for f in payload.get("features", []) if f.get("geometry")]
            polys = []
            for geom in geoms:
                if geom.get("type") == "Polygon":
                    polys.append(geom["coordinates"])
                elif geom.get("type") == "MultiPolygon":
                    polys.extend(geom["coordinates"])
            payload = {"type": "MultiPolygon", "coordinates": polys} if len(polys) > 1 else (
                {"type": "Polygon", "coordinates": polys[0]} if polys else {})
        if payload.get("type") not in ("Polygon", "MultiPolygon"):
            raise ValueError("ملف GeoJSON يجب أن يحتوي Polygon أو MultiPolygon")
        return payload
    if suffix == "kml":
        root = ET.fromstring(data)
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        polygons = [_polygon_from_kml(p) for p in root.findall(".//k:Polygon", ns)]
        if not polygons:
            raise ValueError("ملف KML لا يحتوي مضلعاً")
        return {"type": "Polygon", "coordinates": polygons[0]} if len(polygons) == 1 else {
            "type": "MultiPolygon", "coordinates": polygons}
    raise ValueError("الصيغ المدعومة: GeoJSON وJSON وKML")


def parse_manual_coordinates(text: str) -> dict[str, Any]:
    """Accept a JSON coordinate array in GeoJSON order: [[lon, lat], ...]."""
    coords = json.loads(text)
    if not isinstance(coords, list) or len(coords) < 4:
        raise ValueError("أدخل أربع نقاط حدود على الأقل بصيغة JSON")
    ring = [[float(point[0]), float(point[1])] for point in coords]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}
