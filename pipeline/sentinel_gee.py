from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import CropSeason, Farm, SatObservation

log = logging.getLogger("pipeline.sentinel")
S2 = "COPERNICUS/S2_SR_HARMONIZED"


def init_gee():
    import ee
    try:
        ee.Initialize(project=settings.gee_project or None)
    except Exception:  # noqa: BLE001
        ee.Authenticate()
        ee.Initialize(project=settings.gee_project or None)
    return ee


def fetch_series(geojson: dict, start: dt.date, end: dt.date, min_valid: float = 0.5) -> list[dict]:
    ee = init_gee()
    geom = ee.Geometry.Polygon(geojson["coordinates"])
    col = (ee.ImageCollection(S2).filterBounds(geom)
           .filterDate(start.isoformat(), (end + dt.timedelta(days=1)).isoformat())
           .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 70)))

    def per_image(img):
        scl = img.select("SCL")

        good = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)).And(scl.neq(11)).rename("good")
        m = img.updateMask(good)
        ndvi = m.normalizedDifference(["B8", "B4"]).rename("ndvi")
        ndmi = m.normalizedDifference(["B8", "B11"]).rename("ndmi")
        stats = ndvi.addBands(ndmi).addBands(good.toFloat()).reduceRegion(
            ee.Reducer.mean(), geom, 10, bestEffort=True, maxPixels=int(1e8))
        return ee.Feature(None, stats.set("date", img.date().format("YYYY-MM-dd")))

    feats = ee.FeatureCollection(col.map(per_image)).getInfo()["features"]
    by_date = defaultdict(list)
    for f in feats:
        p = f["properties"]
        if p.get("ndvi") is not None and (p.get("good") or 0) >= min_valid:
            by_date[p["date"]].append(p)
    out = []
    for d, ps in sorted(by_date.items()):
        out.append({"obs_date": dt.date.fromisoformat(d),
                    "ndvi": sum(p["ndvi"] for p in ps) / len(ps),
                    "ndmi": (sum(p["ndmi"] for p in ps) / len(ps)) if all(p.get("ndmi") is not None for p in ps) else None,
                    "valid_fraction": sum(p["good"] for p in ps) / len(ps)})
    return out


def refresh_farm_sat(db: Session, farm: Farm) -> int:
    today = dt.date.today()
    last = db.scalars(select(SatObservation.obs_date).where(SatObservation.farm_id == farm.id,
                                                            SatObservation.source == "sentinel-2")
                      .order_by(SatObservation.obs_date.desc())).first()
    season = db.scalars(select(CropSeason).where(CropSeason.farm_id == farm.id, CropSeason.status == "active")).first()
    if last:
        start = last + dt.timedelta(days=1)
    elif season and season.planting_date:
        start = season.planting_date - dt.timedelta(days=5)
    else:
        start = today - dt.timedelta(days=120)
    if start > today:
        return 0
    rows = fetch_series(farm.geometry, start, today)
    have = {o.obs_date for o in db.scalars(select(SatObservation).where(SatObservation.farm_id == farm.id,
                                                                        SatObservation.source == "sentinel-2"))}
    n = 0
    for r in rows:
        if r["obs_date"] not in have:
            db.add(SatObservation(farm_id=farm.id, source="sentinel-2", **r))
            n += 1
    db.commit()
    log.info("farm %s: %d new S2 observations", farm.id, n)
    return n
