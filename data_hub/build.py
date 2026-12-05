"""Local-first, five-governorate AgriPilot data hub.

This module materializes source-preserving layers. It does not silently promote
estimated, synthetic, OCR-derived, or unverified records into observed labels.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .policy import SPATIAL_EVIDENCE_PRIORITY, VARIABLE_RULES

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "data" / "external"
REFERENCE = ROOT / "data" / "reference"
OUTPUT = ROOT / "data" / "processed" / "data_hub"
GOVERNORATES = ("hama", "aleppo", "tartus", "hasakah", "suwayda")
GOV_SET = set(GOVERNORATES)

GOV_ALIASES = {
    "al-hassake": "hasakah", "al-hassakeh": "hasakah", "hasakah": "hasakah",
    "aleppo": "aleppo", "hama": "hama", "tartous": "tartus", "tartus": "tartus",
    "sweida": "suwayda", "suwayda": "suwayda", "as-sweida": "suwayda",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, encoding="utf-8-sig")


def _gov(value: Any) -> str | None:
    if pd.isna(value):
        return None
    key = str(value).strip().casefold().replace("_", "-")
    return GOV_ALIASES.get(key)


def _season_end(value: Any) -> int | None:
    if pd.isna(value):
        return None
    text = str(value).strip()
    try:
        return int(text[-4:])
    except ValueError:
        return None


def _atomic_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(temp, index=False, encoding="utf-8-sig")
    temp.replace(path)


def load_yield_input() -> pd.DataFrame:
    """Official governorate yield observations, scoped to the five target provinces."""
    base_path = EXTERNAL / "moa_crops_gov_2011_2023.csv"
    add_path = EXTERNAL / "moa_crops_gov_2014_addendum.csv"
    base = _read_csv(base_path)
    add = _read_csv(add_path)
    if base.empty:
        raise FileNotFoundError(f"Required official yield data missing: {base_path}")
    for col in base.columns:
        if col not in add.columns:
            add[col] = np.nan
    for col in add.columns:
        if col not in base.columns:
            base[col] = np.nan
    raw = pd.concat([base, add[base.columns.tolist() + [c for c in add.columns if c not in base.columns]]], ignore_index=True)
    raw["gov"] = raw["gov"].map(_gov)
    if "source_id" not in raw:
        raw["source_id"] = np.nan
    raw.loc[raw["source_id"].isna() & raw["source_page"].isna(), "source_id"] = "S17"
    raw.loc[raw["source_id"].isna() & raw["source_page"].notna(), "source_id"] = "S26"
    raw["year"] = pd.to_numeric(raw["year"], errors="coerce")
    raw = raw[raw["gov"].isin(GOV_SET) & raw["year"].notna()].copy()
    raw["year"] = raw["year"].astype(int)
    raw = raw.sort_values(["year", "gov", "crop", "source"], kind="stable")
    dup = raw.duplicated(["year", "gov", "crop"], keep=False)
    if dup.any():
        duplicates = raw.loc[dup, ["year", "gov", "crop", "source"]].to_dict("records")
        raise ValueError(f"Duplicate official yield keys in five-governorate layer: {duplicates[:10]}")
    raw["label_type"] = "official_aggregate"
    raw["source_type"] = raw.get("source_type", pd.Series(index=raw.index, dtype="object")).fillna("official_aggregate")
    raw["source_page"] = pd.to_numeric(raw.get("source_page"), errors="coerce")
    return raw.reset_index(drop=True)


def yield_arithmetic_mismatches(wide: pd.DataFrame) -> list[dict]:
    """Return observed yield/production/area inconsistencies without rewriting source values."""
    mismatches = []
    for _, row in wide.iterrows():
        for prefix in ("tot", "rf", "ir"):
            production, area, reported = [
                pd.to_numeric(row.get(f"{prefix}_{column}"), errors="coerce")
                for column in ("prod", "area", "yield")
            ]
            if pd.notna(production) and pd.notna(area) and area > 0 and pd.notna(reported):
                calculated = production / area * 1000
                if abs(calculated - reported) > max(10, 0.02 * reported):
                    mismatches.append({
                        "year": int(row["year"]),
                        "gov": row["gov"],
                        "crop": row["crop"],
                        "regime": prefix,
                        "reported_yield_kg_ha": float(reported),
                        "calculated_yield_kg_ha": round(float(calculated), 2),
                        "difference_kg_ha": round(float(calculated - reported), 2),
                        "action": "retained; flagged for source review",
                    })
    return mismatches


def load_station_layers() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return all local station values and their explicit governorate crosswalk."""
    station_base = _read_csv(EXTERNAL / "moa_rain_stations_2001_2017.csv")
    station_new = _read_csv(EXTERNAL / "moa_rain_stations_addendum_2001_2011.csv")
    mapping_base = _read_csv(EXTERNAL / "governorate_stations.csv")
    mapping_new = _read_csv(EXTERNAL / "governorate_stations_addendum.csv")
    for d in (station_base, station_new):
        if not d.empty:
            for col in ("source", "source_page", "source_type", "validation_status", "source_id"):
                if col not in d:
                    d[col] = np.nan
    all_stations = pd.concat([station_base, station_new], ignore_index=True)
    all_stations["station_key"] = all_stations["station"].astype(str).str.strip().str.casefold()
    if not all_stations.empty:
        all_stations["rainfall_mm"] = pd.to_numeric(all_stations["rainfall_mm"], errors="coerce")
        all_stations["season_year"] = all_stations["season"].map(_season_end)
        all_stations = all_stations.dropna(subset=["rainfall_mm", "season_year"])
        all_stations["season_year"] = all_stations["season_year"].astype(int)
    maps = pd.concat([mapping_base, mapping_new], ignore_index=True)
    if not maps.empty:
        maps["station_key"] = maps["station"].astype(str).str.strip().str.casefold()
        maps["gov"] = maps["gov"].map(_gov)
        maps = maps[maps["gov"].isin(GOV_SET)].drop_duplicates("station_key", keep="last")
    all_stations = all_stations.merge(maps[["station_key", "gov"]], on="station_key", how="inner")
    all_stations = all_stations[all_stations["gov"].isin(GOV_SET)].copy()
    old_mask = all_stations["source"].isna() | all_stations["source"].astype(str).str.strip().eq("")
    all_stations.loc[old_mask, "source_id"] = "S15"
    all_stations.loc[~old_mask & all_stations["source_id"].isna(), "source_id"] = "S31"
    all_stations.loc[old_mask, "source"] = "MoA station archive already present in AgriPilot"
    all_stations.loc[old_mask, "source_type"] = "station_observation"
    all_stations.loc[old_mask, "validation_status"] = "existing_project_source; legacy transcription provenance"
    all_stations["feature_eligible"] = all_stations["validation_status"].astype(str).str.contains(
        "verified", case=False, na=False
    ) | old_mask
    return all_stations.reset_index(drop=True), maps.reset_index(drop=True)


def _load_official_rain() -> pd.DataFrame:
    d = _read_csv(EXTERNAL / "moa_rainfall_gov_2013_2023.csv")
    if d.empty:
        return d
    d["gov"] = d["governorate"].map(_gov)
    d["year"] = d["season"].map(_season_end)
    d["rain_mm"] = pd.to_numeric(d["rainfall_mm"], errors="coerce")
    d = d[d["gov"].isin(GOV_SET)].dropna(subset=["year", "rain_mm"]).copy()
    d["year"] = d["year"].astype(int)
    d["rain_src"] = "moa_gauge"
    d["source_id"] = "S17"
    d["source_type"] = "official_aggregate"
    d["spatial_level"] = "governorate"
    d["feature_eligible"] = True
    d["label_eligible"] = False
    d["feature_role"] = "official_governorate_rainfall_feature"
    d["validation_status"] = "existing_project_official_source"
    return d[["gov", "year", "season", "rain_mm", "rain_src", "source_id", "source_type", "spatial_level", "feature_eligible", "label_eligible", "feature_role", "validation_status", "source"]]


def load_external_seasonal_rain() -> pd.DataFrame:
    """Seasonal sums from legacy daily archives; only five provinces and explicitly estimated."""
    rows = []
    from ml.weather_store import weather_dir
    archive_dir = weather_dir()
    for gov in GOVERNORATES:
        path = archive_dir / f"weather_{gov}.csv"
        if not path.exists():
            continue
        d = pd.read_csv(path, parse_dates=["day"])
        if d.empty or not {"day", "rain_mm"}.issubset(d.columns):
            continue
        d["rain_mm"] = pd.to_numeric(d["rain_mm"], errors="coerce")
        for year in sorted(d["day"].dt.year.dropna().unique().astype(int)):
            start, end = pd.Timestamp(year - 1, 9, 1), pd.Timestamp(year, 8, 31)
            w = d[(d["day"] >= start) & (d["day"] <= end)]
            valid = w["rain_mm"].dropna()
            if len(valid) < 330:
                continue
            rows.append({"gov": gov, "year": int(year), "season": f"{year-1}/{year}",
                         "rain_mm_raw": float(valid.sum()), "valid_daily_values": int(len(valid)),
                         "expected_days": int((end-start).days+1), "source": "Open-Meteo daily archive cached in project",
                         "source_id": "OPEN_METEO_LEGACY", "source_type": "external_gridded_estimate", "model_identity": "legacy archive; requested model not recorded",
                         "temporal_alignment": "daily timezone metadata not preserved in legacy CSV", "feature_eligible": True, "feature_role": "auxiliary_fallback_only", "label_eligible": False})
    return pd.DataFrame(rows)


def load_rainfall_feature_layer(include_unverified_candidates: bool = False) -> pd.DataFrame:
    """Source-prioritized rainfall. External estimates may be auxiliary fallback features, never labels."""
    official = _load_official_rain()
    stations, _ = load_station_layers()
    if not stations.empty:
        s = stations[stations["feature_eligible"] | include_unverified_candidates].copy()
        station = s.groupby(["gov", "season_year"], as_index=False).agg(
            rain_mm=("rainfall_mm", "mean"), station_count=("station", "nunique"),
            source=("source", lambda x: "; ".join(sorted(set(map(str, x))))),
            source_id=("source_id", lambda x: "; ".join(sorted(set(map(str, x))))),
            validation_status=("validation_status", lambda x: "; ".join(sorted(set(map(str, x))))),
            feature_eligible=("feature_eligible", "all"),
        ).rename(columns={"season_year": "year"})
        station["season"] = station["year"].map(lambda y: f"{y-1}/{y}")
        station["rain_src"] = "station_mean"
        station["source_type"] = "station_observation_aggregate"
        station["spatial_level"] = "station_group_mean"
        station["label_eligible"] = False
        station["feature_role"] = "local_station_aggregate_fallback"
    else:
        station = pd.DataFrame(columns=["gov", "year", "season", "rain_mm", "rain_src", "source_type", "spatial_level", "feature_eligible", "label_eligible", "feature_role", "source", "validation_status", "station_count"])
    parts = []
    if not official.empty:
        parts.append(official[["gov", "year", "season", "rain_mm", "rain_src", "source_id", "source_type", "spatial_level", "feature_eligible", "label_eligible", "feature_role", "validation_status", "source"]])
    if not station.empty:
        st = station[~station.set_index(["gov", "year"]).index.isin(
            official.set_index(["gov", "year"]).index if not official.empty else [])].copy()
        parts.append(st[["gov", "year", "season", "rain_mm", "rain_src", "source_id", "source_type", "spatial_level", "feature_eligible", "label_eligible", "feature_role", "validation_status", "source"]])
    selected = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    ext = load_external_seasonal_rain()
    if not ext.empty:
        if not official.empty:
            overlap = ext.merge(official[["gov", "year", "rain_mm"]], on=["gov", "year"], suffixes=("_ext", "_moa"))
            overlap = overlap[(overlap["rain_mm_raw"] > 1) & (overlap["rain_mm"] > 1)]
            if not overlap.empty:
                overlap["ratio"] = overlap["rain_mm"] / overlap["rain_mm_raw"]
                local_corr = overlap.groupby("gov")["ratio"].median()
                global_corr = float(overlap["ratio"].median())
            else:
                local_corr, global_corr = pd.Series(dtype=float), 1.0
        else:
            local_corr, global_corr = pd.Series(dtype=float), 1.0
        ext["bias_factor"] = ext["gov"].map(local_corr).fillna(global_corr)
        ext["rain_mm"] = ext["rain_mm_raw"] * ext["bias_factor"]
        ext["rain_src"] = "gridded_weather_estimate_bias_adjusted"
        ext["source_id"] = "OPEN_METEO_LEGACY"
        ext["spatial_level"] = "governorate_centroid_grid_estimate"
        ext["feature_role"] = "auxiliary_fallback_only"
        ext["label_eligible"] = False
        ext["validation_status"] = "estimated; calibrated to overlapping MoA seasonal aggregate where available; not a station measurement or label"
        ext = ext[~ext.set_index(["gov", "year"]).index.isin(selected.set_index(["gov", "year"]).index if not selected.empty else [])]
        if not ext.empty:
            parts2 = ext[["gov", "year", "season", "rain_mm", "rain_src", "source_id", "source_type", "spatial_level", "feature_eligible", "label_eligible", "feature_role", "validation_status", "source"]]
            selected = pd.concat([selected, parts2], ignore_index=True)
    if selected.empty:
        return selected
    normals = official.groupby("gov")["rain_mm"].mean() if not official.empty else pd.Series(dtype=float)
    station_normals = station.groupby("gov")["rain_mm"].mean() if not station.empty else pd.Series(dtype=float)
    selected["rain_normal"] = selected["gov"].map(normals).fillna(selected["gov"].map(station_normals))
    selected["rain_ratio"] = selected["rain_mm"] / selected["rain_normal"].replace(0, np.nan)
    selected["year"] = selected["year"].astype(int)
    selected = selected.sort_values(["gov", "year"]).drop_duplicates(["gov", "year"], keep="first")
    return selected.reset_index(drop=True)


def load_daily_environmental_sources(gov: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read cached weather + soil moisture only for an in-scope governorate."""
    if gov not in GOV_SET:
        raise ValueError(f"Governorate '{gov}' is outside configured AgriPilot scope: {GOVERNORATES}")
    from ml.weather_store import weather_dir
    archive_dir = weather_dir()
    wx_path, sm_path = archive_dir / f"weather_{gov}.csv", archive_dir / f"soilmoisture_{gov}.csv"
    wx = _read_csv(wx_path)
    sm = _read_csv(sm_path)
    if not wx.empty and "day" in wx:
        wx["day"] = pd.to_datetime(wx["day"], errors="coerce")
    if not sm.empty and "day" in sm:
        sm["day"] = pd.to_datetime(sm["day"], errors="coerce")
    return wx, sm


def build_yield_layers() -> tuple[pd.DataFrame, pd.DataFrame]:
    wide = load_yield_input()
    long_rows = []
    for r in wide.to_dict("records"):
        for regime, pref in (("total", "tot"), ("rainfed", "rf"), ("irrigated", "ir")):
            for metric, field, unit in (("yield", "yield", "kg/ha"), ("production", "prod", "tonne"), ("area", "area", "ha")):
                value = r.get(f"{pref}_{field}")
                if pd.notna(value):
                    long_rows.append({"year": r["year"], "gov": r["gov"], "crop": r["crop"], "regime": regime,
                                      "variable": metric, "value": float(value), "unit": unit,
                                      "source_type": "official_aggregate", "label_eligible": metric == "yield",
                                      "source_id": r.get("source_id"), "source": r.get("source"), "source_page": r.get("source_page"),
                                      "validation_status": r.get("validation_status", "existing_project_source")})
    return wide, pd.DataFrame(long_rows)


def materialize() -> dict:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    wide, yield_long = build_yield_layers()
    official_rain = _load_official_rain()
    station, station_map = load_station_layers()
    rain_selected = load_rainfall_feature_layer(include_unverified_candidates=False)
    weather_frames, soil_frames = [], []
    for gov in GOVERNORATES:
        wx, sm = load_daily_environmental_sources(gov)
        if not wx.empty:
            wx.insert(0, "gov", gov)
            wx.insert(1, "source_type", "external_gridded_estimate")
            wx.insert(2, "source_name", "Open-Meteo cached historical weather; model identity not preserved")
            wx.insert(3, "source_id", "OPEN_METEO_LEGACY")
            weather_frames.append(wx)
        if not sm.empty:
            sm.insert(0, "gov", gov)
            sm.insert(1, "source_type", "reanalysis_estimate")
            sm.insert(2, "source_name", "ERA5-Land via Open-Meteo; daily timezone stored as UTC in download code")
            sm.insert(3, "source_id", "ERA5_LAND_OPEN_METEO")
            soil_frames.append(sm)
    weather_all = pd.concat(weather_frames, ignore_index=True) if weather_frames else pd.DataFrame()
    soil_all = pd.concat(soil_frames, ignore_index=True) if soil_frames else pd.DataFrame()
    land = _read_csv(REFERENCE / "historical_land_use_2011_five_governorates.csv")
    agronomy = _read_csv(REFERENCE / "agronomic_guides_inventory.csv")
    source_catalog = _read_csv(REFERENCE / "data_sources_registry.csv")
    canonical_parts = []
    if not yield_long.empty:
        y = yield_long.rename(columns={"value": "raw_value", "unit": "raw_unit"}).copy()
        y["time_key"] = y["year"].astype(str)
        y["spatial_level"] = "governorate_aggregate"
        y["label_eligible"] = y["variable"].eq("yield")
        canonical_parts.append(y)
    if not rain_selected.empty:
        r = rain_selected.rename(columns={"rain_mm": "raw_value"}).copy()
        r["variable"], r["raw_unit"] = "rainfall", "mm/season"
        r["time_key"] = r["season"].astype(str)
        r["label_eligible"] = False
        canonical_parts.append(r)
    if not station.empty:
        st = station.rename(columns={"rainfall_mm": "raw_value", "season": "time_key"}).copy()
        st["variable"], st["raw_unit"] = "rainfall_station", "mm/season"
        st["source_type"] = st["source_type"].fillna("station_observation")
        st["spatial_level"] = "station"
        st["label_eligible"] = False
        canonical_parts.append(st)
    if not weather_all.empty:
        weather_vars = {"tmax_c": "degC", "tmin_c": "degC", "rain_mm": "mm/day", "et0_mm": "mm/day"}
        cols = [c for c in weather_vars if c in weather_all.columns]
        if cols:
            w = weather_all.melt(id_vars=[c for c in ("gov", "day", "source_type", "source_name", "source_id") if c in weather_all],
                                 value_vars=cols, var_name="variable", value_name="raw_value")
            w["raw_unit"] = w["variable"].map(weather_vars)
            w["time_key"] = pd.to_datetime(w["day"], errors="coerce").dt.strftime("%Y-%m-%d")
            w["source"] = w["source_name"]
            w["spatial_level"] = "governorate_centroid_grid_estimate"
            w["label_eligible"] = False
            canonical_parts.append(w)
    if not soil_all.empty:
        soil_vars = {"sm_0_7": "m3/m3", "sm_7_28": "m3/m3", "sm_28_100": "m3/m3"}
        cols = [c for c in soil_vars if c in soil_all.columns]
        if cols:
            sm = soil_all.melt(id_vars=[c for c in ("gov", "day", "source_type", "source_name", "source_id") if c in soil_all],
                               value_vars=cols, var_name="variable", value_name="raw_value")
            sm["raw_unit"] = sm["variable"].map(soil_vars)
            sm["time_key"] = pd.to_datetime(sm["day"], errors="coerce").dt.strftime("%Y-%m-%d")
            sm["source"] = sm["source_name"]
            sm["spatial_level"] = "reanalysis_grid_at_governorate_centroid"
            sm["label_eligible"] = False
            canonical_parts.append(sm)
    if not land.empty:
        lu = land.assign(crop=None, regime=None, variable=land["variable"], raw_value=land["value"], raw_unit=land["unit"]).copy()
        lu["time_key"] = lu["reference_year"].astype(str)
        lu["label_eligible"] = False
        lu["spatial_level"] = "governorate_historical_aggregate"
        canonical_parts.append(lu.rename(columns={"reference_year": "year"}))
    canonical = pd.concat(canonical_parts, ignore_index=True, sort=False) if canonical_parts else pd.DataFrame()
    if not canonical.empty:
        gov_ranks = SPATIAL_EVIDENCE_PRIORITY["governorate"]
        field_ranks = SPATIAL_EVIDENCE_PRIORITY["field"]
        canonical["priority_for_governorate_target"] = canonical["source_type"].map(gov_ranks).fillna(90).astype(int)
        canonical["priority_for_field_target"] = canonical["source_type"].map(field_ranks).fillna(90).astype(int)
        canonical["is_field_label_eligible"] = (
            canonical.get("label_eligible", pd.Series(False, index=canonical.index)).fillna(False).astype(bool)
            & canonical.get("spatial_level", pd.Series("", index=canonical.index)).astype(str).str.contains("field|plot", case=False)
            & canonical.get("source_type", pd.Series("", index=canonical.index)).astype(str).eq("verified_field_observation")
        )
    _atomic_csv(wide, OUTPUT / "yield_admin_input.csv")
    _atomic_csv(yield_long, OUTPUT / "yield_official_long.csv")
    _atomic_csv(official_rain, OUTPUT / "rainfall_governorate_official.csv")
    _atomic_csv(station, OUTPUT / "rainfall_station_local.csv")
    _atomic_csv(station_map, OUTPUT / "station_governorate_crosswalk.csv")
    _atomic_csv(rain_selected, OUTPUT / "rainfall_feature_priority.csv")
    _atomic_csv(weather_all, OUTPUT / "weather_daily_external.csv")
    _atomic_csv(soil_all, OUTPUT / "soil_moisture_daily_reanalysis.csv")
    _atomic_csv(land, OUTPUT / "historical_land_use_2011.csv")
    _atomic_csv(agronomy, OUTPUT / "agronomy_guides_inventory.csv")
    _atomic_csv(source_catalog, OUTPUT / "source_catalog.csv")
    _atomic_csv(canonical, OUTPUT / "canonical_observations.csv")
    key_dup = int(wide.duplicated(["year", "gov", "crop"]).sum()) if not wide.empty else 0
    mismatch = yield_arithmetic_mismatches(wide)
    source_files = [EXTERNAL / x for x in ["moa_crops_gov_2011_2023.csv", "moa_crops_gov_2014_addendum.csv", "moa_rainfall_gov_2013_2023.csv", "moa_rain_stations_2001_2017.csv", "moa_rain_stations_addendum_2001_2011.csv", "governorate_stations.csv", "governorate_stations_addendum.csv", "SOURCES.csv"]] + [REFERENCE / x for x in ["historical_land_use_2011_five_governorates.csv", "agronomy_guides_inventory.csv", "data_sources_registry.csv"]] + [ROOT / "data" / "raw" / "source_documents" / "moa_statistical_abstract_2014_scan.pdf", Path(__file__).with_name("policy.py")]
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(), "scope_governorates": list(GOVERNORATES),
        "policy": {"local_first": True,
                   "rainfall_priority": ["moa_gauge", "station_mean", "gridded_weather_estimate_bias_adjusted"],
                   "evidence_hierarchy": {"spatial": SPATIAL_EVIDENCE_PRIORITY, "variables": VARIABLE_RULES},
                   "unverified_station_candidate_used_for_features": False,
                   "external_estimates_allowed_as_auxiliary_features": True,
                   "external_estimates_are_training_labels": False,
                   "official_governorate_yield_is_field_label": False,
                   "historical_land_use_is_field_level": False,
                   "agronomy_guides_are_training_labels": False},
        "counts": {"yield_rows": int(len(wide)), "yield_long_rows": int(len(yield_long)),
                   "official_governorate_rain_rows": int(len(official_rain)), "station_rain_rows": int(len(station)),
                   "selected_rain_feature_rows": int(len(rain_selected)), "weather_daily_rows": int(len(weather_all)),
                   "soil_moisture_daily_rows": int(len(soil_all)), "historical_land_use_rows": int(len(land)),
                   "agronomy_reference_rows": int(len(agronomy)), "source_catalog_rows": int(len(source_catalog)),
                   "canonical_observations_rows": int(len(canonical))},
        "quality": {"duplicate_yield_keys": key_dup, "yield_arithmetic_mismatches": mismatch,
                    "new_station_rows_pending_visual_review": int((station.get("validation_status", pd.Series(dtype=str)).astype(str).str.contains("pending", case=False)).sum()),
                    "weather_legacy_timezone": "timezone=auto; model identity not stored in legacy raw files",
                    "soil_moisture_timezone": "UTC in downloader; verify same-day alignment before model-grade sensor fusion",
                    "land_use_unit_note": "hectares inferred from source table scale; must be checked against original PDF header",
                    "canonical_by_variable": canonical["variable"].value_counts().to_dict() if not canonical.empty else {},
                    "out_of_scope_governorates_in_materialized_layers": sorted(set(canonical.get("gov", pd.Series(dtype=str)).dropna()) - GOV_SET)},
        "source_files": [{"path": str(p.relative_to(ROOT)), "sha256": _sha256(p)} for p in source_files if p.exists()],
    }
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT / "quality_report.json").write_text(json.dumps(manifest["quality"], ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def status() -> dict:
    p = OUTPUT / "manifest.json"
    if not p.exists():
        return {"status": "not_built", "output": str(OUTPUT.relative_to(ROOT)), "scope_governorates": list(GOVERNORATES)}
    return json.loads(p.read_text(encoding="utf-8"))
