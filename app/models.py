import datetime as dt
from typing import Optional

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> dt.datetime:

    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Farm(Base):
    __tablename__ = "farms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    geometry: Mapped[dict] = mapped_column(JSON)  # GeoJSON Polygon (WGS84)
    centroid_lat: Mapped[float]
    centroid_lon: Mapped[float]
    area_ha: Mapped[float]
    is_irrigated: Mapped[bool] = mapped_column(default=False)
    governorate: Mapped[Optional[str]] = mapped_column(String(50))
    soil_texture: Mapped[str] = mapped_column(String(30), default="loam")
    created_at: Mapped[dt.datetime] = mapped_column(default=_now)


class CropSeason(Base):
    __tablename__ = "crop_seasons"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"), index=True)
    crop: Mapped[str] = mapped_column(String(30))
    planting_date: Mapped[Optional[dt.date]]
    harvest_date: Mapped[Optional[dt.date]]
    status: Mapped[str] = mapped_column(String(20), default="active")
    declared_by: Mapped[str] = mapped_column(String(20), default="farmer")


class WeatherDaily(Base):
    __tablename__ = "weather_daily"
    __table_args__ = (UniqueConstraint("farm_id", "day", name="uq_weather_farm_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"), index=True)
    day: Mapped[dt.date]
    tmax_c: Mapped[Optional[float]]
    tmin_c: Mapped[Optional[float]]
    rain_mm: Mapped[Optional[float]]
    et0_mm: Mapped[Optional[float]]
    is_forecast: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(40), default="open-meteo")


class SatObservation(Base):
    __tablename__ = "sat_observations"
    __table_args__ = (UniqueConstraint("farm_id", "obs_date", "source", name="uq_sat"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"), index=True)
    obs_date: Mapped[dt.date]
    ndvi: Mapped[Optional[float]]
    ndmi: Mapped[Optional[float]]
    valid_fraction: Mapped[Optional[float]]
    source: Mapped[str] = mapped_column(String(40), default="sentinel-2")


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (Index("ix_sensor_farm_ts", "farm_id", "ts"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(60))
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"))
    ts: Mapped[dt.datetime]
    soil_moisture: Mapped[Optional[float]]
    air_temp_c: Mapped[Optional[float]]
    humidity_pct: Mapped[Optional[float]]
    rain_mm: Mapped[Optional[float]]
    source: Mapped[str] = mapped_column(String(20), default="device")


class IrrigationEvent(Base):
    __tablename__ = "irrigation_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"), index=True)
    day: Mapped[dt.date]
    mm: Mapped[float]


class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    day: Mapped[dt.date]
    model_version: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[dt.datetime] = mapped_column(default=_now)
    useful: Mapped[Optional[bool]]
    acted: Mapped[Optional[bool]]
    feedback_note: Mapped[Optional[str]] = mapped_column(String(500))
    feedback_at: Mapped[Optional[dt.datetime]]


class YieldRecord(Base):
    __tablename__ = "yield_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("crop_seasons.id"), index=True)
    predicted_t_ha: Mapped[Optional[float]]
    predicted_lo: Mapped[Optional[float]]
    predicted_hi: Mapped[Optional[float]]
    actual_t_ha: Mapped[Optional[float]]
    created_at: Mapped[dt.datetime] = mapped_column(default=_now)
