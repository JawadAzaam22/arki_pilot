"""Weather access adapter backed by the local-first Data Hub.

The cached daily series are external gridded estimates, not local station observations.
No weather is generated here. Only the five operational governorates are accepted.
Directory: AGRIPILOT_WEATHER_DIR if set (tests), otherwise data/external/.
"""
from __future__ import annotations

import datetime as dt
import os
from functools import lru_cache
from pathlib import Path

from .common import EXTERNAL

MIN_ANALOG_YEARS = 8


class WeatherArchiveMissing(RuntimeError):
    def __init__(self, gov: str):
        super().__init__(f"weather archive not downloaded for '{gov}' (run: python -m ml.pipeline weather)")
        self.gov = gov


def weather_dir() -> Path:
    return Path(os.environ["AGRIPILOT_WEATHER_DIR"]) if os.getenv("AGRIPILOT_WEATHER_DIR") else EXTERNAL


def path(gov: str) -> Path:
    from .data_sources import APP_GOVS
    if gov not in APP_GOVS:
        raise ValueError(f"Governorate '{gov}' is outside AgriPilot scope: {APP_GOVS}")
    return weather_dir() / f"weather_{gov}.csv"


@lru_cache(maxsize=64)
def _load(p: str, mtime: float) -> dict[dt.date, dict]:
    import pandas as pd
    gov = Path(p).stem.removeprefix("weather_")
    from data_hub.build import load_daily_environmental_sources
    df, _ = load_daily_environmental_sources(gov)
    if df.empty:
        return {}
    df["day"] = pd.to_datetime(df["day"], errors="coerce")
    return {r.day.date(): {"day": r.day.date(), "tmax_c": float(r.tmax_c), "tmin_c": float(r.tmin_c), "rain_mm": float(r.rain_mm),
                           "et0_mm": float(r.et0_mm)} for r in df.itertuples() if pd.notna(r.et0_mm)}


def has_archive(gov: str) -> bool:
    """A usable archive: a non-empty file with at least one complete row (rows without ET0 are ignored, so a file whose ET0 column is
    empty is NOT an archive)."""
    p = path(gov)
    if not p.exists() or p.stat().st_size <= 200:
        return False
    return bool(_load(str(p), p.stat().st_mtime))


def archive(gov: str) -> dict[dt.date, dict]:
    if not has_archive(gov):
        raise WeatherArchiveMissing(gov)
    p = path(gov)
    return _load(str(p), p.stat().st_mtime)


def inspect(gov: str) -> dict:
    """Plain-language health of one governorate's file (used by `python -m ml.pipeline weather-check`)."""
    import pandas as pd
    p = path(gov)
    out = {"gov": gov, "file": str(p), "exists": p.exists(), "rows": 0, "usable_rows": 0, "et0_missing": 0, "first": None, "last": None,
           "climate_years": 0, "usable": False, "problem": None}
    if not p.exists():
        out["problem"] = "file not found"
        return out
    try:
        df = pd.read_csv(p)
    except Exception as e:
        out["problem"] = f"unreadable: {e}"
        return out
    out["rows"] = int(len(df))
    if df.empty:
        out["problem"] = "file has a header only (failed download)"
        return out
    missing = [c for c in ("day", "tmax_c", "tmin_c", "rain_mm", "et0_mm") if c not in df]
    if missing:
        out["problem"] = f"missing columns: {missing} (expected day,tmax_c,tmin_c,rain_mm,et0_mm)"
        return out
    ok = df.dropna(subset=["tmax_c", "tmin_c", "rain_mm", "et0_mm"])
    out["usable_rows"], out["et0_missing"] = int(len(ok)), int(df["et0_mm"].isna().sum())
    if ok.empty:
        out["problem"] = "no complete rows (ET0 column empty: re-download without the era5_land model)"
        return out
    out["first"], out["last"] = str(ok["day"].min()), str(ok["day"].max())
    out["climate_years"] = len(analog_years(gov))
    out["usable"] = out["climate_years"] >= MIN_ANALOG_YEARS
    if not out["usable"]:
        out["problem"] = f"only {out['climate_years']} complete climate years (need {MIN_ANALOG_YEARS}); gaps in the daily series"
    return out


def agri_year_days(gov: str, year: int) -> list[dict] | None:
    """Daily rows 1 Sep `year` .. 31 Aug `year+1`, or None if the archive has gaps in that window."""
    a = archive(gov)
    d0, d1 = dt.date(year, 9, 1), dt.date(year + 1, 8, 31)
    days = [d0 + dt.timedelta(days=i) for i in range((d1 - d0).days + 1)]
    return [a[d] for d in days] if all(d in a for d in days) else None


def complete_agri_years(gov: str) -> list[int]:
    a = archive(gov)
    if not a:
        return []
    ys = sorted({d.year for d in a})
    return [y for y in range(ys[0] - 1, ys[-1] + 1) if agri_year_days(gov, y) is not None]


def analog_years(gov: str) -> list[int]:
    """Agricultural years usable as climate analogs: this year and the next must both be complete (a season spans two)."""
    ok = set(complete_agri_years(gov))
    return [y for y in sorted(ok) if y + 1 in ok]
