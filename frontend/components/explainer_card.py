import pandas as pd
import streamlit as st


def render_explainer_card(
    crop: str,
    stage: str,
    gov: str,
    limiting_factor: str,
    liebig_score: float,
    kc_dynamic: float,
    ndvi_val: float,
    moisture: int,
    yield_low: float,
    yield_high: float,
    factors: dict[str, float],
):
    rows = []
    for idx, (factor_name, score) in enumerate(factors.items(), start=1):
        is_lim = factor_name == limiting_factor
        rows.append(
            {
                "Factor / Rule": factor_name,
                "Rule ID": f"#AP-{idx:02d}",
                "Crop & Context": f"{crop} • {stage} ({gov})",
                "Engine / Source": "Fuzzy + Liebig / Sentinel-2",
                "Metric": f"{score:.2f} / 1.00",
                "Status": "Limiting (Liebig)" if is_lim else "Supported",
            }
        )

    rows.append(
        {
            "Factor / Rule": "Dynamic Kc & Moisture",
            "Rule ID": "#AP-KC",
            "Crop & Context": f"{crop} • {stage}",
            "Engine / Source": "NDVI-Driven Kc + Soil Moisture",
            "Metric": f"Kc {kc_dynamic} ({moisture}%)",
            "Status": "Active Rule",
        }
    )
    rows.append(
        {
            "Factor / Rule": "Conformal Yield Interval",
            "Rule ID": "#AP-CP",
            "Crop & Context": f"{crop} • {gov}",
            "Engine / Source": "Conformal Prediction (90% CI)",
            "Metric": f"{yield_low}–{yield_high} t/ha",
            "Status": "Uncertainty Band",
        }
    )

    df = pd.DataFrame(rows)

    st.markdown(
        '<div class="gk-card">'
        '<div class="gk-table-head-row">'
        "<div>"
        '<div class="gk-card-heading">Field Decision Rules &amp; Explainability</div>'
        '<div class="gk-sub-note">'
        f"Limiting factor: <strong>{limiting_factor}</strong> ({liebig_score:.2f}) • "
        f"NDVI: <strong>{ndvi_val:.2f}</strong> • Dynamic <strong>Kc = {kc_dynamic}</strong> • "
        f"Expected Yield: <strong>{yield_low}–{yield_high} t/ha</strong> (90% CI) • "
        "Explains, never decides for you — grower makes the final field decision."
        "</div>"
        "</div>"
        '<a href="#sec-map" class="gk-add-btn">+ Field Map</a>'
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
    )