import os
import requests

API_BASE_URL = os.getenv("AGRIPILOT_API_URL", "http://127.0.0.1:8000")
DEFAULT_TIMEOUT = 4


def get(endpoint: str, params: dict | None = None):
    try:
        response = requests.get(
            f"{API_BASE_URL}{endpoint}",
            params=params,
            timeout=DEFAULT_TIMEOUT,
        )
        if response.status_code == 200:
            return response.json()
        return None
    except requests.RequestException:
        return None


def post(endpoint: str, payload: dict):
    try:
        response = requests.post(
            f"{API_BASE_URL}{endpoint}",
            json=payload,
            timeout=DEFAULT_TIMEOUT,
        )
        if response.status_code in (200, 201):
            return response.json()
        return None
    except requests.RequestException:
        return None