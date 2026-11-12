import datetime as dt

import pytest


def test_month_features_interpolates_and_peaks():
    pytest.importorskip("pandas")
    from ml.train_classifier import month_features

    obs = [(dt.date(2026, m, 15), v) for m, v in [(1, .3), (2, .5), (4, .8), (5, .4)]]
    f = month_features(obs)
    assert f["ndvi_argmax_m"] == 4 and abs(f["ndvi_max"] - 0.8) < 1e-9
    assert abs(f["ndvi_m3"] - 0.65) < 1e-9
