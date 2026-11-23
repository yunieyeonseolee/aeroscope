import pandas as pd
import pytest

from aeroscope.ml.features import (CATEGORICAL, FEATURES, MAX_LEVELS, TARGET, add_train_encodings, check_no_leakage,
                                   encode_categoricals)


def test_feature_list_has_no_in_flight_measurements():
    check_no_leakage(FEATURES)
    with pytest.raises(ValueError, match="leakage"):
        check_no_leakage(FEATURES + ["taxi_out"])


def frame(months, routes):
    rows = [{"carrier": "DL", "origin": o, "dest": d, "aircraft_model": "BOEING 737-8", "month": m, TARGET: 100 + i}
            for i, (m, (o, d)) in enumerate((m, r) for m in months for r in routes)]
    return pd.DataFrame(rows)


def test_encodings_use_training_period_only_and_exist_in_test():
    """Regression: a route x month median was always missing for later test months (train MAE 8, test 48)."""
    tr = frame([10, 11, 12], [("ATL", "MCO"), ("JFK", "LAX")])
    te = frame([7, 8], [("ATL", "MCO"), ("JFK", "LAX"), ("BOS", "SFO")])
    add_train_encodings(tr, te)
    seen = te[te.origin != "BOS"]
    assert seen["route_median_train"].notna().all()  # every feature present for routes seen in training
    assert te.loc[te.origin == "BOS", "route_median_train"].isna().all()  # unseen route: missing, not invented
    assert (tr.groupby(["origin", "dest"])["route_median_train"].nunique() == 1).all()
    assert not any("month_median" in c for c in te.columns)


def test_rare_categories_collapse_to_other():
    tr = pd.DataFrame({c: [f"x{i}" for i in range(MAX_LEVELS + 20)] for c in CATEGORICAL})
    te = pd.DataFrame({c: ["x0", "never-seen"] for c in CATEGORICAL})
    encode_categoricals(tr, te)
    for c in CATEGORICAL:
        assert len(tr[c].cat.categories) == MAX_LEVELS + 1
        assert te[c].tolist()[1] == "OTHER" and list(te[c].cat.categories) == list(tr[c].cat.categories)
