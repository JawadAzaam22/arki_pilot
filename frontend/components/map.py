import folium
from folium.plugins import Draw
from streamlit_folium import st_folium


def draw_field(center: tuple[float, float] = (36.2021, 37.1343), zoom: int = 13):
    m = folium.Map(location=center, zoom_start=zoom, tiles="CartoDB positron")
    Draw(
        export=False,
        draw_options={
            "polyline": False,
            "circle": False,
            "marker": False,
            "circlemarker": False,
            "polygon": True,
            "rectangle": True,
        },
    ).add_to(m)
    map_data = st_folium(m, height=320, width="100%", key="draw_field_map")
    if map_data and map_data.get("last_active_drawing"):
        return map_data["last_active_drawing"].get("geometry")
    return None


def show_field(geometry: dict | None = None, center: tuple[float, float] = (36.2021, 37.1343), zoom: int = 14):
    m = folium.Map(location=center, zoom_start=zoom, tiles="CartoDB positron")
    if geometry:
        folium.GeoJson(
            geometry,
            style_function=lambda _: {
                "fillColor": "#2E8B57",
                "color": "#186A35",
                "weight": 2.5,
                "fillOpacity": 0.25,
            },
        ).add_to(m)
    st_folium(m, height=320, width="100%", key="show_field_map")