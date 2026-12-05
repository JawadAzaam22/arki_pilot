"""Regression tests for the AgriPilot v0.9.1 additive patch."""
import pandas as pd

from ml import moisture_regional


def test_train_empty_tables_returns_unavailable():
    result = moisture_regional.train([])
    assert result["status"] == "unavailable"
    assert "horizons" in result


def test_train_empty_dataframe_returns_unavailable():
    result = moisture_regional.train([pd.DataFrame()])
    assert result["status"] == "unavailable"


def test_train_nan_year_returns_unavailable():
    frame = pd.DataFrame({
        "rz": [0.2, 0.21], "sm_top": [0.2, 0.2],
        "rain_1": [0.0, 0.0], "rain_3": [0.0, 0.0],
        "rain_7": [0.0, 0.0], "rain_14": [0.0, 0.0],
        "tmax_3": [20.0, 21.0], "et0_3": [2.0, 2.1], "et0_7": [2.0, 2.1],
        "doy_sin": [0.1, 0.2], "doy_cos": [0.9, 0.8],
        "lat": [36.0, 36.0], "lon": [37.0, 37.0],
        "year": [float("nan"), float("nan")], "gov": ["aleppo", "aleppo"],
        "y3": [0.2, 0.21], "y7": [0.2, 0.21],
    })
    result = moisture_regional.train([frame])
    assert result["status"] == "unavailable"
