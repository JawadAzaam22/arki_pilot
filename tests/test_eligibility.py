"""R1/R4/R5 tests that need no web stack: eligibility rules, soil helper, restricted simulation."""
import pytest

from app.services import soils
from ml import eligibility


def test_rainfed_maize_and_cotton_are_not_recommended_everywhere():
    for gov in ("hasakah", "aleppo", "hama", "suwayda", "tartus"):
        for crop in ("maize", "cotton"):
            assert eligibility.evaluate(crop, gov, irrigated=False)["status"] == "not_recommended"


def test_irrigated_maize_is_allowed_and_reason_is_written():
    e = eligibility.evaluate("maize", "hama", irrigated=True)
    assert e["status"] == "suitable" and e["reason_ar"] and e["basis"]


def test_marginal_primary_zone_is_risky_not_forbidden():
    e = eligibility.evaluate("wheat", "hasakah", irrigated=False)
    assert e["status"] == "risky" and "هامشي" in e["reason_ar"]


def test_unknown_governorate_means_no_restriction():
    e = eligibility.evaluate("wheat", None, irrigated=False)
    assert e["status"] == "unknown" and eligibility.prior_weight("wheat", None) == 1.0
    assert eligibility.allowed_modes("wheat", None) == [False, True]


def test_prior_weight_ordering():
    assert eligibility.PRIOR_WEIGHT["suitable"] > eligibility.PRIOR_WEIGHT["risky"] > eligibility.PRIOR_WEIGHT["not_recommended"]


def test_soil_helper_validates_features():
    assert soils.clean_features(["saline", "calcareous", "saline"]) == "calcareous,saline"
    with pytest.raises(ValueError):
        soils.clean_features(["moon_dust"])
    assert {o["key"] for o in soils.soil_options()} == set(soils.SOIL_INFO)
    assert all(o["name_ar"] and o["hint_ar"] for o in soils.soil_options())


def test_every_crop_in_catalog_has_eligibility_rules():
    from ml.common import crops
    for k in crops():
        r = eligibility._rules(k)
        assert r.get("basis") and {"rainfed", "irrigated"} <= set(r), k
