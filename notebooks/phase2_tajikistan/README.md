# AgriPilot Phase 2 - Tajikistan CAWa Demonstration

The notebook demonstrates external crop classification using real CAWa polygon and NDVI-series data.
The 189 Tajikistan samples are research samples, not Syrian farms.

## Run

From the repository root:

```powershell
python -m notebooks.phase2_tajikistan.run_phase2_demo
```

The script uses existing installed dependencies and writes:

- `outputs/figures/`
- `outputs/tables/`
- `outputs/run_summary.json`
- `outputs/executed/`

Open `phase2_tajikistan_ml_demonstration.ipynb` for the committee-readable workflow.
Do not interpret CAWa predictions as Syrian crop or damage observations.
