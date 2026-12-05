"""Satellite/weather time-series cleaning: Gaussian Process smoothing + MICE gap filling.

Purpose: remove cloud/haze contamination, fill temporal gaps and smooth NDVI so downstream
models and rules do not raise false alarms from a single bad scene.
"""
from __future__ import annotations

import warnings

import numpy as np


def _fit_gpr(x: np.ndarray, y: np.ndarray):
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import RBF, ConstantKernel, WhiteKernel

    kernel = ConstantKernel(0.05, (1e-3, 1.0)) * RBF(20.0, (7.0, 90.0)) + WhiteKernel(0.002, (1e-5, 0.05))
    gpr = GaussianProcessRegressor(kernel=kernel, normalize_y=True, n_restarts_optimizer=0, random_state=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        gpr.fit(x.reshape(-1, 1), y)
    return gpr


def gpr_smooth(days, values, grid=None, reject_low: float = 2.5, reject_high: float = 4.0, max_rounds: int = 2) -> dict:
    """Smooth an irregular, cloud-contaminated series (days = numeric day axis).

    Clouds bias vegetation indices DOWN, so low outliers are rejected more aggressively than high ones.
    Returns {"grid", "mean", "std", "kept", "n_rejected"}; falls back to linear interpolation when
    fewer than 4 valid points exist (std is then NaN = "not trustworthy").
    """
    x = np.asarray(days, dtype=float)
    y = np.asarray(values, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    order = np.argsort(x)
    x, y = x[order], y[order]
    grid = np.asarray(grid if grid is not None else x, dtype=float)
    kept = np.ones(len(x), dtype=bool)
    if len(x) < 4:
        mean = np.interp(grid, x, y) if len(x) else np.full(len(grid), np.nan)
        return {"grid": grid, "mean": mean, "std": np.full(len(grid), np.nan), "kept": kept, "n_rejected": 0}
    gpr = None
    for _ in range(max_rounds + 1):
        gpr = _fit_gpr(x[kept], y[kept])
        mu, sd = gpr.predict(x.reshape(-1, 1), return_std=True)
        z = (y - mu) / np.maximum(sd, 1e-6)
        bad = (z < -reject_low) | (z > reject_high)
        new_kept = ~bad
        if new_kept.sum() < 4 or np.array_equal(new_kept, kept):
            break
        kept = new_kept
    gpr = _fit_gpr(x[kept], y[kept])
    mean, std = gpr.predict(grid.reshape(-1, 1), return_std=True)
    return {"grid": grid, "mean": np.clip(mean, -0.2, 1.0), "std": std, "kept": kept, "n_rejected": int((~kept).sum())}


def mice_impute(frame, columns=None, max_iter: int = 10, bounds: dict | None = None):
    """Multivariate imputation by chained equations (sklearn IterativeImputer with BayesianRidge).

    Fills NaNs in `columns` using the other columns as predictors. `bounds` = {col: (lo, hi)} clips results.
    Columns that are entirely NaN are left untouched.
    """
    import pandas as pd
    import importlib
    importlib.import_module("sklearn.experimental.enable_iterative_imputer")
    from sklearn.impute import IterativeImputer
    from sklearn.linear_model import BayesianRidge

    cols = [c for c in (columns or list(frame.columns)) if frame[c].notna().any()]
    out = frame.copy()
    if not cols or not out[cols].isna().any().any():
        return out
    imp = IterativeImputer(estimator=BayesianRidge(), max_iter=max_iter, random_state=0, sample_posterior=False,
                           skip_complete=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out[cols] = pd.DataFrame(imp.fit_transform(out[cols]), columns=cols, index=out.index)
    for c, (lo, hi) in (bounds or {}).items():
        if c in out:
            out[c] = out[c].clip(lo, hi)
    return out


WEATHER_BOUNDS = {"tmax_c": (-20, 55), "tmin_c": (-25, 40), "rain_mm": (0, 300), "et0_mm": (0, 15),
                  "ndvi": (-0.1, 1.0), "ndmi": (-0.5, 0.9)}


def clean_ndvi_series(obs: list[tuple], grid_step: int = 5) -> dict:
    """obs: [(date, ndvi, ndmi_or_None)] -> daily-grid smoothed NDVI/NDMI with uncertainty.

    Returns {"dates", "ndvi", "ndvi_std", "ndmi", "n_rejected"}; empty lists when there is nothing to clean.
    """
    import datetime as dt
    if not obs:
        return {"dates": [], "ndvi": [], "ndvi_std": [], "ndmi": [], "n_rejected": 0}
    obs = sorted(obs, key=lambda o: o[0])
    d0 = obs[0][0]
    x = np.array([(o[0] - d0).days for o in obs], dtype=float)
    ndvi = np.array([np.nan if o[1] is None else o[1] for o in obs], dtype=float)
    grid = np.arange(0, x.max() + 1, grid_step, dtype=float)
    r = gpr_smooth(x, ndvi, grid)
    ndmi_raw = np.array([np.nan if (len(o) < 3 or o[2] is None) else o[2] for o in obs], dtype=float)
    ndmi = gpr_smooth(x, ndmi_raw, grid)["mean"] if np.isfinite(ndmi_raw).sum() >= 4 else np.full(len(grid), np.nan)
    return {"dates": [d0 + dt.timedelta(days=int(g)) for g in grid], "ndvi": r["mean"].tolist(),
            "ndvi_std": r["std"].tolist(), "ndmi": ndmi.tolist(), "n_rejected": r["n_rejected"]}
