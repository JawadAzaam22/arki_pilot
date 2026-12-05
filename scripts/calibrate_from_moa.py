"""Compute empirical attainment factors from the Ministry of Agriculture governorate yields (S12/S17) and write
data/calibration/attainment.yaml.

factor = median(actual yield of the governorate over the available years) / (uncalibrated model expected yield),
shrunk toward the pooled median ratio with weight K, clamped to [0.1, 1.2].

CAVEATS (also written in the output file): governorate averages mix varieties, sowing dates and inputs; 2011-2023 includes conflict
years and extreme droughts (2018, 2021, 2022); Hasakah/Raqqa/Deir ez-Zor values may be estimates. The factor therefore describes
what farmers ACTUALLY achieved on average, not the agronomic potential.
Usage: python scripts/calibrate_from_moa.py   (from the repository root)"""
import datetime as dt
import importlib
import os
import sys
from pathlib import Path

import pandas as pd
import yaml

os.environ["AGRIPILOT_CALIBRATION"] = "off"
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
planner = importlib.import_module("ml.planner")
weather_store = importlib.import_module("ml.weather_store")

K = 3.0
MIN_AREA = {"rainfed": 3000, "irrigated": 500}
GOVS = ["hasakah", "aleppo", "hama", "suwayda", "tartus"]
PLANT = {"wheat": dt.date(2026, 11, 15), "barley": dt.date(2026, 11, 15), "maize": dt.date(2027, 4, 20), "cotton": dt.date(2027, 4, 20)}
SRC = {"wheat": "wheat_total", "barley": "barley", "maize": "maize", "cotton": "cotton"}
MODES = {"wheat": ("rainfed", "irrigated"), "barley": ("rainfed", "irrigated"), "maize": ("irrigated",), "cotton": ("irrigated",)}

d = pd.read_csv(root / "data/external/moa_crops_gov_2011_2023.csv")
raw, out = {}, {}
GOVS = [g for g in GOVS if weather_store.has_archive(g)]
if not GOVS:
    raise SystemExit("No usable weather archive found. Run: python -m ml.pipeline weather-check")
print("Calibrating on governorates with a usable weather archive:", GOVS)
for crop, modes in MODES.items():
    for mode in modes:
        pref = "rf" if mode == "rainfed" else "ir"
        for g in GOVS:
            x = d[(d.crop == SRC[crop]) & (d.gov == g)]
            x = x[(x[f"{pref}_area"] >= MIN_AREA[mode]) & x[f"{pref}_yield"].notna()]
            if len(x) < 3:
                continue
            p = planner.plan_season(gov=g, crop_key=crop, soil="clay_loam", irrigated=(mode == "irrigated"), planting=PLANT[crop])
            model = p["yield"]["expected_t_ha"]
            actual = float(x[f"{pref}_yield"].median()) / 1000
            raw[(crop, mode, g)] = dict(n=len(x), actual=actual, model=model, ratio=actual / model if model else None, years=sorted(int(v) for v in x.year))
for crop, modes in MODES.items():
    for mode in modes:
        rs = [v["ratio"] for (c, m, _), v in raw.items() if c == crop and m == mode and v["ratio"]]
        if not rs:
            continue
        pooled = float(pd.Series(rs).median())
        for (c, m, g), v in raw.items():
            if (c, m) != (crop, mode):
                continue
            f = (v["n"] * v["ratio"] + K * pooled) / (v["n"] + K)
            f = max(0.1, min(1.2, f))
            out.setdefault(crop, {}).setdefault(mode, {})[g] = {"factor": round(f, 3), "n": v["n"], "actual_median_t_ha": round(v["actual"], 3),
                                                              "model_uncalibrated_t_ha": v["model"], "pooled_ratio": round(pooled, 3), "years": v["years"]}
doc = {"source": "MoA statistical abstracts/chapters 2011-2023 (data/external/moa_crops_gov_2011_2023.csv; SOURCES.csv S12, S17)",
       "generated_by": "scripts/calibrate_from_moa.py", "shrinkage_K": K, "min_area_ha": MIN_AREA,
       "caveat": "Describes achieved farm yields (conflict years, droughts, possible estimates in Hasakah/Raqqa/Deir ez-Zor), not agronomic potential.",
       "factors": out}
(root / "data/calibration").mkdir(parents=True, exist_ok=True)
(root / "data/calibration/attainment.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf8")
for crop in out:
    for mode in out[crop]:
        print(crop, mode, {g: (e["factor"], e["n"]) for g, e in out[crop][mode].items()})
