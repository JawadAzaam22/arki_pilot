import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, Field


class FarmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    geometry: dict
    is_irrigated: bool = False
    governorate: Optional[str] = None
    soil_texture: str = "loam"
    soil_notes: list[str] = Field(default_factory=list)


class FarmOut(BaseModel):
    id: int
    name: str
    area_ha: float
    is_irrigated: bool
    governorate: Optional[str]
    soil_texture: str
    soil_notes: Optional[str] = None
    centroid_lat: float
    centroid_lon: float
    geometry: dict
    model_config = {"from_attributes": True}


class SeasonCreate(BaseModel):
    crop: str
    planting_date: Optional[dt.date] = None
    seed_quantity: Optional[float] = Field(default=None, gt=0)
    seed_unit: Optional[Literal["kg", "kg/ha"]] = None


class SeasonOut(BaseModel):
    id: int
    farm_id: int
    crop: str
    planting_date: Optional[dt.date]
    harvest_date: Optional[dt.date]
    status: str
    seed_quantity: Optional[float] = None
    seed_unit: Optional[str] = None
    model_config = {"from_attributes": True}


class HarvestIn(BaseModel):
    actual_t_ha: float = Field(gt=0, lt=100)
    harvest_date: Optional[dt.date] = None


class SensorIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=60)
    farm_id: int
    ts: dt.datetime
    soil_moisture: Optional[float] = Field(default=None, ge=0, le=0.7)
    air_temp_c: Optional[float] = Field(default=None, ge=-30, le=60)
    humidity_pct: Optional[float] = Field(default=None, ge=0, le=100)
    rain_mm: Optional[float] = Field(default=None, ge=0, le=300)


class IrrigationIn(BaseModel):
    day: dt.date
    mm: float = Field(gt=0, le=300)


class FeedbackIn(BaseModel):
    useful: Optional[bool] = None
    acted: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=500)
    true_crop: Optional[Literal["wheat", "barley", "maize", "cotton"]] = None
    true_cause: Optional[Literal["none", "water", "heat", "frost"]] = None
