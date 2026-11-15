"""STAC access to Sentinel-2 L2A on Microsoft Planetary Computer."""
from __future__ import annotations

import os
from functools import lru_cache

import planetary_computer
from pystac_client import Client

STAC_URL = os.getenv(
    "STAC_API_URL",
    "https://planetarycomputer.microsoft.com/api/stac/v1",
)
COLLECTION = os.getenv("SENTINEL_COLLECTION", "sentinel-2-l2a")


@lru_cache(maxsize=1)
def get_catalog() -> Client:
    """Open the public catalog and sign asset URLs automatically."""
    return Client.open(STAC_URL, modifier=planetary_computer.sign_inplace)


def search_sentinel(
    geometry: dict,
    start_date: str,
    end_date: str,
    max_cloud: float = 30.0,
    max_items: int = 200,
):
    """Return Sentinel-2 L2A scenes intersecting a GeoJSON geometry."""
    if not 0 <= max_cloud <= 100:
        raise ValueError("max_cloud must be between 0 and 100")

    search = get_catalog().search(
        collections=[COLLECTION],
        intersects=geometry,
        datetime=f"{start_date}/{end_date}",
        query={"eo:cloud_cover": {"lt": float(max_cloud)}},
        max_items=max_items,
    )
    return list(search.items())
