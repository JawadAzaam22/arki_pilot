import datetime as dt

import httpx

from app.services.catalog import all_regions


def annual_rain(lat: float, lon: float, y0: int, y1: int) -> float:
    r = httpx.get("https://archive-api.open-meteo.com/v1/archive", timeout=60, params={
        "latitude": lat, "longitude": lon, "start_date": f"{y0}-01-01", "end_date": f"{y1}-12-31",
        "daily": "precipitation_sum", "timezone": "auto"})
    r.raise_for_status()
    vals = [v or 0.0 for v in r.json()["daily"]["precipitation_sum"]]
    return sum(vals) / (y1 - y0 + 1)


if __name__ == "__main__":
    y1 = dt.date.today().year - 1
    for key, reg in all_regions().items():
        print(f"{key}: annual_rain_mm ≈ {annual_rain(reg['lat'], reg['lon'], y1 - 9, y1):.0f}")
