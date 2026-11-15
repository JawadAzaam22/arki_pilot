"""تشغيل خط البيانات:  python -m pipeline.run weather|sentinel|all [--farm-id N]"""
import argparse
import logging

from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import Farm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=["weather", "sentinel", "all"])
    ap.add_argument("--farm-id", type=int)
    ap.add_argument("--days-back", type=int)
    a = ap.parse_args()
    init_db()
    with SessionLocal() as db:
        q = select(Farm).order_by(Farm.id)
        if a.farm_id:
            q = q.where(Farm.id == a.farm_id)
        farms = db.scalars(q).all()
        failed = 0
        for f in farms:
            if a.task in ("weather", "all"):
                try:
                    from .weather import refresh_farm
                    refresh_farm(db, f, a.days_back)
                except Exception as e:  # noqa: BLE001
                    failed += 1
                    log.error("weather farm %s failed: %s", f.id, e)
            if a.task in ("sentinel", "all"):
                try:
                    from .sentinel_pc import refresh_farm_sat
                    refresh_farm_sat(db, f, days_back=a.days_back)
                except Exception as e:  # noqa: BLE001
                    failed += 1
                    log.error("sentinel farm %s failed: %s", f.id, e)
        log.info("done: %d farms, %d failures", len(farms), failed)
        raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
