"""Real data downloads (free, no API key) from the Open-Meteo archive.

Patch v0.9.1: retries for rate limits/transient errors, per-chunk checkpoints,
atomic writes, resume of already-complete chunks, and independent weather/soil
moisture outcomes. Missing data are never synthesized or silently imputed.
Weather uses the provider's default model unless OPEN_METEO_WEATHER_MODEL is set;
soil moisture requests ERA5-Land in UTC. The legacy CSV files do not record this provenance.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import os
import sys
import time
from pathlib import Path

from . import weather_store
from .common import EXTERNAL, save_json

log = logging.getLogger("ml.data_sources")
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
ARCHIVE_MODEL = os.getenv("OPEN_METEO_ARCHIVE_MODEL", "era5_land")
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration"
HOURLY_SM = "soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,soil_moisture_28_to_100cm"
FIRST_YEAR = 2001
REQUEST_ATTEMPTS = 5
SUCCESS_DELAY_SECONDS = 2.0
BACKOFF_SECONDS = (5, 15, 30, 60, 120)
APP_GOVS = ("hasakah", "aleppo", "hama", "suwayda", "tartus")
_OPTS = {"wait_quota": False}
WEATHER_MODEL = os.getenv("OPEN_METEO_WEATHER_MODEL", "")


class QuotaExceeded(RuntimeError):
    """Open-Meteo refused further requests (kind: daily | hourly | minutely). Completed chunks are already saved; re-run later to resume."""

    def __init__(self, kind: str, reason: str):
        super().__init__(f"Open-Meteo {kind} request limit reached: {reason}")
        self.kind, self.reason = kind, reason


def _quota_reason(response) -> tuple[str, str]:
    try:
        reason = str(response.json().get("reason", ""))
    except Exception:
        reason = ""
    low = reason.lower()
    kind = "daily" if "daily" in low else "hourly" if "hourly" in low else "minutely" if "minutely" in low else "unknown"
    return kind, reason or "HTTP 429"


def _seconds_to_next_hour() -> float:
    now = dt.datetime.now()
    return float(3600 - (now.minute * 60 + now.second) + 30)


def centroids() -> dict[str, tuple[float, float]]:
    """Operational centroids only; the ML/download pipeline is intentionally five-governorate scoped."""
    with open(EXTERNAL / "governorate_centroids.csv", encoding="utf-8") as f:
        rows = {r["gov"]: (float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)}
    return {g: rows[g] for g in APP_GOVS if g in rows}


def _end(y: int) -> dt.date:
    return min(dt.date(y, 12, 31), dt.date.today() - dt.timedelta(days=10))


def _request_json(client, params: dict) -> dict:
    """GET with bounded retry/backoff for 429, transient 5xx and network failures."""
    import httpx

    last_error = None
    retryable_statuses = {429, 500, 502, 503, 504}
    for attempt in range(REQUEST_ATTEMPTS):
        try:
            response = client.get(ARCHIVE, params=params)
            if response.status_code == 429:
                kind, reason = _quota_reason(response)
                if kind == "daily":
                    raise QuotaExceeded(kind, reason)
                if kind == "hourly":
                    if not _OPTS["wait_quota"]:
                        raise QuotaExceeded(kind, reason)
                    wait = _seconds_to_next_hour()
                    log.warning("Hourly limit reached; waiting %.0f s for the next hour window", wait)
                    time.sleep(wait)
                    continue
                if kind == "minutely":
                    log.warning("Minutely limit reached; waiting 65 s")
                    time.sleep(65)
                    continue
            if response.status_code in retryable_statuses:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = max(1.0, float(retry_after)) if retry_after else BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)-1)]
                except ValueError:
                    wait = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)-1)]
                last_error = httpx.HTTPStatusError(
                    f"Open-Meteo returned HTTP {response.status_code}; retry {attempt + 1}/{REQUEST_ATTEMPTS}",
                    request=response.request, response=response)
                if attempt + 1 < REQUEST_ATTEMPTS:
                    log.warning("Open-Meteo HTTP %s; waiting %.1fs before retry", response.status_code, wait)
                    time.sleep(wait)
                    continue
                raise last_error
            response.raise_for_status()
            payload = response.json()
            time.sleep(SUCCESS_DELAY_SECONDS)
            return payload
        except httpx.RequestError as exc:
            last_error = exc
            if attempt + 1 >= REQUEST_ATTEMPTS:
                raise
            wait = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)-1)]
            log.warning("Open-Meteo network error (%s); waiting %.1fs before retry", exc, wait)
            time.sleep(wait)
    if last_error:
        raise last_error
    raise RuntimeError("Open-Meteo request failed without a response")


def _read_csv(path: Path, date_col: str = "day") -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, csv.Error) as exc:
        log.warning("Could not read existing checkpoint %s: %s", path, exc)
        return []


def _atomic_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _merge_rows(old: list[dict], new: list[dict]) -> list[dict]:
    by_day = {r["day"]: r for r in old if r.get("day")}
    by_day.update({r["day"]: r for r in new if r.get("day")})
    return [by_day[d] for d in sorted(by_day)]


def fetch_weather(gov: str, y0: int, y1: int, client=None, timezone: str = "auto",
                  model: str | None = None) -> int:
    """Download daily weather in 4-year chunks; successful chunks are checkpointed immediately."""
    import httpx

    if timezone not in ("auto", "UTC"):
        raise ValueError("weather timezone must be 'auto' or 'UTC'")
    lat, lon = centroids()[gov]
    own = client is None
    client = client or httpx.Client(timeout=90)
    path = weather_store.path(gov)
    metadata_path = path.with_name(path.stem + ".metadata.json")
    selected_model = model if model is not None else WEATHER_MODEL
    if timezone == "UTC" and not selected_model:
        selected_model = "era5"
    requested_metadata = {
        "source": "Open-Meteo archive API",
        "timezone": timezone,
        "model": selected_model or "provider_default",
        "daily_variables": {
            "tmax_c": "degC",
            "tmin_c": "degC",
            "rain_mm": "mm/day",
            "et0_mm": "mm/day",
        },
    }
    if path.exists() and path.stat().st_size > 200:
        if metadata_path.exists():
            saved_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if any(saved_metadata.get(key) != value for key, value in requested_metadata.items()):
                raise ValueError(
                    f"{gov}: existing weather archive metadata does not match the requested timezone/model; "
                    "use a new AGRIPILOT_WEATHER_DIR rather than mixing daily boundaries."
                )
        elif timezone != "auto" or selected_model:
            raise ValueError(
                f"{gov}: existing weather archive has no timezone/model metadata; "
                "use an empty AGRIPILOT_WEATHER_DIR for a verified archive."
            )
    else:
        save_json(metadata_path, requested_metadata)
    rows = [r for r in _read_csv(path) if r.get("et0_mm") not in ("", None)]
    existing_days = {r.get("day") for r in rows}
    try:
        for ya in range(y0, y1 + 1, 4):
            yb = min(y1, ya + 3)
            start, end = dt.date(ya, 1, 1), _end(yb)
            if end < start:
                continue
            expected = (end - start).days + 1
            present = sum(1 for d in existing_days if d and start.isoformat() <= d <= end.isoformat())
            if present >= expected:
                log.info("%s: skipping cached weather chunk %s..%s", gov, start, end)
                continue
            params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(),
                      "end_date": end.isoformat(), "daily": DAILY, "timezone": timezone}
            if selected_model:
                params["models"] = selected_model
            d = _request_json(client, params)["daily"]
            chunk = []
            for i, day in enumerate(d["time"]):
                tx, tn = d["temperature_2m_max"][i], d["temperature_2m_min"][i]
                et0 = d["et0_fao_evapotranspiration"][i]
                if tx is None or tn is None or et0 is None:
                    continue
                rain = d["precipitation_sum"][i]
                chunk.append({"day": day, "tmax_c": tx, "tmin_c": tn,
                              "rain_mm": 0.0 if rain is None else rain, "et0_mm": et0})
            if not chunk:
                nn = {k: sum(v is not None for v in d.get(k, [])) for k in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum", "et0_fao_evapotranspiration")}
                raise ValueError(f"{gov}: the provider returned no usable daily rows for {start}..{end} (non-null counts: {nn}). "
                                 f"Model used: {selected_model or 'provider default (best_match)'}. Nothing was saved for this chunk.")
            rows = _merge_rows(rows, chunk)
            existing_days.update(r["day"] for r in chunk)
            _atomic_csv(path, ["day", "tmax_c", "tmin_c", "rain_mm", "et0_mm"], rows)
            log.info("%s: checkpointed weather through %s (%d rows)", gov, end, len(rows))
    finally:
        if own:
            client.close()
    log.info("%s: %d daily weather rows available", gov, len(rows))
    return len(rows)


def parse_soil_moisture(hourly: dict) -> list[dict]:
    """Hourly -> daily means per layer. Days with fewer than 20 valid hours are dropped."""
    import collections
    acc: dict[str, dict[str, list[float]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    keys = {"soil_moisture_0_to_7cm": "sm_0_7",
            "soil_moisture_7_to_28cm": "sm_7_28",
            "soil_moisture_28_to_100cm": "sm_28_100"}
    for i, stamp in enumerate(hourly["time"]):
        for src, dst in keys.items():
            value = hourly[src][i]
            if value is not None:
                acc[stamp[:10]][dst].append(value)
    out = []
    for day in sorted(acc):
        if all(len(acc[day][k]) >= 20 for k in keys.values()):
            out.append({"day": day, **{k: sum(acc[day][k]) / len(acc[day][k]) for k in keys.values()}})
    return out


def fetch_soil_moisture(gov: str, y0: int, y1: int, client=None) -> int:
    """Download hourly soil moisture year-by-year, checkpointing each completed year."""
    import httpx

    lat, lon = centroids()[gov]
    own = client is None
    client = client or httpx.Client(timeout=120)
    path = weather_store.weather_dir() / f"soilmoisture_{gov}.csv"
    metadata_path = path.with_name(path.stem + ".metadata.json")
    requested_metadata = {
        "source": "Open-Meteo archive API",
        "timezone": "UTC",
        "model": ARCHIVE_MODEL or "provider_default",
        "hourly_variables": {
            "sm_0_7": "m3/m3",
            "sm_7_28": "m3/m3",
            "sm_28_100": "m3/m3",
        },
        "daily_aggregation": "mean of at least 20 hourly values per UTC day",
    }
    if path.exists() and path.stat().st_size > 200:
        if metadata_path.exists():
            saved_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if any(saved_metadata.get(key) != value for key, value in requested_metadata.items()):
                raise ValueError(
                    f"{gov}: existing soil-moisture metadata does not match UTC/{ARCHIVE_MODEL}; "
                    "use a new AGRIPILOT_WEATHER_DIR rather than mixing daily boundaries."
                )
        else:
            raise ValueError(
                f"{gov}: existing soil-moisture archive has no timezone/model metadata; "
                "use an empty AGRIPILOT_WEATHER_DIR for a verified archive."
            )
    else:
        save_json(metadata_path, requested_metadata)
    rows = _read_csv(path)
    existing_days = {r.get("day") for r in rows}
    try:
        for year in range(y0, y1 + 1):
            start, end = dt.date(year, 1, 1), _end(year)
            if end < start:
                continue
            present = sum(1 for d in existing_days if d and d.startswith(f"{year}-"))
            expected = (end - start).days + 1
            if present >= int(expected * 0.90):
                log.info("%s: skipping cached soil-moisture year %s", gov, year)
                continue
            params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(),
                      "end_date": end.isoformat(), "hourly": HOURLY_SM, "timezone": "UTC"}
            if ARCHIVE_MODEL:
                params["models"] = ARCHIVE_MODEL
            hourly = _request_json(client, params)["hourly"]
            chunk = parse_soil_moisture(hourly)
            rows = _merge_rows(rows, chunk)
            existing_days.update(r["day"] for r in chunk)
            _atomic_csv(path, ["day", "sm_0_7", "sm_7_28", "sm_28_100"], rows)
            log.info("%s: checkpointed soil moisture year %s (%d daily rows)", gov, year, len(chunk))
    finally:
        if own:
            client.close()
    return len(rows)


def fetch_all(y0: int = FIRST_YEAR, y1: int | None = None, soil_moisture: bool = True, progress=None,
              govs=None, wait_quota: bool = False, weather_timezone: str = "auto",
              weather_model: str | None = None) -> dict:
    """Download only the five operational governorates. Out-of-scope requests are rejected."""
    _OPTS["wait_quota"] = bool(wait_quota)
    y1 = y1 or dt.date.today().year - 1
    known = centroids()
    if govs == "all":
        raise ValueError("Processing all Syrian governorates is disabled. Choose only the five AgriPilot governorates: " + ", ".join(APP_GOVS))
    if not govs:
        govs = list(APP_GOVS)
    bad = [g for g in govs if g not in known]
    if bad:
        raise ValueError(f"out-of-scope/unknown governorate(s): {bad}; allowed: {list(APP_GOVS)}")
    wanted = list(dict.fromkeys(govs))
    order = [g for g in APP_GOVS if g in wanted]
    out = {}
    for i, gov in enumerate(order):
        result, stop = {}, None
        try:
            result["weather_rows"] = fetch_weather(gov, y0, y1, timezone=weather_timezone, model=weather_model)
        except QuotaExceeded as exc:
            result["quota_error"], stop = str(exc), exc
        except Exception as exc:
            result["weather_error"] = str(exc)
            log.error("weather download failed for %s: %s", gov, exc)
        if soil_moisture and stop is None:
            try:
                result["soil_moisture_rows"] = fetch_soil_moisture(gov, max(y0, 2015), y1)
            except QuotaExceeded as exc:
                result["quota_error"], stop = str(exc), exc
            except Exception as exc:
                result["soil_moisture_error"] = str(exc)
                log.error("soil-moisture download failed for %s: %s", gov, exc)
        out[gov] = result or {"error": "no download result"}
        if progress:
            progress(i + 1, len(order), gov)
        if stop:
            log.error("Stopping at %s: %s. Saved data is kept; re-run the same command later to resume.", gov, stop)
            break
    return out


def _square(lat: float, lon: float, d: float = 0.0008) -> dict:
    return {"type": "Polygon", "coordinates": [[[lon-d, lat-d], [lon+d, lat-d],
            [lon+d, lat+d], [lon-d, lat+d], [lon-d, lat-d]]]}


def import_reference_points(csv_path: str) -> dict:
    """Backward-compatible entry point; writes verified historical candidates, never a live model."""
    from pipeline.historical_ndvi import build_candidates
    return build_candidates(csv_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) == 3 and sys.argv[1] == "import-points":
        print(json.dumps(import_reference_points(sys.argv[2])))
    elif len(sys.argv) == 2 and sys.argv[1] == "weather":
        print(json.dumps(fetch_all(), indent=1))
    else:
        print(__doc__)
