import streamlit as st

from . import api


def render(expl: dict | None, key: str):
    if not expl:
        return
    if not expl.get("available", True):
        st.info(f"**{expl['action']}**\n\n{expl['reason']}")
        return
    sev = expl.get("severity")
    box = st.error if sev == "مرتفع" else st.warning if sev in ("متوسط",) or expl.get("urgency") == "مرتفع" else st.success
    box(f"### {expl['action']}")
    st.markdown(f"**لماذا؟** {expl['reason']}")
    c1, c2 = st.columns([1, 2])
    c1.metric("قوة الدليل", f"{expl['confidence_label']} ({expl['confidence']:.0%})",
              help="تعكس اكتمال وحداثة البيانات، وليست احتمالاً مُعايَراً بعد.")
    c2.markdown(f"**المصادر:** {' · '.join(expl['sources'])}")
    if expl.get("data_as_of"):
        c2.caption(f"آخر بيانات — {expl['data_as_of']}")
    with st.expander("القيود والتحفظات"):
        for lim in expl["limitations"]:
            st.markdown(f"- {lim}")
    if expl.get("details"):
        with st.expander("تفاصيل تقنية"):
            st.json(expl["details"])
    pid = expl.get("prediction_id")
    if pid:
        st.caption("هل كانت هذه التوصية مفيدة؟")
        b1, b2, _ = st.columns([1, 1, 4])
        if b1.button("👍 مفيدة", key=f"up_{key}_{pid}"):
            api.post(f"/farms/predictions/{pid}/feedback", {"useful": True})
            st.toast("شكراً — سُجّل ردّك")
        if b2.button("👎 غير مفيدة", key=f"dn_{key}_{pid}"):
            api.post(f"/farms/predictions/{pid}/feedback", {"useful": False})
            st.toast("شكراً — سُجّل ردّك")
