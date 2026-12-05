"""Generic CSV-to-canonical-record adapter.

This module deliberately preserves raw values and source provenance. It does not
impute missing observations or infer units, crop names, or spatial levels.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CANONICAL_FIELDS = (
    "record_id", "dataset", "source", "source_url", "observed_at", "geography",
    "spatial_level", "crop", "variable", "value", "unit", "temporal_resolution",
)


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value.replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def ingest_csv(
    source_path: str | Path,
    output_dir: str | Path,
    *,
    dataset: str,
    source: str,
    mapping: dict[str, str],
    source_url: str | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Normalize a CSV using explicit canonical-field -> source-column mapping.

    Required mapping keys: observed_at, geography, variable, value, unit.
    Optional keys: spatial_level, crop, temporal_resolution, record_id.
    """
    src = Path(source_path)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    required = {"observed_at", "geography", "variable", "value", "unit"}
    missing_map = sorted(required - set(mapping))
    if missing_map:
        raise ValueError(f"Mapping is missing required canonical fields: {', '.join(missing_map)}")

    raw_bytes = src.read_bytes()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    rows: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    with src.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        absent_columns = sorted({c for c in mapping.values() if c not in reader.fieldnames})
        if absent_columns:
            raise ValueError(f"Mapped source columns do not exist: {', '.join(absent_columns)}")
        for line_no, raw in enumerate(reader, start=2):
            item: dict[str, Any] = {k: _clean(raw.get(col)) for k, col in mapping.items()}
            item.update({"dataset": dataset, "source": source, "source_url": source_url,
                         "raw_sha256": digest, "source_file": src.name, "source_row": line_no})
            val = _number(item.get("value"))
            if val is None:
                issues.append({"row": line_no, "field": "value", "issue": "missing_or_non_numeric"})
            else:
                item["value"] = val
            for field in required - {"value"}:
                if not item.get(field):
                    issues.append({"row": line_no, "field": field, "issue": "missing_required_value"})
            stable = item.get("record_id") or hashlib.sha256(
                f"{digest}:{line_no}".encode("utf-8")).hexdigest()[:20]
            item["record_id"] = stable
            rows.append(item)

    seen: set[str] = set()
    deduped = []
    for item in rows:
        rid = str(item["record_id"])
        if rid in seen:
            issues.append({"row": item["source_row"], "field": "record_id", "issue": "duplicate_record_id"})
            continue
        seen.add(rid)
        deduped.append(item)

    if strict and issues:
        raise ValueError(f"Strict validation failed with {len(issues)} issue(s); no output written")

    target = out / f"{dataset}.jsonl"
    with target.open("w", encoding="utf-8") as handle:
        for item in deduped:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    manifest = {
        "dataset": dataset, "source": source, "source_url": source_url,
        "source_file": src.name, "raw_sha256": digest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_rows": len(rows), "canonical_rows": len(deduped),
        "issue_count": len(issues), "issues": issues,
        "mapping": mapping, "canonical_file": target.name,
        "status": "accepted" if not issues else "accepted_with_warnings",
    }
    (out / f"{dataset}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
