"""Research question 4: can ML predict actual flight duration better than the airline's schedule?

  python -m aeroscope.ml.train      # writes models/duration_hgb.joblib and reports/ml/duration_metrics.json

Chronological split: train Oct 2025 - Jun 2026 | test Jul - Sep 2026 (unseen later months).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from aeroscope import db
from aeroscope.config import ROOT
from aeroscope.ml.features import (CATEGORICAL, FEATURES, NUMERIC, TARGET, add_train_encodings, check_no_leakage,
                                   encode_categoricals, load_frame)

TRAIN = ("2025-10-01", "2026-06-30", 0.25)
TEST = ("2026-07-01", "2026-09-30", 0.40)
SEED = 7


def metrics(y, p) -> dict:
    err = p - y
    return {"mae": float(mean_absolute_error(y, p)), "rmse": float(np.sqrt(mean_squared_error(y, p))),
            "median_abs_error": float(np.median(np.abs(err))), "bias": float(err.mean()), "r2": float(r2_score(y, p)),
            "within_10_min": float((np.abs(err) <= 10).mean())}


def ridge():
    pre = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
        ("num", make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler()), NUMERIC),
    ])
    return make_pipeline(pre, Ridge(alpha=1.0))


def main() -> dict:
    t0 = time.time()
    check_no_leakage(FEATURES)
    eng = db.engine()
    tr = load_frame(eng, *TRAIN, seed=0.11)
    te = load_frame(eng, *TEST, seed=0.22)
    add_train_encodings(tr, te)
    # Captured BEFORE rare airports are collapsed to "OTHER", so every route keeps its own median.
    route_median = tr.groupby(["origin", "dest"])[TARGET].median().to_dict()
    encode_categoricals(tr, te)
    y_tr, y = tr[TARGET].to_numpy(float), te[TARGET].to_numpy(float)
    out = {"generated_at": datetime.now(UTC).isoformat(), "target": TARGET, "train_period": TRAIN[:2], "test_period": TEST[:2],
           "rows": {"train": len(tr), "test": len(te)}, "test_mean_duration": float(y.mean()), "models": {}}

    # Baselines.
    sched = te["crs_elapsed_min"].to_numpy(float)
    out["models"]["airline_schedule"] = metrics(y, sched)
    bias = float((tr["crs_elapsed_min"] - tr[TARGET]).mean())
    out["models"]["airline_schedule_minus_padding"] = metrics(y, sched - bias) | {"padding_removed_min": bias}
    route_med = te["route_median_train"].fillna(te["crs_elapsed_min"] - bias).to_numpy(float)
    out["models"]["route_median"] = metrics(y, route_med)

    models = {}
    for name, model in (("ridge", ridge()), ("gradient_boosting", HistGradientBoostingRegressor(
            loss="absolute_error", max_iter=400, learning_rate=0.08, max_leaf_nodes=63, min_samples_leaf=100,
            categorical_features="from_dtype", early_stopping=True, validation_fraction=0.1, random_state=SEED))):
        s = time.time()
        model.fit(tr[FEATURES], y_tr)
        p = model.predict(te[FEATURES])
        out["models"][name] = metrics(y, p) | {"fit_seconds": round(time.time() - s, 1)}
        models[name] = (model, p)
        print(f"{name:18s} MAE {out['models'][name]['mae']:.2f}  RMSE {out['models'][name]['rmse']:.2f}  "
              f"R2 {out['models'][name]['r2']:.3f}  ({out['models'][name]['fit_seconds']}s)")
    for b in ("airline_schedule", "airline_schedule_minus_padding", "route_median"):
        m = out["models"][b]
        print(f"{b:30s} MAE {m['mae']:.2f}  RMSE {m['rmse']:.2f}  bias {m['bias']:+.2f}")

    # Error analysis for the boosted model: by distance band, month and the most variable routes.
    hgb, p = models["gradient_boosting"]
    ev = te.assign(pred=p, sched=sched, abs_err=np.abs(p - y), sched_abs_err=np.abs(sched - bias - y))
    ev["band"] = pd.cut(ev["distance_mi"], [0, 500, 1000, 1500, 2000, 6000], right=False,
                        labels=["0-499", "500-999", "1000-1499", "1500-1999", "2000+"])
    out["error_by_distance"] = {str(k): {"n": int(len(g)), "model_mae": round(g.abs_err.mean(), 2),
                                         "schedule_adj_mae": round(g.sched_abs_err.mean(), 2)}
                                for k, g in ev.groupby("band", observed=True)}
    out["error_by_month"] = {int(k): {"model_mae": round(g.abs_err.mean(), 2), "schedule_adj_mae": round(g.sched_abs_err.mean(), 2)}
                             for k, g in ev.groupby("month")}
    sub = te.sample(50_000, random_state=SEED)
    imp = permutation_importance(hgb, sub[FEATURES], sub[TARGET], scoring="neg_mean_absolute_error", n_repeats=3,
                                 random_state=SEED)
    out["permutation_importance_mae_min"] = dict(sorted(
        {f: round(float(v), 3) for f, v in zip(FEATURES, imp.importances_mean)}.items(), key=lambda kv: -kv[1]))

    (ROOT / "models").mkdir(exist_ok=True)
    # Save everything needed to score new rows exactly as in training: the model, the category
    # levels (rare levels map to "OTHER") and the training-period route medians.
    bundle = {"model": hgb, "features": FEATURES, "categories": {c: list(tr[c].cat.categories) for c in CATEGORICAL},
              "route_median": route_median,
              "padding_min": bias, "train_period": TRAIN[:2], "test_period": TEST[:2]}
    joblib.dump(bundle, ROOT / "models" / "duration_hgb.joblib")
    out["seconds"] = round(time.time() - t0, 1)
    rep = ROOT / "reports" / "ml"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / "duration_metrics.json").write_text(json.dumps(out, indent=1, default=float))
    print(f"done in {out['seconds']}s; rows {out['rows']}")
    return out


if __name__ == "__main__":
    main()
