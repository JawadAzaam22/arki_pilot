"""Clip Sentinel-2 bands to a farm and calculate cloud-masked indices."""
from __future__ import annotations

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.mask import mask
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_geom


# SCL classes rejected for vegetation-index calculations:
# 0 no data, 1 saturated/defective, 3 cloud shadow, 7 unclassified,
# 8 medium cloud, 9 high cloud, 10 cirrus, 11 snow/ice.
INVALID_SCL = (0, 1, 3, 7, 8, 9, 10, 11)


def _read_on_reference_grid(asset_href: str, reference, geometry_projected: dict,
                            resampling: Resampling) -> np.ma.MaskedArray:
    """Read a band aligned to B08's grid, then crop to the farm polygon."""
    with rasterio.open(asset_href) as source:
        with WarpedVRT(
            source,
            crs=reference.crs,
            transform=reference.transform,
            width=reference.width,
            height=reference.height,
            resampling=resampling,
        ) as vrt:
            data, _ = mask(
                vrt,
                [geometry_projected],
                crop=True,
                filled=False,
            )
    return data[0]


def calculate_indices(item, geometry: dict, min_valid_fraction: float = 0.5):
    """Return field-average NDVI/NDMI and valid-pixel fraction for one scene.

    B08 (10 m) defines the output grid. B11 and SCL (20 m) are resampled
    onto that grid; SCL uses nearest-neighbour, reflectance uses bilinear.
    """
    required = ("B04", "B08", "B11", "SCL")
    missing = [key for key in required if key not in item.assets]
    if missing:
        raise ValueError(f"Sentinel item {item.id} is missing assets: {missing}")

    with rasterio.open(item.assets["B08"].href) as reference:
        geometry_projected = transform_geom(
            "EPSG:4326", reference.crs, geometry
        )
        nir_crop, output_transform = mask(
            reference,
            [geometry_projected],
            crop=True,
            filled=False,
        )
        nir = nir_crop[0]

        red = _read_on_reference_grid(
            item.assets["B04"].href, reference, geometry_projected,
            Resampling.bilinear,
        )
        swir = _read_on_reference_grid(
            item.assets["B11"].href, reference, geometry_projected,
            Resampling.bilinear,
        )
        scl = _read_on_reference_grid(
            item.assets["SCL"].href, reference, geometry_projected,
            Resampling.nearest,
        )

    arrays = (nir, red, swir, scl)
    shapes = {array.shape for array in arrays}
    if len(shapes) != 1:
        raise ValueError(f"Band alignment failed for item {item.id}: {shapes}")

    nir_data = np.ma.asarray(nir, dtype=np.float32).filled(np.nan)
    red_data = np.ma.asarray(red, dtype=np.float32).filled(np.nan)
    swir_data = np.ma.asarray(swir, dtype=np.float32).filled(np.nan)
    scl_data = np.asarray(scl.filled(0), dtype=np.uint8)

    inside_farm = geometry_mask(
        [geometry_projected],
        out_shape=nir_data.shape,
        transform=output_transform,
        invert=True,
    )
    valid = inside_farm.copy()
    for array in arrays:
        valid &= ~np.ma.getmaskarray(array)
    valid &= np.isfinite(nir_data) & np.isfinite(red_data) & np.isfinite(swir_data)
    valid &= (nir_data > 0) & (red_data > 0) & (swir_data > 0)
    valid &= ~np.isin(scl_data, INVALID_SCL)

    ndvi_denominator = nir_data + red_data
    ndmi_denominator = nir_data + swir_data
    valid &= (ndvi_denominator != 0) & (ndmi_denominator != 0)

    total_pixels = int(inside_farm.sum())
    valid_pixels = int(valid.sum())
    valid_fraction = valid_pixels / total_pixels if total_pixels else 0.0
    if valid_fraction < min_valid_fraction or valid_pixels == 0:
        return None

    ndvi = (nir_data[valid] - red_data[valid]) / ndvi_denominator[valid]
    ndmi = (nir_data[valid] - swir_data[valid]) / ndmi_denominator[valid]

    return {
        "ndvi": float(np.mean(ndvi)),
        "ndmi": float(np.mean(ndmi)),
        "valid_fraction": float(valid_fraction),
    }
