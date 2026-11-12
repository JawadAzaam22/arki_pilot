import os

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")


def get(path: str, **params):
    try:
        r = httpx.get(f"{API}{path}", params=params or None, timeout=60)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as e:
        st.error(f"خطأ من الخادم ({e.response.status_code}): {e.response.text[:200]}")
    except Exception as e:  # noqa: BLE001
        st.error(f"تعذّر الاتصال بالخادم ({API}): {e}")
    return None


def post(path: str, json: dict | None = None):
    try:
        r = httpx.post(f"{API}{path}", json=json or {}, timeout=90)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as e:
        st.error(f"رُفض الطلب ({e.response.status_code}): {e.response.text[:300]}")
    except Exception as e:  # noqa: BLE001
        st.error(f"تعذّر الاتصال بالخادم ({API}): {e}")
    return None
