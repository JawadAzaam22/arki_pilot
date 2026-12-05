"""Explain WHY the crop classifier said what it said for one field.

    python -m ml.diagnose --farm-id 3            # reads the farm's Sentinel scenes from the database
    python -m ml.diagnose --csv field.csv        # columns: date,ndvi   (ISO dates), no database needed

Prints: how many scenes and which dates the model saw, the mean NDVI, the status (ok / insufficient_season /
out_of_distribution / inconclusive), the probability and mean |NDVI| distance per class, and an NDVI table of the
field against the nearest signature of every class (so you can SEE which curve it resembled and why).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt

import numpy as np

from . import inference, registry
from .common import agri_day
from .dtw_classifier import GRID, dtw_distance
from .features import series_on_agri_grid


def _from_db(farm_id: int) -> tuple[list[tuple], str | None]:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Farm, SatObservation
    with SessionLocal() as db:
        farm = db.get(Farm, farm_id)
        today = dt.date.today()
        start = dt.date(today.year if today.month >= 9 else today.year - 1, 9, 1)
        rows = db.scalars(select(SatObservation).where(SatObservation.farm_id == farm_id, SatObservation.obs_date >= start)
                          .order_by(SatObservation.obs_date)).all()
        return [(r.obs_date, r.ndvi, r.ndmi) for r in rows if r.ndvi is not None], getattr(farm, "crop_key", None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--farm-id", type=int)
    ap.add_argument("--csv")
    ap.add_argument("--declared", help="crop the farmer declared (wheat/barley/maize/cotton)")
    a = ap.parse_args()
    if a.csv:
        obs = [(dt.date.fromisoformat(r["date"]), float(r["ndvi"]), None) for r in csv.DictReader(open(a.csv, encoding="utf-8"))]
        declared = a.declared
    elif a.farm_id:
        obs, declared = _from_db(a.farm_id)
        declared = a.declared or declared
    else:
        raise SystemExit("give --farm-id or --csv")
    clf = registry.dtw()
    if clf is None:
        raise SystemExit("DTW model not trained: train it first: python -m ml.pipeline crop")
    print(f"scenes: {len(obs)}   first: {obs[0][0]}   last: {obs[-1][0]}   (days since 1 Sep at last scene: {agri_day(obs[-1][0])})")
    print(f"NDVI  min {min(o[1] for o in obs):.2f}  mean {np.mean([o[1] for o in obs]):.2f}  max {max(o[1] for o in obs):.2f}")
    res = inference.classify_crop(obs, declared)
    if res is None:
        raise SystemExit("not enough clear scenes (need >= 3)")
    print(f"\nstatus: {res['status']}   (needs last scene >= day {inference.MIN_LAST_DAY}, distance <= {inference.MAX_DIST}, margin >= {inference.MIN_MARGIN})")
    print("class        probability   mean |NDVI| distance to nearest signature")
    for c in sorted(res["proba"], key=res["proba"].get, reverse=True):
        print(f"{c:<12} {res['proba'][c]:>8.0%}      {res['distances'].get(c, float('nan')):.3f}")
    ser, last = series_on_agri_grid(obs)
    print("\nNDVI by 10-day step since 1 Sep:  field vs nearest signature of the top-2 classes")
    top2 = sorted(res["proba"], key=res["proba"].get, reverse=True)[:2]
    near = {c: min((p for p in clf.prototypes if p["crop"] == c), key=lambda p: dtw_distance(ser, np.array(p["series"]))) for c in top2}
    print("step  field  " + "  ".join(f"{c:>8}" for c in top2))
    for i in range(0, last + 1):
        print(f"{int(GRID[i]):>4}  {ser[i]:.2f}   " + "  ".join(f"{near[c]['series'][i]:>8.2f}" for c in top2))
    if res["status"] != "ok":
        print("\nThe model refuses to name a crop in this state; the table above is only for inspection.")


if __name__ == "__main__":
    main()
