"""Crop classification by time-constrained multivariate DTW against verified historical field signatures (NDVI + optional NDMI).

* Sakoe-Chiba band (default +/-30 days): a curve may be shifted/stretched by at most one month,
  so a wheat curve cannot be 'warped' into a maize curve.
* Works on PARTIAL seasons (open-ended DTW over the observed prefix) -> early-season answers
  are naturally less certain.
* Training references require independently verified crop labels and full-season observations.
* NDMI is an optional canopy-moisture-related spectral index, not a direct soil-moisture sensor.
* Softmax values are relative similarity scores until a genuinely held-out calibration set is available.
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

from .common import ALL_CROPS, ARTIFACTS, PRIOR_VERSION, agri_day, load_json, save_json
from .features import agri_grid, series_on_agri_grid_multivariate

_PATH = ARTIFACTS / "dtw_signatures.json"
STEP = 10
GRID = agri_grid(STEP)
BAND = 3
SUPPORTED_CROPS = {*ALL_CROPS, "fallow"}


def dtw_distance(obs: np.ndarray, ref: np.ndarray, band: int = BAND) -> float:
    """Open-begin/open-end banded DTW between the observed prefix and a full reference signature.
    NaNs in `obs` (unobserved) are ignored; returns the mean absolute NDVI difference along the path."""
    idx = np.where(np.isfinite(obs))[0]
    if len(idx) < 3:
        return math.inf
    i0, i1 = int(idx[0]), int(idx[-1])
    n, m = i1 - i0 + 1, len(ref)
    inf = math.inf
    D = np.full((n, m), inf)
    L = np.zeros((n, m))
    for a in range(n):
        i = i0 + a
        if not np.isfinite(obs[i]):
            continue
        for j in range(max(0, i - band), min(m, i + band + 1)):
            c = abs(obs[i] - ref[j])
            if a == 0:
                D[a, j], L[a, j] = c, 1
                continue
            best, bl = inf, 1
            for pj in (j, j - 1):
                for pa in (a - 1, a):
                    if (pa, pj) == (a, j) or pj < 0 or pa < 0:
                        continue
                    if D[pa, pj] < best:
                        best, bl = D[pa, pj], L[pa, pj]
            if best < inf:
                D[a, j], L[a, j] = best + c, bl + 1
    end = D[n - 1]
    j = int(np.argmin(np.where(np.isfinite(end), end / np.maximum(L[n - 1], 1), inf)))
    return float(end[j] / L[n - 1, j]) if np.isfinite(end[j]) else inf


def dtw_multivariate_distance(obs: np.ndarray, ref: np.ndarray, band: int = BAND,
                              weights: tuple[float, float] = (0.70, 0.30)) -> float:
    """Banded DTW over NDVI + optional NDMI; falls back to NDVI when NDMI is absent.

    Both indices are dimensionless reflectance indices. Missing NDMI contributes no
    penalty; weights are renormalised over channels observed in both points.
    """
    obs = np.asarray(obs, dtype=float)
    ref = np.asarray(ref, dtype=float)
    if obs.ndim == 1:
        obs = obs[:, None]
    if ref.ndim == 1:
        ref = ref[:, None]
    if obs.shape[1] < 1 or ref.shape[1] < 1:
        return math.inf
    n_channels = min(obs.shape[1], ref.shape[1], len(weights))
    obs, ref = obs[:, :n_channels], ref[:, :n_channels]
    idx = np.where(np.isfinite(obs[:, 0]))[0]
    if len(idx) < 3:
        return math.inf
    i0, i1 = int(idx[0]), int(idx[-1])
    n, m = i1 - i0 + 1, len(ref)
    D = np.full((n, m), math.inf)
    L = np.zeros((n, m))
    w = np.asarray(weights[:n_channels], dtype=float)
    for a in range(n):
        i = i0 + a
        if not np.isfinite(obs[i, 0]):
            continue
        for j in range(max(0, i - band), min(m, i + band + 1)):
            valid = np.isfinite(obs[i]) & np.isfinite(ref[j])
            if not valid[0]:
                continue
            ww = w[valid]
            if ww.sum() <= 0:
                continue
            cost = float(np.sum(ww * np.abs(obs[i, valid] - ref[j, valid])) / ww.sum())
            if a == 0:
                D[a, j], L[a, j] = cost, 1
                continue
            best, bl = math.inf, 1
            for pj in (j, j - 1):
                for pa in (a - 1, a):
                    if (pa, pj) == (a, j) or pj < 0 or pa < 0:
                        continue
                    if D[pa, pj] < best:
                        best, bl = D[pa, pj], L[pa, pj]
            if best < math.inf:
                D[a, j], L[a, j] = best + cost, bl + 1
    end = D[n - 1]
    norm = np.where(np.isfinite(end), end / np.maximum(L[n - 1], 1), math.inf)
    j = int(np.argmin(norm))
    return float(norm[j]) if np.isfinite(norm[j]) else math.inf


def _fill(series: np.ndarray) -> np.ndarray:
    s = series.copy()
    ok = np.isfinite(s)
    if ok.sum() == 0:
        return s
    s[~ok] = np.interp(np.where(~ok)[0], np.where(ok)[0], s[ok])
    return s


class DTWCropClassifier:
    def __init__(self, prototypes: list[dict] | None = None, tau: float = 0.03, meta: dict | None = None):
        self.prototypes = [prototype for prototype in (prototypes or [])
                           if prototype.get("crop") in SUPPORTED_CROPS]
        self.tau = tau
        self.meta = meta or {"version": PRIOR_VERSION}

    def build_from_samples(self, samples: list[dict], k: int = 3, seed: int = 0) -> None:
        """Build prototypes only from verified, in-scope, full-season field trajectories."""
        from sklearn.cluster import KMeans
        from .common import GOVERNORATES
        by: dict[str, list[dict]] = {}
        for sample in samples:
            if (sample.get("label_type") != "observed_verified"
                    or str(sample.get("verification_status", "")).casefold() != "verified"
                    or sample.get("gov") not in GOVERNORATES
                    or sample.get("crop") not in ALL_CROPS):
                continue
            series, last = series_on_agri_grid_multivariate(sample["obs"], STEP)
            if last >= len(GRID) - 4 and np.isfinite(series[:, 0]).sum() >= 25:
                planting_date = sample.get("planting_date")
                planting_month = None
                if planting_date:
                    try:
                        planting_month = (dt.date.fromisoformat(planting_date).month
                                          if isinstance(planting_date, str) else planting_date.month)
                    except (TypeError, ValueError):
                        planting_month = None
                by.setdefault(sample["crop"], []).append({
                    "series": series,
                    "gov": sample.get("gov"),
                    "regime": sample.get("regime"),
                    "soil_texture": sample.get("soil_texture"),
                    "sowing_month": sample.get("sowing_month", planting_month),
                })
        self.prototypes = [p for p in self.prototypes
                           if p.get("prototype_type") != "verified_training_centroid"
                           and p.get("source") != "reference"]
        for crop, items in by.items():
            X = np.vstack([_fill(item["series"][:, 0]) for item in items])
            kk = min(k, len(X))
            if kk > 1:
                km = KMeans(n_clusters=kk, n_init=5, random_state=seed).fit(X)
                labels, ndvi_centroids = km.labels_, km.cluster_centers_
            else:
                labels, ndvi_centroids = np.zeros(len(X), dtype=int), X.mean(0, keepdims=True)
            for cluster_id, ndvi_centroid in enumerate(ndvi_centroids):
                members = [items[i] for i, label in enumerate(labels) if label == cluster_id]
                ndmi_matrix = np.vstack([m["series"][:, 1] for m in members]) if members else np.empty((0, len(GRID)))
                ndmi_centroid = np.full(len(GRID), np.nan)
                if ndmi_matrix.size:
                    for j in range(len(GRID)):
                        valid_ndmi = ndmi_matrix[:, j][np.isfinite(ndmi_matrix[:, j])]
                        if len(valid_ndmi):
                            ndmi_centroid[j] = float(np.mean(valid_ndmi))
                ndmi_saved = ([None if not np.isfinite(v) else round(float(v), 4) for v in ndmi_centroid]
                              if np.isfinite(ndmi_centroid).sum() >= 3 else None)
                context_records = []
                seen_contexts = set()
                for member in members:
                    context_record = {key: member.get(key) for key in ("gov", "regime", "soil_texture", "sowing_month")
                                      if member.get(key) is not None}
                    signature = tuple(sorted((key, str(value)) for key, value in context_record.items()))
                    if signature not in seen_contexts:
                        seen_contexts.add(signature)
                        context_records.append(context_record)
                self.prototypes.append({"crop": crop,
                                        "series": [round(float(v), 4) for v in ndvi_centroid],
                                        "ndmi_series": ndmi_saved,
                                        "source": "observed_verified", "prototype_type": "verified_training_centroid",
                                        "n_training_fields": len(members),
                                        "governorates": sorted({m["gov"] for m in members if m.get("gov")}),
                                        "regimes": sorted({m["regime"] for m in members if m.get("regime")}),
                                        "soil_textures": sorted({m["soil_texture"] for m in members if m.get("soil_texture")}),
                                        "sowing_months": sorted({int(m["sowing_month"]) for m in members
                                                                  if m.get("sowing_month") is not None}),
                                        "contexts": context_records})
        self.meta.update({"distance_channels": ["ndvi", "ndmi_optional"], "n_verified_training_fields": int(sum(len(v) for v in by.values())),
                          "scope_governorates": list(GOVERNORATES), "ndmi_weight": 0.30,
                          "context_fields": ["gov", "regime", "soil_texture", "sowing_month"],
                          "context_policy": "use a context filter only when every represented crop remains represented; otherwise use global references"})

    def add_reference(self, crop: str, obs: list[tuple], source: str = "observed_verified", context: dict | None = None) -> bool:
        """Add a verified full-season field reference; unverified/farmer sources are rejected."""
        if source != "observed_verified" or crop not in ALL_CROPS:
            return False
        series, last = series_on_agri_grid_multivariate(obs, STEP)
        if np.isfinite(series[:, 0]).sum() < 20:
            return False
        full_ndvi = _fill(series[:, 0])
        full_ndmi = series[:, 1].copy()
        if last < len(GRID) - 1:
            refs = [p for p in self.prototypes if p["crop"] == crop
                    and p.get("source") in ("reference", "observed_verified")]
            if refs:
                best = min(refs, key=lambda p: dtw_multivariate_distance(series, np.column_stack([
                    np.asarray(p["series"], dtype=float), np.asarray(p.get("ndmi_series", [np.nan] * len(GRID)), dtype=float)])))
                ref_ndmi = np.asarray(best.get("ndmi_series", [np.nan] * len(GRID)), dtype=float)
                tail = np.asarray(best["series"], dtype=float)
                full_ndvi[last + 1:] = tail[last + 1:]
                if len(ref_ndmi) == len(GRID):
                    full_ndmi[last + 1:] = ref_ndmi[last + 1:]
        context = context or {}
        ndmi_saved = ([None if not np.isfinite(v) else round(float(v), 4) for v in full_ndmi]
                      if np.isfinite(full_ndmi).sum() >= 3 else None)
        self.prototypes.append({"crop": crop, "series": [round(float(v), 4) for v in full_ndvi],
                                "ndmi_series": ndmi_saved,
                                "source": source, "gov": context.get("gov"), "regime": context.get("regime"),
                                "soil_texture": context.get("soil_texture"),
                                "sowing_month": context.get("sowing_month"),
                                "contexts": [{k: v for k, v in context.items() if v is not None}]})
        return True

    @staticmethod
    def _context_tokens(prototype: dict, key: str) -> set[str]:
        plural = {"gov": "governorates", "regime": "regimes",
                  "soil_texture": "soil_textures", "sowing_month": "sowing_months"}
        raw = prototype.get(plural.get(key, key))
        if raw is None:
            raw = prototype.get(key)
        if raw is None:
            return set()
        values = raw if isinstance(raw, (list, tuple, set)) else [raw]
        return {str(v).strip().casefold() for v in values if v is not None and str(v).strip()}

    @classmethod
    def _prototype_matches_context(cls, prototype: dict, context: dict, keys: list[str]) -> bool:
        """Use explicit co-occurring context tuples when available; avoid cross-product inference."""
        records = prototype.get("contexts")
        if isinstance(records, list) and records:
            for record in records:
                if all(str(record.get(key, "")).strip().casefold() == str(context[key]).strip().casefold()
                       for key in keys):
                    return True
            return False
        if len(keys) != 1:
            return False
        key = keys[0]
        return str(context[key]).strip().casefold() in cls._context_tokens(prototype, key)

    def _select_contextual_prototypes(self, context: dict | None) -> tuple[list[dict], list[str]]:
        """Filter references only when the filter preserves every crop class.

        Context is applied hierarchically and only on explicit co-occurrences. This avoids
        comparing a locally matched class against a global fallback for another class, and
        avoids manufacturing a governorate/regime combination from separate marginal lists.
        """
        candidates = list(self.prototypes)
        if not context:
            return candidates, []
        all_classes = {p.get("crop") for p in candidates if p.get("crop")}
        used: list[str] = []
        active_keys: list[str] = []
        for key in ("regime", "gov", "soil_texture", "sowing_month"):
            value = context.get(key)
            if value is None or str(value).strip() == "":
                continue
            tentative_keys = active_keys + [key]
            matched = [p for p in candidates
                       if self._prototype_matches_context(p, context, tentative_keys)]
            matched_classes = {p.get("crop") for p in matched if p.get("crop")}
            if matched and matched_classes == all_classes:
                candidates = matched
                active_keys = tentative_keys
                used.append(key)
        return candidates, used

    def _distances_on_grid(self, multi: np.ndarray, context: dict | None = None) -> dict[str, float]:
        ndvi = multi[:, 0]
        candidates, _ = self._select_contextual_prototypes(context)
        best: dict[str, float] = {}
        for p in candidates:
            if p.get("ndmi_series") is not None:
                ref_ndmi = np.asarray(p.get("ndmi_series"), dtype=float)
                ref = np.column_stack([np.asarray(p["series"], dtype=float), ref_ndmi])
                d = dtw_multivariate_distance(multi, ref)
            else:
                d = dtw_distance(ndvi, np.asarray(p["series"], dtype=float))
            best[p["crop"]] = min(best.get(p["crop"], math.inf), d)
        return best

    @staticmethod
    def _sample_context(sample: dict) -> dict:
        planting_date = sample.get("planting_date")
        if isinstance(planting_date, str):
            try:
                planting_month = dt.date.fromisoformat(planting_date).month
            except ValueError:
                planting_month = None
        else:
            planting_month = getattr(planting_date, "month", None)
        context = {"gov": sample.get("gov"), "regime": sample.get("regime"),
                   "soil_texture": sample.get("soil_texture"),
                   "sowing_month": sample.get("sowing_month", planting_month)}
        return {k: v for k, v in context.items() if v is not None}

    def distances(self, obs: list[tuple], context: dict | None = None) -> dict[str, float]:
        multi, _ = series_on_agri_grid_multivariate(obs, STEP)
        return self._distances_on_grid(multi, context)

    def predict_proba(self, obs: list[tuple], context: dict | None = None) -> dict:
        d = self.distances(obs, context=context)
        fin = {c: v for c, v in d.items() if math.isfinite(v)}
        if len(fin) < 2:
            return {"available": False, "proba": {}, "top": None, "distances": {}}
        z = np.array([-fin[c] / self.tau for c in fin])
        p = np.exp(z - z.max())
        p /= p.sum()
        proba = {c: float(v) for c, v in zip(fin, p, strict=True)}
        order = sorted(proba, key=proba.get, reverse=True)
        top = order[0]
        selected_prototypes, context_used = self._select_contextual_prototypes(context)
        n_real = sum(int(q.get("n_training_fields", 1)) for q in selected_prototypes
                     if q.get("source") == "observed_verified" and q["crop"] == top)
        context_not_applied = [key for key, value in (context or {}).items()
                               if value is not None and key not in context_used]
        return {"available": True, "proba": proba, "top": top, "second": order[1], "margin": proba[top] - proba[order[1]],
                "distances": {c: round(v, 4) for c, v in fin.items()}, "n_real_refs_for_top": n_real,
                "context_used": context_used,
                "context_not_applied": context_not_applied,
                "context_fallback": bool(context) and not context_used,
                "probability_semantics": "relative softmax similarity score; not a calibrated probability",
                "probabilities_calibrated": False,
                "distance_channels": "NDVI+NDMI" if any(p.get("ndmi_series") is not None for p in self.prototypes) else "NDVI_only",
                "n_verified_training_fields": int(self.meta.get("n_verified_training_fields", 0))}

    def calibrate(self, samples: list[dict], seed: int = 0) -> float:
        """Experimental calibration helper. `samples` MUST be held-out fields not used to build prototypes."""
        rng = np.random.default_rng(seed)
        cache = []
        for sample in samples:
            ser, last = series_on_agri_grid_multivariate(sample["obs"], STEP)
            if last < 20:
                continue
            cut = int(rng.integers(14, last + 1))
            tr = ser.copy()
            tr[cut + 1:] = np.nan
            candidates, _ = self._select_contextual_prototypes(self._sample_context(sample))
            per_crop: dict[str, float] = {}
            for prototype in candidates:
                ref = np.column_stack([
                    np.asarray(prototype["series"], dtype=float),
                    np.asarray(prototype.get("ndmi_series", [np.nan] * len(GRID)), dtype=float),
                ])
                distance = dtw_multivariate_distance(tr, ref)
                crop = prototype["crop"]
                per_crop[crop] = min(per_crop.get(crop, math.inf), distance)
            if per_crop:
                cache.append((sample["crop"], per_crop))
        best_tau, best = self.tau, math.inf
        for tau in (0.005, 0.01, 0.015, 0.02, 0.03, 0.045, 0.07, 0.1):
            nll = 0.0
            for crop, per_crop in cache:
                z = np.array([-v / tau for v in per_crop.values()])
                if not len(z) or not np.isfinite(z).any():
                    nll += 5.0
                    continue
                z = z - z.max()
                log_probs = z - math.log(float(np.exp(z).sum()))
                keys = list(per_crop)
                nll -= log_probs[keys.index(crop)] if crop in keys else 5.0
            if nll < best:
                best, best_tau = nll, tau
        self.tau = best_tau
        self.meta["tau"] = best_tau
        return best_tau

    def evaluate(self, samples: list[dict], cut_months=(12, 2, 4, 6, 8)) -> dict:
        """Top-1 accuracy (and with wheat/barley merged) when the season is observed only up to a given month."""
        merge = {"wheat": "cereal", "barley": "cereal"}
        out: dict = {}
        for m in cut_months:
            cut = int(agri_day(dt.date(2001 if m >= 9 else 2002, m, 28)) / STEP)
            ok = ok_merge = n = 0
            for s in samples:
                ser, last = series_on_agri_grid_multivariate(s["obs"], STEP)
                if last < cut:
                    continue
                tr = ser.copy()
                tr[cut + 1:] = np.nan
                dists: dict[str, float] = {}
                candidates, _ = self._select_contextual_prototypes(self._sample_context(s))
                for p in candidates:
                    ref = np.column_stack([np.asarray(p["series"], dtype=float),
                                           np.asarray(p.get("ndmi_series", [np.nan] * len(GRID)), dtype=float)])
                    dists[p["crop"]] = min(dists.get(p["crop"], math.inf), dtw_multivariate_distance(tr, ref))
                if not dists:
                    continue
                pred = min(dists, key=dists.get)
                n += 1
                ok += pred == s["crop"]
                ok_merge += merge.get(pred, pred) == merge.get(s["crop"], s["crop"])
            out[f"observed_until_end_of_month_{m}"] = {"n": n, "top1": round(ok / max(n, 1), 3),
                                                       "top1_cereals_merged": round(ok_merge / max(n, 1), 3)}
        return out

    def save(self, path=_PATH) -> None:
        save_json(path, {"tau": self.tau, "meta": self.meta, "prototypes": self.prototypes})

    @classmethod
    def load(cls, path=_PATH) -> "DTWCropClassifier | None":
        d = load_json(path)
        return cls(d["prototypes"], d["tau"], d.get("meta")) if d else None


def ambiguity_label(res: dict) -> str | None:
    """'cereal' when wheat/barley are the two best matches and cannot be separated reliably."""
    if res.get("available") and {res["top"], res["second"]} == {"wheat", "barley"} and res["margin"] < 0.3:
        return "cereal"
    return None


__all__ = ["DTWCropClassifier", "dtw_distance", "dtw_multivariate_distance", "ambiguity_label", "ALL_CROPS"]
