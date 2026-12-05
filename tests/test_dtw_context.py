import json

from ml.dtw_classifier import DTWCropClassifier


def _p(crop, gov, regime, soil="loam", score=0.1):
    return {
        "crop": crop,
        "series": [score] * 37,
        "ndmi_series": None,
        "source": "observed_verified",
        "contexts": [{"gov": gov, "regime": regime, "soil_texture": soil, "sowing_month": 11}],
    }


def test_dtw_uses_shared_governorate_regime_and_soil_context():
    clf = DTWCropClassifier(prototypes=[
        _p("wheat", "hama", "rainfed", "clay_loam"),
        _p("wheat", "aleppo", "irrigated"),
        _p("barley", "hama", "rainfed", "clay_loam"),
        _p("barley", "aleppo", "irrigated"),
    ])

    selected, used = clf._select_contextual_prototypes({
        "gov": "hama", "regime": "rainfed", "soil_texture": "clay_loam", "sowing_month": 11,
    })

    assert used == ["regime", "gov", "soil_texture", "sowing_month"]
    assert {(p["crop"], p["contexts"][0]["gov"]) for p in selected} == {
        ("wheat", "hama"), ("barley", "hama")
    }


def test_dtw_context_falls_back_when_it_would_remove_a_crop_class():
    clf = DTWCropClassifier(prototypes=[
        _p("wheat", "hama", "rainfed"),
        _p("wheat", "aleppo", "irrigated"),
        _p("barley", "aleppo", "rainfed"),
        _p("barley", "aleppo", "irrigated"),
    ])

    selected, used = clf._select_contextual_prototypes({"gov": "hama", "regime": "rainfed"})

    assert used == ["regime"]
    assert {p["crop"] for p in selected} == {"wheat", "barley"}
    assert len(selected) == 2


def test_legacy_marginal_context_does_not_invent_cross_product():
    clf = DTWCropClassifier(prototypes=[
        {"crop": "wheat", "series": [0.2] * 37, "regimes": ["irrigated", "rainfed"],
         "governorates": ["hama", "aleppo"]},
        {"crop": "barley", "series": [0.3] * 37, "regimes": ["irrigated", "rainfed"],
         "governorates": ["hama", "aleppo"]},
    ])

    selected, used = clf._select_contextual_prototypes({"gov": "hama", "regime": "rainfed"})

    assert used == ["regime"]
    assert len(selected) == 2


def test_classifier_drops_retired_crop_prototypes_on_load(tmp_path):
    artifact = tmp_path / "dtw.json"
    artifact.write_text(json.dumps({
        "tau": 0.03,
        "meta": {},
        "prototypes": [_p("wheat", "hama", "rainfed"), _p("olive", "tartus", "irrigated")],
    }))

    classifier = DTWCropClassifier.load(artifact)

    assert {prototype["crop"] for prototype in classifier.prototypes} == {"wheat"}
    assert not classifier.add_reference("olive", [], source="observed_verified")
