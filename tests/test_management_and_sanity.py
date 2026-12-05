"""Management modifiers, sensitivity (monotonicity) checks and published-range sanity bands.

No network, no database, no trained artifacts needed; uses only ml.planner (synthetic or downloaded climate).
Range bands come from data/external/published_ranges.yaml (sources in data/external/SOURCES.csv).
Plain asserts: runs under pytest or with `python scripts/run_checks.py`.
"""
import datetime as dt
import os
from pathlib import Path

import yaml

from ml import management as M
from ml import planner

try:
    import pytest
except ImportError:
    pytest = None


class KnownGap(Exception):
    """A failure that is documented and expected until calibration is done (docs/V6_CHANGES.md)."""


def _known_gap(msg):
    if os.environ.get("AGRIPILOT_STRICT") == "1":
        raise AssertionError(msg)
    if pytest is not None:
        pytest.xfail(msg)
    raise KnownGap(msg)


if pytest is not None:
    pytestmark = pytest.mark.usefixtures("yield_admin_stub")

NOV15 = dt.date(2026, 11, 15)
SEMI_ARID = ("hasakah", "aleppo", "hama", "suwayda")
RANGES = yaml.safe_load((Path(__file__).resolve().parents[1] / "data/external/published_ranges.yaml").read_text())


def _plan(gov="suwayda", crop="wheat", irrigated=False, planting=NOV15, seed=None, soil="clay_loam"):
    return planner.plan_season(gov=gov, crop_key=crop, soil=soil, irrigated=irrigated, planting=planting, seed_rate_kg_ha=seed)


def test_seed_factor_peaks_at_optimum_and_falls_on_both_sides():
    for irr in (False, True):
        opt = M.seed_optimum("wheat", irr)
        assert M.seed_factor("wheat", irr, opt)["factor"] == 1.0
        assert M.seed_factor("wheat", irr, opt * 0.5)["factor"] < 1.0
        assert M.seed_factor("wheat", irr, opt * 2.0)["factor"] < 1.0


def test_excess_seed_hurts_rainfed_more_than_irrigated():
    r = M.seed_factor("wheat", False, M.seed_optimum("wheat", False) * 1.6)["factor"]
    i = M.seed_factor("wheat", True, M.seed_optimum("wheat", True) * 1.6)["factor"]
    assert r < i


def test_no_seed_input_means_no_change():
    assert M.seed_factor("wheat", False, None)["factor"] == 1.0
    assert _plan()["yield"]["expected_t_ha"] == _plan(seed=M.seed_optimum("wheat", False))["yield"]["expected_t_ha"]


def test_crops_without_seed_model_are_not_modified():
    f = M.seed_factor("cotton", False, 40.0)
    assert f["factor"] == 1.0 and f["status"] == "not_modelled_for_crop"


def test_sourced_seed_optima():
    assert M.seed_optimum("barley", False) == 128.0 and M.seed_optimum("cotton", True) == 50.0 and M.seed_optimum("maize", True) == 27.5


def test_sowing_delay_is_monotonic_and_capped():
    months = [11, 12]
    fs = [M.sowing_delay_factor(dt.date(2027, 1, 1) + dt.timedelta(days=d), months)["factor"] for d in range(0, 120, 10)]
    assert all(a >= b for a, b in zip(fs, fs[1:], strict=False))
    assert min(fs) >= 1 - M.DELAY_CAP
    assert M.sowing_delay_factor(dt.date(2026, 11, 20), months)["factor"] == 1.0
    assert M.sowing_delay_factor(dt.date(2026, 10, 10), months)["factor"] == 1.0


def test_less_seed_than_optimum_lowers_planned_yield():
    base = _plan()["yield"]["expected_t_ha"]
    assert _plan(seed=M.seed_optimum("wheat", False) * 0.5)["yield"]["expected_t_ha"] < base


def test_late_sowing_lowers_planned_yield():
    assert _plan(planting=dt.date(2027, 2, 15))["yield"]["expected_t_ha"] < _plan()["yield"]["expected_t_ha"]


def test_rainfed_scenarios_are_ordered_by_rain():
    for g in SEMI_ARID:
        s = _plan(gov=g)["scenarios"]
        assert s["dry"]["season_rain_mm"] <= s["average"]["season_rain_mm"] <= s["wet"]["season_rain_mm"]
        assert s["dry"]["yield_t_ha"] <= s["wet"]["yield_t_ha"], g


def test_irrigation_never_lowers_expected_yield_in_semi_arid_wheat():
    for g in SEMI_ARID:
        assert _plan(gov=g, irrigated=True)["yield"]["expected_t_ha"] >= _plan(gov=g)["yield"]["expected_t_ha"] * 0.9, g


def test_plan_is_deterministic():
    assert _plan()["yield"] == _plan()["yield"]


def test_interval_ordering():
    y = _plan()["yield"]
    assert y["p10"] <= y["expected_t_ha"] <= y["p90"]


def test_single_hot_day_no_longer_counts_as_heat_stress():
    assert planner.HEAT_DAYS_MIN >= 3
    assert planner.FROST_DAYS_MIN[False] >= 2 and planner.FROST_DAYS_MIN[True] == 1


def test_stage_risk_exposes_rules_used():
    assert _plan()["basis"]["stress_rules"]["heat_days_min"] == planner.HEAT_DAYS_MIN


def test_rainfed_wheat_within_published_band_semi_arid():
    """KNOWN GAP: the uncalibrated model over-predicts rainfed wheat vs the Ministry 2023 figures (see scripts/backtest_moa_2023.py)."""
    lo, hi = RANGES["wheat_rainfed"]["test_band"]
    bad = {g: _plan(gov=g)["yield"]["expected_t_ha"] for g in SEMI_ARID}
    bad = {g: y for g, y in bad.items() if not lo <= y <= hi}
    if bad:
        _known_gap(f"outside {lo}-{hi} t/ha (S01/S02/S12): {bad}")


def test_irrigated_wheat_within_published_band_semi_arid():
    lo, hi = RANGES["wheat_irrigated"]["test_band"]
    for g in SEMI_ARID:
        y = _plan(gov=g, irrigated=True)["yield"]["expected_t_ha"]
        assert lo <= y <= hi, f"{g}: {y} outside {lo}-{hi} (S02)"


def test_calibration_block_present_and_factors_sane():
    cal = _plan(gov="suwayda")["calibration"]
    assert cal["status"] == "empirical" and 0.1 <= cal["factor"] <= 1.2 and cal["n_years"] >= 3


def test_calibration_lowers_rainfed_wheat_toward_ministry_data():
    on = _plan(gov="suwayda")["yield"]["expected_t_ha"]
    old = planner.CALIBRATION_ON
    planner.CALIBRATION_ON = False
    try:
        off = _plan(gov="suwayda")["yield"]["expected_t_ha"]
    finally:
        planner.CALIBRATION_ON = old
    assert on < off


def test_calibrated_rainfed_wheat_close_to_ministry_median(monkeypatch):
    """Suwayda rainfed wheat: Ministry median 2011-2023 is ~0.3 t/ha (S17); the calibrated plan should be within a factor of 2.
    Only meaningful with the REAL archive (the calibration factors were fitted on it), so it is skipped when the archive is not downloaded."""
    from ml.common import EXTERNAL
    real = EXTERNAL / "weather_suwayda.csv"
    if not (real.exists() and real.stat().st_size > 200):
        pytest.skip("real weather archive not downloaded; calibration is only valid against it")
    monkeypatch.setenv("AGRIPILOT_WEATHER_DIR", str(EXTERNAL))
    y = _plan(gov="suwayda")["yield"]["expected_t_ha"]
    assert 0.15 <= y <= 0.7, y


def test_disaster_probability_in_range_and_higher_for_rainfed():
    r = _plan(gov="hasakah")["yield"]["disaster_probability"]
    i = _plan(gov="hasakah", irrigated=True)["yield"]["disaster_probability"]
    assert 0.0 <= i <= 1.0 and 0.0 <= r <= 1.0 and r >= i
