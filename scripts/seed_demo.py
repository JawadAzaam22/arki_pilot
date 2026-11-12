import argparse
import datetime as dt

from sqlalchemy import select

from app.db import Base, SessionLocal, engine, init_db
from app.models import CropSeason, Farm
from app.services.catalog import all_regions
from app.services.geo import polygon_stats
from pipeline.synthetic import populate


DEMO = [
    ("hasakah", "wheat", False, "clay_loam", 55, True, True),
    ("aleppo", "barley", False, "loam", 50, False, False),
    ("hama", "maize", True, "clay", 60, False, True),
    ("suwayda", "olive", False, "clay_loam", None, False, False),
    ("tartus", "cotton", True, "loam", 70, False, False),
]


def square(lat, lon, d=0.003):
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    if a.reset:
        Base.metadata.drop_all(engine)
    init_db()
    regions = all_regions()
    with SessionLocal() as db:
        if db.scalars(select(Farm)).first():
            print("القاعدة فيها بيانات بالفعل. استخدم --reset للبذر من جديد.")
            return
        for gov, crop, irr, soil, age, dip, sensor in DEMO:
            r = regions[gov]
            geom = square(r["lat"], r["lon"])
            farm = Farm(name=f"حقل تجريبي — {r['name_ar']}", geometry=geom, is_irrigated=irr,
                        governorate=gov, soil_texture=soil, **polygon_stats(geom))
            db.add(farm)
            db.commit()
            planting = dt.date.today() - dt.timedelta(days=age) if age else None
            db.add(CropSeason(farm_id=farm.id, crop=crop, planting_date=planting))
            db.commit()
            populate(db, farm, planting or dt.date.today() - dt.timedelta(days=90), crop, stress_dip=dip, with_sensor=sensor)
            print(f"✓ {farm.name}: {crop} ({'مروي' if irr else 'بعل'}) — {farm.area_ha} هكتار")
    print("تم. شغّل: uvicorn app.main:app --reload  ثم  streamlit run frontend/app.py")


if __name__ == "__main__":
    main()
