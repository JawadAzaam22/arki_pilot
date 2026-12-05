"""Soil texture lookup from SoilGrids 2.0 (ISRIC, 250 m, free REST API, no key).

Used to pre-fill the field's soil texture from its location so the farmer does not need a laboratory analysis.
SoilGrids is a *modelled* product: it is a good regional estimate, not a field measurement -- the UI says so and
lets the farmer override it. Endpoint and parameters follow the public ISRIC documentation:
https://rest.isric.org/soilgrids/v2.0/properties/query?lon=..&lat=..&property=sand&property=silt&property=clay&depth=..&value=mean
Values for sand/silt/clay come as integer g/kg (conversion factor 10 -> %).
"""
from __future__ import annotations

import httpx

SOILGRIDS = "https://rest.isric.org/soilgrids/v2.0/properties/query"
DEPTHS = ["0-5cm", "5-15cm", "15-30cm"]
PROPS = ["sand", "silt", "clay"]


class SoilLookupError(RuntimeError):
    pass


def usda_class(sand: float, silt: float, clay: float) -> str:
    """USDA texture class from sand/silt/clay percentages."""
    if silt + 1.5 * clay < 15:
        return "sand"
    if silt + 1.5 * clay >= 15 and silt + 2 * clay < 30:
        return "loamy sand"
    if clay >= 40:
        return "silty clay" if silt >= 40 else "clay"
    if clay >= 35 and sand > 45:
        return "sandy clay"
    if 27 <= clay < 40:
        return "silty clay loam" if sand <= 20 else "clay loam"
    if (7 <= clay < 20 and sand > 52 and silt + 2 * clay >= 30) or (clay < 7 and silt < 50 and silt + 2 * clay >= 30):
        return "sandy loam"
    if 20 <= clay < 35 and silt < 28 and sand > 45:
        return "sandy clay loam"
    if 7 <= clay < 27 and 28 <= silt < 50 and sand <= 52:
        return "loam"
    if silt >= 80 and clay < 12:
        return "silt"
    return "silt loam"


TO_APP = {"sand": "sand", "loamy sand": "sandy_loam", "sandy loam": "sandy_loam", "loam": "loam", "silt loam": "silt_loam",
          "silt": "silt_loam", "sandy clay loam": "clay_loam", "clay loam": "clay_loam", "silty clay loam": "clay_loam",
          "sandy clay": "clay", "silty clay": "clay", "clay": "clay"}


def parse_texture(payload: dict) -> dict:
    """Mean sand/silt/clay (%) over the requested depths from a SoilGrids properties/query response."""
    try:
        layers = payload["properties"]["layers"]
    except (KeyError, TypeError) as exc:
        raise SoilLookupError("unexpected SoilGrids response") from exc
    got: dict[str, float] = {}
    for layer in layers:
        name = layer.get("name")
        if name not in PROPS:
            continue
        factor = ((layer.get("unit_measure") or {}).get("d_factor")) or 10
        vals = [d["values"]["mean"] for d in layer.get("depths", []) if (d.get("values") or {}).get("mean") is not None]
        if vals:
            got[name] = sum(vals) / len(vals) / factor
    if set(got) != set(PROPS):
        raise SoilLookupError("SoilGrids has no texture data for this location")
    tot = sum(got.values())
    if tot <= 0:
        raise SoilLookupError("SoilGrids returned empty texture values")
    sand, silt, clay = (got[k] * 100 / tot for k in PROPS)
    cls = usda_class(sand, silt, clay)
    return {"sand_pct": round(sand, 1), "silt_pct": round(silt, 1), "clay_pct": round(clay, 1), "usda_class": cls,
            "soil_texture": TO_APP[cls]}


def fetch_texture(lat: float, lon: float, timeout: float = 25.0) -> dict:
    params = [("lon", lon), ("lat", lat)] + [("property", p) for p in PROPS] + [("depth", d) for d in DEPTHS] + [("value", "mean")]
    try:
        r = httpx.get(SOILGRIDS, params=params, timeout=timeout, headers={"User-Agent": "AgriPilot/0.4"})
        r.raise_for_status()
        out = parse_texture(r.json())
    except httpx.HTTPError as exc:
        raise SoilLookupError(f"SoilGrids unreachable: {exc.__class__.__name__}") from exc
    return {**out, "source": "SoilGrids 2.0 (ISRIC), mean of 0-30 cm", "lat": lat, "lon": lon}
