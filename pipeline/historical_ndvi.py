"""Build historical Sentinel-2 NDVI/NDMI candidates from verified field-season labels.

This performs one-time historical scene retrieval and writes candidate JSONL. It never
updates a live classifier or invents labels. Only the five AgriPilot governorates are accepted.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Callable

from ml.data_sources import APP_GOVS, _square

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "staging" / "historical_ndvi_candidates.jsonl"
ALLOWED_CROPS = {"wheat", "barley", "maize", "cotton"}
ALLOWED_REGIMES = {"rainfed", "irrigated"}
REQUIRED = {"sample_id", "gov", "crop", "agri_year", "regime", "label_type",
            "verification_status", "verification_evidence", "verifier_role"}
log = logging.getLogger("pipeline.historical_ndvi")


def _geometry(row: dict) -> dict:
    raw = (row.get("geometry_json") or "").strip()
    if raw:
        geom = json.loads(raw)
        if geom.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"{row['sample_id']}: geometry_json must be Polygon or MultiPolygon")
        if not geom.get("coordinates"):
            raise ValueError(f"{row['sample_id']}: geometry_json has no coordinates")
        return geom
    if not row.get("lat") or not row.get("lon"):
        raise ValueError(f"{row['sample_id']}: provide geometry_json or lat/lon")
    return _square(float(row["lat"]), float(row["lon"]))


def build_candidates(
    input_csv: str | Path,
    output_jsonl: str | Path = DEFAULT_OUTPUT,
    *,
    fetcher: Callable | None = None,
    min_observations: int = 20,
) -> dict:
    if fetcher is None:
        from pipeline.sentinel_pc import fetch_series as fetcher
    input_csv, output_jsonl = Path(input_csv), Path(output_jsonl)
    if not input_csv.exists():
        raise FileNotFoundError(input_csv)
    accepted, skipped, errors, seen = [], [], [], set()
    with input_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing required columns: {sorted(missing)}")
        for line_no, row in enumerate(reader, start=2):
            sid = (row.get("sample_id") or "").strip()
            try:
                if not sid or sid in seen:
                    raise ValueError("sample_id must be non-empty and unique")
                seen.add(sid)
                gov = (row.get("gov") or "").strip().casefold()
                if gov not in APP_GOVS:
                    raise ValueError(f"out-of-scope governorate: {gov}; allowed: {', '.join(APP_GOVS)}")
                crop = (row.get("crop") or "").strip().casefold()
                if crop not in ALLOWED_CROPS:
                    raise ValueError(f"unsupported crop: {crop}")
                regime = (row.get("regime") or "").strip().casefold()
                if regime not in ALLOWED_REGIMES:
                    raise ValueError(f"unsupported regime: {regime}")
                if row.get("label_type") != "observed_verified" or (row.get("verification_status") or "").casefold() != "verified":
                    skipped.append({"sample_id": sid, "reason": "label is not independently verified"})
                    continue
                if not (row.get("verification_evidence") or "").strip() or not (row.get("verifier_role") or "").strip():
                    raise ValueError("verified labels require verification_evidence and verifier_role")
                year = int(row["agri_year"])
                if year < 2015 or year >= dt.date.today().year:
                    raise ValueError("agri_year must be a completed Sentinel-2 season (2015 or later)")
                geom = _geometry(row)
                observations = fetcher(geom, dt.date(year, 9, 1), dt.date(year + 1, 8, 31))
                observations = sorted(observations, key=lambda x: x["obs_date"])
                if len(observations) < min_observations:
                    skipped.append({"sample_id": sid, "reason": f"only {len(observations)} valid satellite observations"})
                    continue
                first = (observations[0]["obs_date"] - dt.date(year, 9, 1)).days
                last = (observations[-1]["obs_date"] - dt.date(year, 9, 1)).days
                if first > 90 or last < 325:
                    skipped.append({"sample_id": sid, "reason": "not a sufficiently complete season", "first_day": first, "last_day": last})
                    continue
                obs = [[x["obs_date"].isoformat(), float(x["ndvi"]),
                        None if x.get("ndmi") is None else float(x["ndmi"])] for x in observations]
                accepted.append({
                    "sample_id": sid, "gov": gov, "agri_year": year, "crop": crop,
                    "regime": regime, "label_type": "observed_verified",
                    "verification_status": "verified", "label_source": row["verification_evidence"].strip(),
                    "verifier_role": row["verifier_role"].strip(), "obs": obs,
                    "satellite_source": "Sentinel-2 L2A via Microsoft Planetary Computer",
                    "indices": ["NDVI", "NDMI"], "spatial_level": "field_or_small_plot",
                    "geometry_source": "supplied_plot_polygon" if row.get("geometry_json") else "approximate_centroid_square",
                    "season_window": f"{year}-09-01/{year+1}-08-31",
                })
            except Exception as exc:
                errors.append({"line": line_no, "sample_id": sid, "error": str(exc)})
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=output_jsonl.name, suffix=".tmp", dir=output_jsonl.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for row in accepted:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, output_jsonl)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    report = {"accepted": len(accepted), "skipped": len(skipped), "errors": len(errors),
              "scope_governorates": list(APP_GOVS), "output": str(output_jsonl),
              "label_policy": "observed_verified + independent evidence + verified status only",
              "not_trained": True, "skipped_rows": skipped, "errors_detail": errors}
    output_jsonl.with_suffix(output_jsonl.suffix + ".report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", help="verified historical field-season inventory CSV")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--min-observations", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(build_candidates(args.input_csv, args.output, min_observations=args.min_observations),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
