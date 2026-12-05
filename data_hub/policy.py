"""Evidence selection principles for AgriPilot's five-governorate data layers.

Ranks are contextual, not a universal source-quality score. A governorate aggregate
can be best for a governorate statistic but is never promoted into a field label.
"""
from __future__ import annotations

SCOPE_GOVERNORATES = ("hama", "aleppo", "tartus", "hasakah", "suwayda")

SPATIAL_EVIDENCE_PRIORITY = {
    "governorate": {
        "official_aggregate": 1,
        "station_observation_aggregate": 2,
        "external_gridded_estimate": 3,
        "reanalysis_estimate": 3,
        "expert_prior": 4,
        "synthetic": 99,
    },
    "field": {
        "verified_field_observation": 1,
        "calibrated_sensor_observation": 1,
        "station_observation": 2,
        "satellite_derived": 3,
        "reanalysis_estimate": 4,
        "external_gridded_estimate": 4,
        "official_aggregate": 99,
        "expert_prior": 99,
        "synthetic": 99,
    },
}

VARIABLE_RULES = {
    "yield": {"field_label_sources": ["verified_field_observation"],
              "governorate_reference_sources": ["official_aggregate"],
              "never_field_label": ["official_aggregate", "synthetic", "farmer_reported"]},
    "rainfall": {"governorate_precedence": ["official_aggregate", "station_observation_aggregate", "external_gridded_estimate"],
                 "external_fallback_is_feature_only": True},
    "soil_moisture": {"field_precedence": ["calibrated_sensor_observation", "station_observation", "reanalysis_estimate"],
                      "reanalysis_is_not_field_truth": True},
    "soil_properties": {"field_precedence": ["verified_lab_sample", "official_soil_survey", "global_gridded_soil_estimate", "expert_prior"],
                        "regional_descriptions_are_priors_only": True},
    "vegetation_index": {"field_series_source": "satellite_derived",
                         "crop_training_requires": "independently verified field-season crop label",
                         "ndvi_ndmi_are_not_soil_moisture_measurements": True},
}

def evidence_priority(source_type: str | None, target_level: str) -> int:
    """Return a context-specific rank; unknown sources are kept last, not discarded."""
    return SPATIAL_EVIDENCE_PRIORITY.get(target_level, {}).get(str(source_type), 90)
