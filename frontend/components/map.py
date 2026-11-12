import folium
from folium.plugins import Draw
from streamlit_folium import st_folium

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"


def draw_field(center: tuple[float, float]) -> dict | None:
    m = folium.Map(location=center, zoom_start=15, tiles=None)
    folium.TileLayer(tiles=ESRI, attr="Esri World Imagery", name="قمر صناعي").add_to(m)
    folium.TileLayer("OpenStreetMap", name="خريطة").add_to(m)
    Draw(export=False, draw_options={"polygon": True, "rectangle": True, "polyline": False, "circle": False,
                                      "marker": False, "circlemarker": False}).add_to(m)
    folium.LayerControl().add_to(m)
    out = st_folium(m, height=420, use_container_width=True, returned_objects=["all_drawings"])
    drawings = (out or {}).get("all_drawings") or []
    for d in reversed(drawings):
        if d.get("geometry", {}).get("type") == "Polygon":
            return d["geometry"]
    return None


def show_field(geometry: dict):
    ring = geometry["coordinates"][0]
    lat = sum(p[1] for p in ring) / len(ring)
    lon = sum(p[0] for p in ring) / len(ring)
    m = folium.Map(location=(lat, lon), zoom_start=16, tiles=None)
    folium.TileLayer(tiles=ESRI, attr="Esri World Imagery").add_to(m)
    folium.GeoJson(geometry, style_function=lambda _: {"color": "#ffcc00", "weight": 3, "fillOpacity": 0.1}).add_to(m)
    st_folium(m, height=300, use_container_width=True, returned_objects=[])
