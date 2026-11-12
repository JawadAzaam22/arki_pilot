from pyproj import Geod
from shapely.geometry import shape

_geod = Geod(ellps="WGS84")
MIN_HA, MAX_HA = 0.1, 5000.0


def polygon_stats(geojson: dict) -> dict:
    if not isinstance(geojson, dict) or geojson.get("type") != "Polygon":
        raise ValueError("الهندسة يجب أن تكون GeoJSON من نوع Polygon")
    try:
        geom = shape(geojson)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"GeoJSON غير صالح: {e}") from e
    if geom.is_empty or not geom.is_valid:
        raise ValueError("الحدود غير صالحة (تقاطع ذاتي أو فارغة)")
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        raise ValueError("الإحداثيات خارج النطاق (المطلوب: lon, lat)")
    area_m2, _ = _geod.geometry_area_perimeter(geom)
    ha = abs(area_m2) / 10_000
    if not (MIN_HA <= ha <= MAX_HA):
        raise ValueError(f"المساحة {ha:.3f} هكتار خارج المسموح ({MIN_HA}–{MAX_HA})")
    c = geom.centroid
    return {"area_ha": round(ha, 2), "centroid_lat": c.y, "centroid_lon": c.x}
