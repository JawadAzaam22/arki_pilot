"""Verify what Open-Meteo returns for the pinned ERA5-Land model BEFORE relying on it (needs internet).

    python -m pipeline.check_weather_source --lat 35.13 --lon 36.75

Prints, for the default blend and for ERA5-Land: number of days, how many have non-null tmax/rain/ET0, and mean values. If ET0 is
missing for era5_land the pipeline falls back to Hargreaves (flagged in weather_daily.source).
"""
from __future__ import annotations

import argparse
import datetime as dt

import httpx

from pipeline.weather import ARCHIVE, DAILY


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lat", type=float, default=35.13)
    ap.add_argument("--lon", type=float, default=36.75)
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()
    end = dt.date.today() - dt.timedelta(days=10)
    start = end - dt.timedelta(days=a.days)
    for model in (None, "era5_land"):
        p = {"latitude": a.lat, "longitude": a.lon, "start_date": start.isoformat(), "end_date": end.isoformat(), "daily": DAILY, "timezone": "auto"}
        if model:
            p["models"] = model
        r = httpx.get(ARCHIVE, params=p, timeout=60)
        print(f"== model={model or 'default(best match)'}  HTTP {r.status_code}")
        if r.status_code != 200:
            print(r.text[:300])
            continue
        d = r.json()["daily"]
        for k in ("temperature_2m_max", "precipitation_sum", "et0_fao_evapotranspiration"):
            vals = [v for v in d.get(k, []) if v is not None]
            print(f"  {k}: {len(vals)}/{len(d['time'])} non-null" + (f", mean {sum(vals) / len(vals):.2f}" if vals else ""))


if __name__ == "__main__":
    main()
