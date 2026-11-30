import streamlit as st
from components import api
from components.sections import render_main_dashboard_grid, render_map_section

st.set_page_config(
    page_title="AgriPilot — Dashboard",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

if "selected_nav" not in st.session_state:
    st.session_state.selected_nav = "dashboard"

GOVERNORATE_META = {
    "Aleppo": {"code": "aleppo", "center": (36.2021, 37.1343)},
    "Al-Hasakah": {"code": "hasakah", "center": (36.5054, 40.7429)},
    "Hama": {"code": "hama", "center": (35.1318, 36.7578)},
    "As-Suwayda": {"code": "suwayda", "center": (32.7089, 36.5695)},
    "Tartus": {"code": "tartus", "center": (34.8959, 35.8867)},
}

CROPS = ["Wheat", "Barley", "Cotton", "Lentil", "Maize"]
SOIL_TYPES = ["Loam", "Clay", "Sandy", "Silty Loam"]
STAGES = ["Pre-Season", "Early Growth & Emergence", "Flowering", "Grain Filling"]

primary_nav = [
    ("dashboard", "◔  Dashboard", "#sec-overview"),
    ("suitability", "◧  Suitability", "#sec-suitability"),
    ("irrigation", "◫  Irrigation & Kc", "#sec-irrigation"),
    ("yield", "◰  Yield & DTW", "#sec-irrigation"),
    ("fields_map", "◳  Field Map", "#sec-map"),
    ("explainability", "◈  Explainability", "#sec-explain"),
]

secondary_nav = [
    ("pipeline", "◎  Sentinel Pipeline", "#sec-explain"),
    ("calibration", "⌖  Regional Calibration", "#sec-map"),
    ("field_inputs", "⚙  Field Inputs", "#sec-map"),
]

all_nav = primary_nav + secondary_nav

# Match active button index across sidebar stButton blocks
active_idx = next(
    (i + 1 for i, (k, _, _) in enumerate(all_nav) if k == st.session_state.selected_nav),
    1,
)

st.markdown(
    f"""
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

        html, body, [class*="css"] {{
            font-family: 'Inter', sans-serif;
            direction: ltr;
            text-align: left;
        }}

        .stApp {{
            background-color: #CEDAD6;
        }}

        .main .block-container {{
            background-color: #F7F9F8;
            border-radius: 20px;
            padding-top: 0.5rem !important;
            padding-bottom: 2rem !important;
            margin-top: 0.65rem;
            margin-right: 0.75rem;
            box-shadow: 0 6px 24px rgba(17, 42, 36, 0.06);
        }}

        .gk-topbar {{
            background-color: #FFFFFF;
            border-bottom: 1px solid #ECEFF1;
            border-radius: 16px 16px 0 0;
            padding: 12px 24px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin: -0.5rem -1rem 1.2rem -1rem;
        }}

        .gk-search {{
            background: #F4F6F5;
            color: #6B7280;
            font-size: 0.85rem;
            padding: 8px 16px;
            border-radius: 8px;
            width: 290px;
        }}

        .gk-user {{
            display: flex;
            align-items: center;
            gap: 10px;
            font-size: 0.86rem;
            font-weight: 600;
            color: #111827;
        }}

        .gk-avatar {{
            width: 34px;
            height: 34px;
            border-radius: 50%;
            background: #165A4E;
            color: #FFFFFF;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: 700;
        }}

        [data-testid="stSidebar"] {{
            background: linear-gradient(180deg, #165A4E 0%, #124B41 100%);
            border-radius: 24px;
            margin: 10px 0 10px 10px;
            box-shadow: 0 8px 24px rgba(15, 58, 50, 0.14);
        }}

        [data-testid="stSidebar"] > div:first-child {{
            padding-top: 1.1rem;
            padding-left: 0.55rem;
            padding-right: 0.55rem;
        }}

        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] .stMarkdown p,
        [data-testid="stSidebar"] span {{
            color: #E2F1EE;
        }}

        [data-testid="stSidebar"] hr {{
            border-color: rgba(255, 255, 255, 0.14) !important;
            margin: 14px 10px !important;
        }}

        .ap-sb-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 4px 16px 16px 16px;
        }}

        .ap-sb-brand {{
            font-size: 1.65rem;
            font-weight: 800;
            color: #FFFFFF !important;
            letter-spacing: -0.6px;
            line-height: 1;
        }}

        .ap-sb-burger {{
            color: rgba(255, 255, 255, 0.85);
            font-size: 1.25rem;
            line-height: 1;
            user-select: none;
        }}

        .ap-sb-spacer {{
            height: 12px;
        }}

        /* Default unselected sidebar buttons */
        [data-testid="stSidebar"] div.stButton > button {{
            width: 100%;
            display: flex !important;
            justify-content: flex-start !important;
            align-items: center !important;
            text-align: left !important;
            background-color: transparent !important;
            color: #DDF0EC !important;
            border: none !important;
            border-radius: 999px !important;
            padding: 0.58rem 1.05rem !important;
            margin-bottom: 3px !important;
            font-weight: 500 !important;
            font-size: 0.91rem !important;
            box-shadow: none !important;
            transition: background-color 0.16s ease, color 0.16s ease;
        }}

        [data-testid="stSidebar"] div.stButton > button p,
        [data-testid="stSidebar"] div.stButton > button span,
        [data-testid="stSidebar"] div.stButton > button div {{
            color: inherit !important;
            font-weight: inherit !important;
            text-align: left !important;
            width: 100%;
        }}

        /* Calm aqua-mint hover on unselected buttons */
        [data-testid="stSidebar"] div.stButton > button:hover {{
            background-color: rgba(114, 214, 200, 0.18) !important;
            color: #A8ECE2 !important;
        }}

        /* Active selected button using the bright aqua-mint tone from the pie chart */
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:nth-child({active_idx + 1}) div.stButton > button,
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:nth-child({active_idx + 1}) div.stButton > button:hover {{
            background-color: #67D3C4 !important;
            color: #0B362E !important;
            font-weight: 700 !important;
        }}

        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:nth-child({active_idx + 1}) div.stButton > button p,
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:nth-child({active_idx + 1}) div.stButton > button span,
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:nth-child({active_idx + 1}) div.stButton > button div {{
            color: #0B362E !important;
            font-weight: 700 !important;
        }}

        .gk-page-title {{
            font-size: 1.55rem;
            font-weight: 700;
            color: #111827;
            margin-bottom: 12px;
        }}

        .gk-kpi {{
            background-color: #FFFFFF;
            border: 1px solid #EAEFEF;
            border-radius: 12px;
            padding: 14px 16px;
            margin-bottom: 14px;
        }}

        .gk-kpi-top {{
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 10px;
        }}

        .gk-kpi-icon {{
            width: 40px;
            height: 40px;
            border-radius: 10px;
            background: #EFF4F2;
            border: 1px solid #DCE5E1;
            color: #165A4E;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-size: 1.05rem;
            font-weight: 700;
        }}

        .gk-kpi-title {{
            font-size: 0.78rem;
            color: #6B7280;
            font-weight: 500;
        }}

        .gk-kpi-val {{
            font-size: 1.4rem;
            font-weight: 700;
            color: #111827;
            line-height: 1.2;
        }}

        .gk-kpi-sub {{
            font-size: 0.76rem;
            color: #6B7280;
        }}

        .gk-arrow-up {{ color: #165A4E; font-size: 0.9rem; }}
        .gk-arrow-amber {{ color: #6B7280; font-size: 0.9rem; }}
        .gk-accent-green {{ color: #165A4E; font-weight: 600; }}
        .gk-accent-amber {{ color: #4B5563; font-weight: 600; }}

        .gk-card {{
            background-color: #FFFFFF;
            border: 1px solid #EAEFEF;
            border-radius: 12px;
            padding: 16px 18px;
            margin-bottom: 16px;
        }}

        .gk-table-head-row {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 12px;
            margin-bottom: 12px;
        }}

        .gk-card-heading {{
            font-size: 1rem;
            font-weight: 700;
            color: #111827;
            margin-bottom: 3px;
        }}

        .gk-sub-note {{
            font-size: 0.82rem;
            color: #6B7280;
        }}

        .gk-add-btn {{
            background: #F9FAFB;
            border: 1px solid #D1D5DB;
            color: #374151 !important;
            text-decoration: none !important;
            font-size: 0.8rem;
            font-weight: 600;
            padding: 6px 12px;
            border-radius: 6px;
            white-space: nowrap;
        }}

        .gk-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 0.84rem;
        }}

        .gk-table th {{
            color: #6B7280;
            font-weight: 600;
            text-align: left;
            padding: 9px 10px;
            border-bottom: 1px solid #E5E7EB;
        }}

        .gk-table td {{
            padding: 9px 10px;
            color: #374151;
            border-bottom: 1px solid #F3F4F6;
        }}

        .gk-badge-ok {{
            background: #E6F2EE;
            color: #165A4E;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 3px 8px;
            border-radius: 999px;
        }}

        .gk-badge-warn {{
            background: #F1F3F2;
            color: #374151;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 3px 8px;
            border-radius: 999px;
        }}

        .gk-anchor {{ scroll-margin-top: 70px; }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="gk-topbar">
        <div class="gk-search">⌕  Search fields, crops, or rules...</div>
        <div class="gk-user">
            <span>◌</span>
            <span class="gk-avatar">D</span>
            <div>
                <div>Dalaa</div>
                <div style="font-size:0.72rem; color:#6B7280; font-weight:400;">Agronomy Lead</div>
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

meta = api.get("/farms/meta/catalog")
farms = api.get("/farms")
api_online = meta is not None or farms is not None

with st.sidebar:
    st.markdown(
        """
        <div class="ap-sb-header">
            <span class="ap-sb-brand">agripilot</span>
            <span class="ap-sb-burger">≡</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for idx, (nav_key, nav_label, anchor_id) in enumerate(all_nav):
        if idx == len(primary_nav):
            st.markdown('<div class="ap-sb-spacer"></div>', unsafe_allow_html=True)

        if st.button(nav_label, key=f"sb_nav_{nav_key}", use_container_width=True):
            st.session_state.selected_nav = nav_key
            st.markdown(
                f'<script>window.location.hash = "{anchor_id}";</script>',
                unsafe_allow_html=True,
            )

    st.divider()
    st.markdown("**Field Inputs**")
    field_name = st.text_input("Field Name", value="North Field - 01")
    gov = st.selectbox("Governorate", list(GOVERNORATE_META.keys()), index=0)
    soil = st.selectbox("Soil Texture", SOIL_TYPES, index=0)
    irrigated = st.toggle("Irrigated Field", value=True)
    crop = st.selectbox("Target Crop", CROPS, index=0)
    stage = st.selectbox("Phenological Stage", STAGES, index=2)
    moisture = st.slider("Soil Moisture (%)", min_value=5, max_value=80, value=24)
    ndvi_val = st.slider("NDVI", min_value=0.10, max_value=0.95, value=0.68, step=0.02)

moisture_score = max(0.05, min(1.0, (moisture - 8) / 35))
soil_score = 0.88 if soil in ["Loam", "Silty Loam"] else (0.76 if soil == "Clay" else 0.62)
rain_score = 0.85 if irrigated else (0.42 if gov in ["Aleppo", "Hama"] else 0.35)

factors = {
    "Soil Moisture": round(moisture_score, 2),
    "Soil Texture": round(soil_score, 2),
    "Water / Rainfall": round(rain_score, 2),
}
limiting_factor = min(factors, key=factors.get)
liebig_score = factors[limiting_factor]

kc_dynamic = round(0.45 + (ndvi_val * 0.85), 2)
if stage == "Flowering" and moisture < 20:
    irrigation_short = "Irrigate < 24h"
elif moisture < 25:
    irrigation_short = "Review in 48h"
else:
    irrigation_short = "Stable (4d)"

base_yield = 3.1 if crop == "Wheat" else (2.4 if crop == "Barley" else 2.8)
adj_yield = round(base_yield * (0.65 + 0.45 * liebig_score), 2)
yield_low = round(max(0.4, adj_yield - 0.30), 2)
yield_high = round(adj_yield + 0.30, 2)
dtw_confidence = min(96, max(62, int(72 + ndvi_val * 22)))

weeks = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
ndvi_series = [
    max(0.15, round(ndvi_val - 0.22, 2)),
    max(0.18, round(ndvi_val - 0.15, 2)),
    max(0.20, round(ndvi_val - 0.08, 2)),
    max(0.22, round(ndvi_val - 0.03, 2)),
    ndvi_val,
    min(0.92, round(ndvi_val + 0.03, 2)),
]

dashboard_data = {
    "api_online": api_online,
    "field_name": field_name,
    "gov": gov,
    "gov_code": GOVERNORATE_META[gov]["code"],
    "center": GOVERNORATE_META[gov]["center"],
    "soil": soil,
    "irrigated": irrigated,
    "crop": crop,
    "stage": stage,
    "moisture": moisture,
    "ndvi_val": ndvi_val,
    "factors": factors,
    "limiting_factor": limiting_factor,
    "liebig_score": liebig_score,
    "kc_dynamic": kc_dynamic,
    "irrigation_short": irrigation_short,
    "yield_low": yield_low,
    "yield_high": yield_high,
    "dtw_confidence": dtw_confidence,
    "weeks": weeks,
    "ndvi_series": ndvi_series,
}

render_main_dashboard_grid(dashboard_data)
render_map_section(dashboard_data)