"""Skip markers for tests that genuinely need the local-only source datasets.

The MoA extracts and governorate crosswalks are intentionally not committed (see
.gitignore).  Unit tests must not depend on them; only the integration tests that
assert facts about those exact source files use these markers.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXTERNAL = ROOT / "data" / "external"

YIELD_FILES = (
    EXTERNAL / "moa_crops_gov_2011_2023.csv",
    EXTERNAL / "moa_crops_gov_2014_addendum.csv",
)
STATION_FILES = (
    EXTERNAL / "moa_rain_stations_2001_2017.csv",
    EXTERNAL / "moa_rain_stations_addendum_2001_2011.csv",
    EXTERNAL / "governorate_stations.csv",
    EXTERNAL / "governorate_stations_addendum.csv",
)
DATA_HUB_FILES = YIELD_FILES + STATION_FILES + (EXTERNAL / "moa_rainfall_gov_2013_2023.csv",)
YIELD_ADMIN_FILES = DATA_HUB_FILES + (EXTERNAL / "governorate_centroids.csv",)


def _requires(files: tuple[Path, ...], label: str):
    missing = [path for path in files if not path.exists()]
    reason = f"{label} unavailable; missing local inputs: " + ", ".join(str(p.relative_to(ROOT)) for p in missing)
    return pytest.mark.skipif(bool(missing), reason=reason)


requires_local_yield_data = _requires(YIELD_FILES, "local MoA yield datasets")
requires_local_station_data = _requires(STATION_FILES, "local MoA station datasets")
requires_local_data_hub_data = _requires(DATA_HUB_FILES, "local Data Hub datasets")
requires_local_yield_admin_data = _requires(YIELD_ADMIN_FILES, "local yield-admin datasets")
