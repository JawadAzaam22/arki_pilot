import json

from app.services.boundary_import import parse_boundary, parse_manual_coordinates
from app.services.geo import polygon_stats


def test_geojson_feature_and_manual_coordinates():
    ring = [[36.5, 36.2], [36.51, 36.2], [36.51, 36.21], [36.5, 36.21], [36.5, 36.2]]
    feature = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    geom = parse_boundary(json.dumps(feature).encode(), "field.geojson")
    assert polygon_stats(geom)["area_ha"] > 0
    manual = parse_manual_coordinates(json.dumps(ring[:-1]))
    assert manual["coordinates"][0][0] == manual["coordinates"][0][-1]


def test_kml_import_and_multipolygon_area():
    kml = b'''<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>36.5,36.2 36.51,36.2 36.51,36.21 36.5,36.21 36.5,36.2</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>'''
    geom = parse_boundary(kml, "field.kml")
    assert geom["type"] == "Polygon"
    multi = {"type": "MultiPolygon", "coordinates": [geom["coordinates"], [[[36.52,36.2],[36.53,36.2],[36.53,36.21],[36.52,36.21],[36.52,36.2]]]]}
    assert polygon_stats(multi)["area_ha"] > polygon_stats(geom)["area_ha"]
