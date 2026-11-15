"""Fetch real Sentinel-2 L2A observations from Microsoft Planetary Computer."""
from __future__ import annotations

import datetime as dt
import logging
import os
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CropSeason, Farm, SatObservation
from .raster_processing import calculate_indices
from .stac_client import search_sentinel

log = logging.getLogger("pipeline.sentinel_pc")
SOURCE = "sentinel-2-pc"


def _item_date(item) -> dt.date:
    value = item.properties.get("datetime")
    if not value:
        raise ValueError(f"STAC item {item.id} has no datetime")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.date()


def fetch_series(
    geometry: dict,
    start: dt.date,
    end: dt.date,
    max_cloud: float | None = None,
    min_valid_fraction: float | None = None,
) -> list[dict]:
    max_cloud = max_cloud if max_cloud is not None else float(os.getenv("SENTINEL_MAX_CLOUD", "30"))
    min_valid_fraction = (
        min_valid_fraction if min_valid_fraction is not None
        else float(os.getenv("SENTINEL_MIN_VALID_FRACTION", "0.5"))
    )

    items = search_sentinel(
        geometry=geometry,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        max_cloud=max_cloud,
    )
    log.info("STAC returned %d scenes for %s to %s", len(items), start, end)

    # A farm may intersect multiple tiles on one date. Keep the scene with
    # the largest valid-pixel fraction; use lower scene cloud cover as tie-break.
    best_by_date: dict[dt.date, dict] = {}
    for item in items:
        try:
            indices = calculate_indices(
                item, geometry, min_valid_fraction=min_valid_fraction
            )
            if indices is None:
                log.info("Skipping scene %s: insufficient valid pixels", item.id)
                continue
            day = _item_date(item)
            cloud = float(item.properties.get("eo:cloud_cover", 100.0))
            candidate = {
                "obs_date": day,
                "ndvi": indices["ndvi"],
                "ndmi": indices["ndmi"],
                "valid_fraction": indices["valid_fraction"],
                "_cloud": cloud,
                "_item_id": item.id,
            }
            previous = best_by_date.get(day)
            if previous is None or (
                candidate["valid_fraction"], -candidate["_cloud"]
            ) > (
                previous["valid_fraction"], -previous["_cloud"]
            ):
                best_by_date[day] = candidate
        except Exception:
            log.exception("Failed processing Sentinel scene %s", item.id)

    output = []
    for day, row in sorted(best_by_date.items()):
        log.info(
            "Selected scene %s for %s (cloud=%.1f%%, valid=%.1f%%)",
            row["_item_id"], day, row["_cloud"], row["valid_fraction"] * 100,
        )
        output.append({key: row[key] for key in ("obs_date", "ndvi", "ndmi", "valid_fraction")})
    return output


def refresh_farm_sat(
    db: Session,
    farm: Farm,
    days_back: int | None = None,
    max_cloud: float | None = None,
) -> int:
    today = dt.date.today()
    season = db.scalars(
        select(CropSeason).where(
            CropSeason.farm_id == farm.id,
            CropSeason.status == "active",
        ).order_by(CropSeason.id.desc())
    ).first()

    if days_back is not None:
        start = today - dt.timedelta(days=days_back)
    else:
        last = db.scalars(
            select(SatObservation.obs_date).where(
                SatObservation.farm_id == farm.id,
                SatObservation.source == SOURCE,
            ).order_by(SatObservation.obs_date.desc())
        ).first()
        if last:
            start = last + dt.timedelta(days=1)
        elif season and season.planting_date:
            start = season.planting_date - dt.timedelta(days=5)
        else:
            start = today - dt.timedelta(days=120)

    if start > today:
        return 0

    rows = fetch_series(
        farm.geometry, start, today, max_cloud=max_cloud
    )
    existing_dates = set(db.scalars(
        select(SatObservation.obs_date).where(
            SatObservation.farm_id == farm.id,
            SatObservation.source == SOURCE,
        )
    ))

    inserted = 0
    for row in rows:
        if row["obs_date"] in existing_dates:
            continue
        db.add(SatObservation(
            farm_id=farm.id,
            source=SOURCE,
            **row,
        ))
        inserted += 1

    db.commit()
    log.info("Farm %s: inserted %d real Sentinel-2 observations", farm.id, inserted)
    return inserted
