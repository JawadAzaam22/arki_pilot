import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from components import api
from components.explainer_card import render
from components.map import draw_field, show_field

st.set_page_config(page_title="AgriPilot", page_icon="🌾", layout="wide")
st.markdown("""
<style>
html, body, .stApp, [data-testid="stSidebar"], .stMarkdown, .stTabs, .stAlert { direction: rtl; text-align: right; }
[data-testid="stMetricValue"], [data-testid="stMetricLabel"] { direction: rtl; text-align: right; }
.stTabs [role="tablist"] { direction: rtl; }
code, pre, .js-plotly-plot { direction: ltr; text-align: left; }
</style>""", unsafe_allow_html=True)

st.title("🌾 AgriPilot — مساعدك الزراعي")
st.caption("مساعد قرار زراعي: يشرح ولا يقرر عنك. كل توصية تحمل سببها ومصدرها وقيودها، والقرار النهائي لك.")

meta = api.get("/farms/meta/catalog")
farms = api.get("/farms")
if meta is None or farms is None:
    st.stop()
crops = {c["key"]: c for c in meta["crops"]}
regions = {r["key"]: r for r in meta["regions"]}
SOIL_AR = {"sand": "رملية", "sandy_loam": "رملية طميية", "loam": "طميية", "silt_loam": "غرينية طميية",
           "clay_loam": "طينية طميية", "clay": "طينية"}


NEW = "➕ أرض جديدة"
labels = {f["id"]: f"{f['name']} (#{f['id']})" for f in farms}
choice = st.sidebar.radio("أراضيك", [NEW] + list(labels), format_func=lambda x: x if x == NEW else labels[x])


def new_farm_form():
    st.subheader("إضافة أرض جديدة")
    c1, c2 = st.columns(2)
    name = c1.text_input("اسم الأرض", "أرضي")
    gov = c2.selectbox("المحافظة", list(regions), format_func=lambda k: regions[k]["name_ar"])
    irrigated = c1.checkbox("مروية؟ (إن لم تُحدَّد فهي بعلية)")
    soil = c2.selectbox("قوام التربة (تقريبي)", list(SOIL_AR), index=2, format_func=SOIL_AR.get)
    st.write("ارسم حدود أرضك على الخريطة (أداة المضلع أو المستطيل):")
    r = regions[gov]
    geom = draw_field((r["lat"], r["lon"]))
    if st.button("حفظ الأرض", type="primary", disabled=geom is None):
        res = api.post("/farms", {"name": name, "geometry": geom, "is_irrigated": irrigated,
                                  "governorate": gov, "soil_texture": soil})
        if res:
            st.success(f"تم الحفظ — المساحة {res['area_ha']} هكتار")
            st.rerun()
    if geom is None:
        st.caption("لم تُرسم حدود بعد.")


if choice == NEW:
    new_farm_form()
    st.stop()

fid = choice
farm = api.get(f"/farms/{fid}")
seasons = api.get(f"/farms/{fid}/seasons") or []
active = next((s for s in seasons if s["status"] == "active"), None)

tabs = st.tabs(["🌱 أرضي", "🧭 ملاءمة المحصول", "⚠️ الإجهاد", "💧 الري", "📈 الإنتاجية", "📡 الحساس والتحقق", "📊 المنحنيات"])

with tabs[0]:
    c1, c2 = st.columns([1, 1])
    with c1:
        st.markdown(f"**{farm['name']}** — {regions.get(farm['governorate'], {}).get('name_ar', '—')}")
        st.write(f"المساحة: {farm['area_ha']} هكتار · {'مروية' if farm['is_irrigated'] else 'بعلية'} · تربة {SOIL_AR.get(farm['soil_texture'])}")
        if active:
            st.success(f"الموسم الحالي: {crops[active['crop']]['name_ar']}"
                       + (f" — زُرع في {active['planting_date']}" if active["planting_date"] else ""))
        else:
            st.warning("لا يوجد موسم نشط. صرّح بمحصولك لتبدأ التحاليل.")
        with st.form("season"):
            crop = st.selectbox("المحصول", list(crops), format_func=lambda k: crops[k]["name_ar"])
            planting = st.date_input("تاريخ الزراعة (للمحاصيل الحقلية)", dt.date.today() - dt.timedelta(days=30),
                                     max_value=dt.date.today())
            if st.form_submit_button("تسجيل المحصول"):
                body = {"crop": crop, "planting_date": str(planting) if crops[crop]["kind"] == "field" else None}
                if api.post(f"/farms/{fid}/seasons", body):
                    api.post(f"/farms/{fid}/refresh-weather")
                    st.rerun()
        if st.button("🔄 تحديث بيانات الطقس"):
            res = api.post(f"/farms/{fid}/refresh-weather")
            if res:
                st.success(f"تم تحديث {res['rows']} يوماً")
    with c2:
        show_field(farm["geometry"])

with tabs[1]:
    r = api.get(f"/farms/{fid}/suitability")
    render(r, "suit")
    if r and r.get("ranking"):
        st.dataframe(pd.DataFrame([{"المحصول": x["name_ar"], "الدرجة": x["score"], "الأسباب": " | ".join(x["reasons"])}
                                   for x in r["ranking"]]), hide_index=True)

with tabs[2]:
    render(api.get(f"/farms/{fid}/stress"), "stress")
    st.divider()
    st.markdown("**هل المحصول المصرّح متّسق مع صور القمر الصناعي؟**")
    render(api.get(f"/farms/{fid}/crop"), "crop")

with tabs[3]:
    render(api.get(f"/farms/{fid}/irrigation"), "irr")
    with st.expander("سجّل عملية ري (تحسّن دقة الحساب)"):
        with st.form("irr_log"):
            d = st.date_input("تاريخ الري", dt.date.today(), max_value=dt.date.today())
            mm = st.number_input("الكمية التقريبية (مم)", 1.0, 300.0, 40.0, step=5.0,
                                 help="1 مم = 1 لتر لكل متر مربع. اتركها تقديرية إن لم تعرف.")
            if st.form_submit_button("حفظ") and api.post(f"/farms/{fid}/irrigation-events", {"day": str(d), "mm": mm}):
                st.success("سُجّل")

with tabs[4]:
    render(api.get(f"/farms/{fid}/yield"), "yield")
    if active:
        with st.expander("نهاية الموسم: سجّل الإنتاج الفعلي"):
            with st.form("harvest"):
                y = st.number_input("الإنتاج الفعلي (طن/هكتار)", 0.1, 50.0, 2.0, step=0.1)
                if st.form_submit_button("إنهاء الموسم وحفظ الإنتاج"):
                    res = api.post(f"/farms/{fid}/seasons/{active['id']}/harvest", {"actual_t_ha": y})
                    if res:
                        st.success(f"سُجّل. المتوقَّع كان: {res['predicted_t_ha']}")

with tabs[5]:
    render(api.get(f"/farms/{fid}/validation"), "val")
    st.caption("لإرسال قراءات حقيقية: POST /sensors/ingest مع ترويسة X-Device-Key (انظر README).")

with tabs[6]:
    ts = api.get(f"/farms/{fid}/timeseries")
    if ts:
        if ts["synthetic"]:
            st.warning("⚠️ البيانات المعروضة تجريبية (synthetic) لأغراض العرض فقط.")
        if ts["ndvi"]:
            df = pd.DataFrame(ts["ndvi"])
            fig = go.Figure()
            fig.add_scatter(x=df["day"], y=df["ndvi"], name="NDVI", mode="lines+markers")
            fig.add_scatter(x=df["day"], y=df["ndmi"], name="NDMI", mode="lines+markers")
            fig.update_layout(title="مؤشرات الغطاء النباتي", height=320)
            st.plotly_chart(fig)
        if ts["balance"]:
            b = pd.DataFrame(ts["balance"])
            fig = go.Figure()
            fig.add_scatter(x=b["day"], y=b["dr"], name="استنزاف الماء (مم)")
            fig.add_scatter(x=b["day"], y=b["raw"], name="حد الإجهاد RAW", line=dict(dash="dash"))
            fig.update_layout(title="الميزان المائي في منطقة الجذور (الأيام الأخيرة تنبؤية)", height=320)
            st.plotly_chart(fig)
        if ts["weather"]:
            w = pd.DataFrame(ts["weather"])
            fig = go.Figure()
            fig.add_bar(x=w["day"], y=w["rain"], name="مطر (مم)")
            fig.add_scatter(x=w["day"], y=w["tmax"], name="حرارة عظمى", yaxis="y2")
            fig.update_layout(title="الطقس", height=320, yaxis2=dict(overlaying="y", side="right"))
            st.plotly_chart(fig)
