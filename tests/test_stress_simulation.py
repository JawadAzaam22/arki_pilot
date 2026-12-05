from ml.stress_simulation import _validate_metadata


def test_stress_simulation_requires_utc_model_and_units():
    weather = {
        "timezone": "UTC",
        "model": "era5",
        "daily_variables": {
            "tmax_c": "degC",
            "tmin_c": "degC",
            "rain_mm": "mm/day",
            "et0_mm": "mm/day",
        },
    }
    moisture = {
        "timezone": "UTC",
        "model": "era5_land",
        "hourly_variables": {
            "sm_0_7": "m3/m3",
            "sm_7_28": "m3/m3",
            "sm_28_100": "m3/m3",
        },
    }

    _validate_metadata(weather, moisture)

    weather["timezone"] = "auto"
    try:
        _validate_metadata(weather, moisture)
    except ValueError as exc:
        assert "UTC ERA5" in str(exc)
    else:
        raise AssertionError("timezone=auto must not be accepted for UTC source alignment")


def test_stress_simulation_rejects_mismatched_moisture_units():
    weather = {
        "timezone": "UTC",
        "model": "era5",
        "daily_variables": {
            "tmax_c": "degC",
            "tmin_c": "degC",
            "rain_mm": "mm/day",
            "et0_mm": "mm/day",
        },
    }
    moisture = {
        "timezone": "UTC",
        "model": "era5_land",
        "hourly_variables": {
            "sm_0_7": "percent",
            "sm_7_28": "m3/m3",
            "sm_28_100": "m3/m3",
        },
    }

    try:
        _validate_metadata(weather, moisture)
    except ValueError as exc:
        assert "units" in str(exc)
    else:
        raise AssertionError("unverified soil-moisture units must not be accepted")
