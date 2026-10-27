"""Test that calibration data is strictly disjoint from evaluation data in grouped cross-validation."""

import numpy as np
import pytest
from sklearn.model_selection import GroupKFold, GroupShuffleSplit


def test_calibration_data_disjoint_from_evaluation_data():
    """Verify that isotonic calibration matches are strictly disjoint from evaluation matches."""
    # Synthetic dataset with 20 matches, 50 balls per match
    n_matches = 20
    balls_per_match = 50
    n_rows = n_matches * balls_per_match

    match_ids = np.repeat(np.arange(n_matches), balls_per_match)
    y = np.random.default_rng(42).binomial(1, 0.03, size=n_rows)
    X = np.random.default_rng(42).normal(size=(n_rows, 5))

    n_splits = 5
    gkf = GroupKFold(n_splits=n_splits)

    for fold, (tr, va) in enumerate(gkf.split(X, y, groups=match_ids), 1):
        # Within training fold, split into base-model fit and isotonic calibration
        gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42 + fold)
        fi, ci = next(gss.split(tr, groups=match_ids[tr]))
        fi, ci = tr[fi], tr[ci]

        fit_matches = set(match_ids[fi])
        cal_matches = set(match_ids[ci])
        val_matches = set(match_ids[va])

        # Assert zero match leakage between calibration and evaluation
        assert cal_matches.isdisjoint(val_matches), (
            f"Fold {fold}: calibration matches overlap validation matches! "
            f"Overlap: {cal_matches & val_matches}"
        )

        # Assert zero match leakage between base training and evaluation
        assert fit_matches.isdisjoint(val_matches), (
            f"Fold {fold}: training matches overlap validation matches! "
            f"Overlap: {fit_matches & val_matches}"
        )

        # Assert zero match leakage between base training and calibration
        assert fit_matches.isdisjoint(cal_matches), (
            f"Fold {fold}: training matches overlap calibration matches! "
            f"Overlap: {fit_matches & cal_matches}"
        )


def test_calibration_leakage_detector_fails_on_overlap():
    """Verify that a test fails if calibration data overlaps evaluation data."""
    def verify_disjoint(cal_groups: set, val_groups: set) -> None:
        if not cal_groups.isdisjoint(val_groups):
            raise ValueError(f"Data leakage detected! Overlap: {cal_groups & val_groups}")

    # Should succeed when disjoint
    verify_disjoint({1, 2, 3}, {4, 5})

    # Must raise when overlapping
    with pytest.raises(ValueError, match="Data leakage detected"):
        verify_disjoint({1, 2, 3}, {3, 4})
