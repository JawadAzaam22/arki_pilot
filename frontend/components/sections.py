import streamlit as st
from components import api
from components.charts import build_ndvi_chart, build_suitability_donut
from components.explainer_card import render_explainer_card
from components.map import draw_field, show_field


def render_main_dashboard_grid(data: dict):
    st.markdown('<div id="sec-overview" class="gk-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div id="sec-suitability" class="gk-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div id="sec-irrigation" class="gk-anchor"></div>', unsafe_allow_html=True)

    top_l, top_r = st.columns([3, 1])
    with top_l:
        st.markdown('<div class="gk-page-title">Dashboard</div>', unsafe_allow_html=True)
    with top_r:
        api_status = "API Online (:8000)" if data["api_online"] else "Demo Fallback"
        st.markdown(
            f'<div style="text-align:right; padding-top:6px;"><span class="gk-badge-ok">{api_status}</span></div>',
            unsafe_allow_html=True,
        )

    k1, k2, k3, k4 = st.columns(4, gap="medium")

    with k1:
        st.markdown(
            f"""
            <div class="gk-kpi">
                <div class="gk-kpi-top">
                    <div class="gk-kpi-icon">◈</div>
                    <div>
                        <div class="gk-kpi-title">{data['crop']} Suitability</div>
                        <div class="gk-kpi-val">{data['liebig_score']:.2f} <span class="gk-arrow-up">↗</span></div>
                    </div>
                </div>
                <div class="gk-kpi-sub"><span class="gk-accent-amber">Limiting:</span> {data['limiting_factor']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with k2:
        st.markdown(
            f"""
            <div class="gk-kpi">
                <div class="gk-kpi-top">
                    <div class="gk-kpi-icon">◫</div>
                    <div>
                        <div class="gk-kpi-title">Irrigation (Kc {data['kc_dynamic']})</div>
                        <div class="gk-kpi-val" style="font-size:1.15rem;">{data['irrigation_short']} <span class="gk-arrow-amber">↝</span></div>
                    </div>
                </div>
                <div class="gk-kpi-sub"><span class="gk-accent-amber">Moisture:</span> {data['moisture']}% • NDVI {data['ndvi_val']:.2f}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with k3:
        st.markdown(
            f"""
            <div class="gk-kpi">
                <div class="gk-kpi-top">
                    <div class="gk-kpi-icon">◰</div>
                    <div>
                        <div class="gk-kpi-title">Expected Yield</div>
                        <div class="gk-kpi-val" style="font-size:1.25rem;">{data['yield_low']}–{data['yield_high']} <span class="gk-arrow-up">↗</span></div>
                    </div>
                </div>
                <div class="gk-kpi-sub"><span class="gk-accent-green">90% CI</span> Conformal Band</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with k4:
        st.markdown(
            f"""
            <div class="gk-kpi">
                <div class="gk-kpi-top">
                    <div class="gk-kpi-icon">◎</div>
                    <div>
                        <div class="gk-kpi-title">DTW Match</div>
                        <div class="gk-kpi-val">{data['dtw_confidence']}% <span class="gk-arrow-up">↗</span></div>
                    </div>
                </div>
                <div class="gk-kpi-sub"><span class="gk-accent-green">{data['gov']}</span> • {data['stage']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    c_left, c_right = st.columns([1.68, 1], gap="medium")
    with c_left:
        st.markdown('<div class="gk-card">', unsafe_allow_html=True)
        st.plotly_chart(
            build_ndvi_chart(data["weeks"], data["ndvi_series"], data["field_name"], data["gov"]),
            use_container_width=True,
            config={"displayModeBar": False},
        )
        st.markdown("</div>", unsafe_allow_html=True)

    with c_right:
        st.markdown('<div class="gk-card">', unsafe_allow_html=True)
        st.plotly_chart(
            build_suitability_donut(data["factors"]),
            use_container_width=True,
            config={"displayModeBar": False},
        )
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown('<div id="sec-explain" class="gk-anchor"></div>', unsafe_allow_html=True)
    render_explainer_card(
        crop=data["crop"],
        stage=data["stage"],
        gov=data["gov"],
        limiting_factor=data["limiting_factor"],
        liebig_score=data["liebig_score"],
        kc_dynamic=data["kc_dynamic"],
        ndvi_val=data["ndvi_val"],
        moisture=data["moisture"],
        yield_low=data["yield_low"],
        yield_high=data["yield_high"],
        factors=data["factors"],
    )


def render_map_section(data: dict):
    st.markdown('<div id="sec-map" class="gk-anchor"></div>', unsafe_allow_html=True)
    m_left, m_right = st.columns([1.68, 1], gap="medium")

    with m_left:
        st.markdown('<div class="gk-card">', unsafe_allow_html=True)
        st.markdown('<div class="gk-card-heading">Field Boundary Map</div>', unsafe_allow_html=True)
        drawn_geom = draw_field(center=data["center"])
        st.markdown("</div>", unsafe_allow_html=True)

    with m_right:
        st.markdown('<div class="gk-card">', unsafe_allow_html=True)
        st.markdown('<div class="gk-card-heading">Field Summary & Save</div>', unsafe_allow_html=True)
        st.markdown(
            f"""
            <table class="gk-table" style="margin-bottom:14px;">
                <tbody>
                    <tr><td>Field</td><td><strong>{data['field_name']}</strong></td></tr>
                    <tr><td>Governorate</td><td><strong>{data['gov']}</strong></td></tr>
                    <tr><td>Soil Texture</td><td><strong>{data['soil']}</strong></td></tr>
                    <tr><td>Water Regime</td><td><strong>{'Irrigated' if data['irrigated'] else 'Rainfed'}</strong></td></tr>
                </tbody>
            </table>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Save Field", type="primary", disabled=drawn_geom is None, use_container_width=True):
            payload = {
                "name": data["field_name"],
                "geometry": drawn_geom,
                "is_irrigated": data["irrigated"],
                "governorate": data["gov_code"],
                "soil_texture": data["soil"].lower().replace(" ", "_"),
            }
            res = api.post("/farms", payload)
            if res:
                st.success(f"Saved ({res.get('area_ha', 'N/A')} ha)")
            else:
                st.session_state["saved_geom"] = drawn_geom
                st.info("Saved in current session.")
        st.markdown("</div>", unsafe_allow_html=True)

    if st.session_state.get("saved_geom"):
        st.markdown('<div class="gk-card">', unsafe_allow_html=True)
        st.markdown('<div class="gk-card-heading">Registered Field Preview</div>', unsafe_allow_html=True)
        show_field(st.session_state["saved_geom"], center=data["center"])
        st.markdown("</div>", unsafe_allow_html=True)