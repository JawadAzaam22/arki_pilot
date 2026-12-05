"""TEST FIXTURE ONLY -- a deterministic weather archive so unit tests can run offline.

It is NOT data: it is never read by training code (tests point AGRIPILOT_WEATHER_DIR at a temp folder) and the app never generates weather.
Smooth seasonal curves + a fixed rain calendar that differs per year, enough to exercise the planner code paths.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
from pathlib import Path


def write_fixture(dirpath: Path, govs=("hasakah", "aleppo", "hama", "suwayda", "tartus"), y0=2000, y1=2020) -> None:
    dirpath.mkdir(parents=True, exist_ok=True)
    for gi, g in enumerate(govs):
        with open(dirpath / f"weather_{g}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["day", "tmax_c", "tmin_c", "rain_mm", "et0_mm"])
            d = dt.date(y0, 1, 1)
            while d <= dt.date(y1, 12, 31):
                doy = d.timetuple().tm_yday
                s = -math.cos(2 * math.pi * (doy - 15) / 365)
                tmax = 22 + 12 * s - gi * 0.3
                tmin = tmax - 11 - 2 * s
                wet = 1 if d.month in (11, 12, 1, 2, 3, 4) else 0
                rain = 9.0 + (d.year % 5) * 2 if wet and (doy * 7 + d.year * 3 + gi) % 6 == 0 else 0.0
                w.writerow([d.isoformat(), round(tmax, 1), round(tmin, 1), rain, round(max(0.5, 3.2 + 3.4 * s), 2)])
                d += dt.timedelta(days=1)
