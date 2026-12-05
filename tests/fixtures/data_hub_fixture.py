"""Small explicit Data Hub source files for unit tests (TEST SCAFFOLDING ONLY).

These files are written to a temporary EXTERNAL directory. They are not source data
and are never copied into data/external.
"""
from __future__ import annotations

import csv
from pathlib import Path

GOVS = ("hama", "aleppo", "tartus", "hasakah", "suwayda")
GOV_NAMES = {"hama": "Hama", "aleppo": "Aleppo", "tartus": "Tartous", "hasakah": "Hasakah", "suwayda": "Sweida"}
YIELD_COLUMNS = ["year", "gov", "crop", "tot_yield", "tot_prod", "tot_area", "rf_yield", "rf_prod", "rf_area",
                 "ir_yield", "ir_prod", "ir_area", "source"]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_local_first_fixture(external: Path) -> None:
    """Write the minimum source files used by the Data Hub and yield-admin adapters."""
    yield_rows = [
        {"year": 2020, "gov": gov, "crop": "wheat_total", "tot_yield": 2000, "tot_prod": 20000, "tot_area": 10000,
         "rf_yield": 1800, "rf_prod": 9000, "rf_area": 5000, "ir_yield": 2200, "ir_prod": 11000, "ir_area": 5000,
         "source": "test fixture"}
        for gov in GOVS
    ]
    _write_csv(external / "moa_crops_gov_2011_2023.csv", YIELD_COLUMNS, yield_rows)
    _write_csv(
        external / "moa_crops_gov_2014_addendum.csv",
        YIELD_COLUMNS + ["source_page", "source_id", "validation_status"],
        [{"year": 2014, "gov": "hama", "crop": "wheat_total", "tot_yield": 2000, "tot_prod": 20000,
          "tot_area": 10000, "rf_yield": 1800, "rf_prod": 9000, "rf_area": 5000, "ir_yield": 2200,
          "ir_prod": 11000, "ir_area": 5000, "source": "test fixture", "source_page": 50, "source_id": "S26",
          "validation_status": "visual_checked_arithmetic_passed"}],
    )

    _write_csv(
        external / "moa_rainfall_gov_2013_2023.csv",
        ["governorate", "season", "rainfall_mm", "source"],
        [{"governorate": GOV_NAMES[gov], "season": "2013/2014", "rainfall_mm": 400 + i * 10,
          "source": "test fixture gauge"} for i, gov in enumerate(GOVS)],
    )

    station_rows = []
    for i, gov in enumerate(GOVS):
        station = f"{GOV_NAMES[gov]} Test Station"
        station_rows.append({"station": station, "season": "2013-2014", "rainfall_mm": 250 + i * 5})
        station_rows.append({"station": station, "season": "2014-2015", "rainfall_mm": 300 + i * 5})
    _write_csv(external / "moa_rain_stations_2001_2017.csv", ["station", "season", "rainfall_mm"], station_rows)
    _write_csv(
        external / "moa_rain_stations_addendum_2001_2011.csv",
        ["station", "season", "rainfall_mm", "source", "source_page", "source_type", "validation_status", "source_id"],
        [{"station": "Hama Pending Station", "season": "2019-2020", "rainfall_mm": 333.0,
          "source": "test fixture", "source_page": 1, "source_type": "station_observation",
          "validation_status": "transcribed_from_extraction_table_pending_visual_review", "source_id": "S31"}],
    )
    _write_csv(
        external / "governorate_stations.csv",
        ["station", "gov", "note"],
        [{"station": f"{GOV_NAMES[gov]} Test Station", "gov": gov, "note": "test fixture crosswalk"}
         for gov in GOVS],
    )
    _write_csv(
        external / "governorate_stations_addendum.csv",
        ["station", "gov", "note", "source_page"],
        [{"station": "Hama Pending Station", "gov": "hama", "note": "test fixture crosswalk", "source_page": 1}],
    )
