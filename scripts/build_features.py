"""Engineer ML-ready features from parsed ball-by-ball deliveries.

Every feature here is computed from information available *before* the
current ball is bowled — either "so far this innings/spell" rolling stats,
or historical stats computed only from matches on *earlier dates*.

Historical stats used to cover every match except the row's own. That leaks:
"career total minus this match" is lower exactly when the batsman is dismissed
in this match, so a tree model can read the answer off a player's history, and
later matches are included too. It inflated the dismissal ROC-AUC from about
0.62 to 0.75 (found 23 December 2026).

Two simplifications, documented rather than hidden, given what
``nlp_parser.py`` currently extracts:
- ``total_runs`` is treated as the batsman's runs off the bat for
  rolling/strike-rate purposes; byes/leg-byes aren't separately tracked yet.
- "Bowler spell" rolling stats are cumulative per (match, innings, bowler)
  rather than per distinct spell, since spell boundaries aren't parsed yet.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from app.utils.cricket_constants import (
    BALL_LENGTH_ENCODING,
    BALL_LINE_ENCODING,
    DISMISSAL_TYPE_ENCODING,
    DISMISSAL_TYPES,
    PHASE_ENCODING,
    UNKNOWN_ENCODING,
    phase_from_over,
)
from app.utils.file_io import read_frame, write_frame
from app.utils.logger import get_logger

DEFAULT_INPUT_PATH = Path("data/processed/deliveries.csv")
DEFAULT_OUTPUT_PATH = Path("data/processed/delivery_features.csv")
BALLS_PER_OVER = 6
TOTAL_OVERS = 50
PRESSURE_CAP = 10.0
PRESSURE_WICKET_WEIGHT = 2.0
UNDER_PRESSURE_THRESHOLD = 5.0
# Rolling strike rate off a 1-2 ball denominator can spike into the hundreds
# of thousands; clip it to a cricket-plausible ceiling so it doesn't dominate
# tree splits. Real sustained ODI strike rates top out well below this.
STRIKE_RATE_CAP = 400.0


def _sort_deliveries(df: pd.DataFrame) -> pd.DataFrame:
    """Sort into strict chronological order within each match/innings."""
    return df.sort_values(
        ["match_id", "innings", "over", "ball_in_over"],
        kind="stable",
    ).reset_index(drop=True)


def add_phase(df: pd.DataFrame) -> pd.DataFrame:
    df["phase"] = df["over"].apply(phase_from_over)
    df["phase_encoded"] = df["phase"].map(PHASE_ENCODING).fillna(UNKNOWN_ENCODING).astype(int)
    return df


def _so_far(values: pd.Series, keys: list[pd.Series]) -> pd.Series:
    """Running total within each group, strictly before this row."""
    return values.groupby(keys).cumsum() - values


def add_batsman_rolling_features(df: pd.DataFrame) -> pd.DataFrame:
    """Runs/balls/SR/dot% for this batsman, this innings, strictly before this ball."""
    group_cols = ["match_id", "innings", "batsman"]
    is_faced_ball = (df["outcome"] != "wide").astype(int)
    is_dot = (df["outcome"] == "dot").astype(int)

    df["batsman_runs_so_far"] = (
        _so_far(df["total_runs"].fillna(0), [df[c] for c in group_cols])
    )
    df["batsman_balls_faced"] = _so_far(is_faced_ball, [df[c] for c in group_cols])
    df["batsman_strike_rate"] = np.clip(
        np.where(
            df["batsman_balls_faced"] > 0,
            100.0 * df["batsman_runs_so_far"] / df["batsman_balls_faced"],
            0.0,
        ),
        0.0,
        STRIKE_RATE_CAP,
    )
    dots_so_far = _so_far(is_dot, [df[c] for c in group_cols])
    df["batsman_dot_pct"] = np.where(
        df["batsman_balls_faced"] > 0,
        100.0 * dots_so_far / df["batsman_balls_faced"],
        0.0,
    )
    return df


def add_bowler_rolling_features(df: pd.DataFrame) -> pd.DataFrame:
    """Balls/wickets/economy for this bowler, this innings, strictly before this ball."""
    group_cols = ["match_id", "innings", "bowler"]
    is_legal_ball = (~df["outcome"].isin(["wide", "no_ball"])).astype(int)

    df["bowler_balls_bowled"] = _so_far(is_legal_ball, [df[c] for c in group_cols])
    df["bowler_wickets_so_far"] = _so_far(df["is_wicket"].astype(int), [df[c] for c in group_cols])
    runs_conceded_so_far = _so_far(df["total_runs"].fillna(0), [df[c] for c in group_cols])
    overs_bowled_so_far = df["bowler_balls_bowled"] / BALLS_PER_OVER
    df["bowler_economy"] = np.where(
        overs_bowled_so_far > 0,
        runs_conceded_so_far / overs_bowled_so_far,
        0.0,
    )
    return df


def add_match_context_features(df: pd.DataFrame) -> pd.DataFrame:
    """Innings score/wickets so far, and pressure_index for chasing teams."""
    group_cols = ["match_id", "innings"]
    key = [df[c] for c in group_cols]
    df["innings_score"] = _so_far(df["total_runs"].fillna(0), key)
    df["innings_wickets"] = _so_far(df["is_wicket"].astype(int), key)

    innings_totals = (
        df.groupby(["match_id", "innings"])["total_runs"].sum().rename("innings_total").reset_index()
    )
    first_innings_totals = innings_totals[innings_totals["innings"] == 1][["match_id", "innings_total"]]
    first_innings_totals = first_innings_totals.rename(columns={"innings_total": "target"})
    first_innings_totals["target"] = first_innings_totals["target"] + 1
    df = df.merge(first_innings_totals, on="match_id", how="left")

    # ball_in_over is 1-indexed (this ball is the Nth of the over, about to be
    # bowled), so balls already completed this over is (ball_in_over - 1).
    balls_completed_this_over = (df["ball_in_over"].fillna(1) - 1).clip(lower=0)
    overs_completed = df["over"] + (balls_completed_this_over / BALLS_PER_OVER)
    overs_remaining = (TOTAL_OVERS - overs_completed).clip(lower=0.01)
    current_run_rate = np.where(overs_completed > 0, df["innings_score"] / overs_completed.replace(0, np.nan), 0.0)
    current_run_rate = np.nan_to_num(current_run_rate, nan=0.0)
    required_run_rate = np.where(
        df["innings"] == 2,
        (df["target"] - df["innings_score"]) / overs_remaining,
        0.0,
    )

    is_chasing = df["innings"] == 2
    raw_pressure = (required_run_rate - current_run_rate) + (df["innings_wickets"] / 10.0 * PRESSURE_WICKET_WEIGHT)
    # Clip to [0, CAP] for chasing rows — a cruising chase yields a large
    # negative raw value, and app/api/service.compute_pressure_index floors
    # at 0 at serve time, so training must match (docs/RULES.md R-5).
    df["pressure_index"] = np.where(
        is_chasing, np.clip(raw_pressure, 0.0, PRESSURE_CAP), 0.0
    )
    df = df.drop(columns=["target"])
    return df


def match_order(df: pd.DataFrame) -> pd.Series:
    """Chronological key per row: the match date, or the match id where no date is known."""
    if "match_date" in df.columns and df["match_date"].notna().all():
        return pd.to_datetime(df["match_date"]).rank(method="dense").astype(int)
    return df["match_id"].astype(str).rank(method="dense").astype(int)


def _sums_before(df: pd.DataFrame, group_cols: list[str], values: pd.DataFrame) -> pd.DataFrame:
    """Per row, the sum of each ``values`` column over the group's strictly earlier dates."""
    order = match_order(df).rename("_order")
    keys = [df[c] for c in group_cols] + [order]
    per_date = values.groupby(keys, observed=True).sum().sort_index()
    levels = list(range(len(group_cols)))
    before = per_date.groupby(level=levels, observed=True).cumsum() - per_date
    row_keys = df[group_cols].assign(_order=order.to_numpy())
    joined = row_keys.merge(before.reset_index(), on=[*group_cols, "_order"], how="left")
    return joined[list(values.columns)].fillna(0.0).set_index(df.index)


def _leakage_free_rate(
    df: pd.DataFrame,
    subset: pd.DataFrame,
    category_col: str,
    categories: tuple[str, ...],
) -> pd.DataFrame:
    """Per row, the split of that batsman's earlier ``subset`` rows over ``categories`` (percent).

    ``subset`` is the rows to count (e.g. only dismissal rows). Returns one
    column per category named ``hist_{category_col}_{category}_pct``.
    """
    in_subset = pd.Series(df.index.isin(subset.index), index=df.index)
    flags = pd.DataFrame(
        {c: (in_subset & df[category_col].eq(c)).astype(float) for c in categories}, index=df.index
    )
    before = _sums_before(df, ["batsman"], flags)
    total = before.sum(axis=1)
    result = 100.0 * before.div(total.where(total > 0, 1.0), axis=0)
    return result.rename(columns=lambda c: f"hist_{category_col}_{c}_pct")


def add_historical_batsman_features(df: pd.DataFrame) -> pd.DataFrame:
    """Batsman vulnerability profile computed from matches on earlier dates."""
    wickets = df[df["is_wicket"]]

    dismissal_features = _leakage_free_rate(df, wickets, "dismissal_type", DISMISSAL_TYPES)
    length_features = _leakage_free_rate(
        df, wickets, "ball_length", tuple(sorted(wickets["ball_length"].dropna().unique().tolist() or ["unknown"]))
    )
    line_features = _leakage_free_rate(
        df, wickets, "ball_line", tuple(sorted(wickets["ball_line"].dropna().unique().tolist() or ["unknown"]))
    )
    df = pd.concat([df, dismissal_features, length_features, line_features], axis=1)

    df["hist_phase_avg"] = _historical_average(df, wickets, group_cols=["batsman", "phase"])
    df["hist_avg_under_pressure"] = _historical_average(
        df, wickets, group_cols=["batsman"], pressure_filter=True
    )
    df["hist_avg_normal"] = _historical_average(
        df, wickets, group_cols=["batsman"], pressure_filter=False
    )
    return df


def _historical_average(
    df: pd.DataFrame,
    wickets: pd.DataFrame,
    group_cols: list[str],
    pressure_filter: bool | None = None,
) -> pd.Series:
    """Batting average (runs / dismissals) in earlier matches, optionally split by pressure."""
    dismissed = pd.Series(df.index.isin(wickets.index), index=df.index).astype(float)
    runs = df["total_runs"].fillna(0).astype(float)
    if pressure_filter is not None:
        mask = (df["pressure_index"] > UNDER_PRESSURE_THRESHOLD).eq(pressure_filter)
        runs, dismissed = runs.where(mask, 0.0), dismissed.where(mask, 0.0)
    before = _sums_before(df, group_cols, pd.DataFrame({"runs": runs, "outs": dismissed}))
    # Never out yet: use the runs scored, as if out once.
    return before["runs"] / before["outs"].where(before["outs"] > 0, 1.0)


def add_encodings(df: pd.DataFrame) -> pd.DataFrame:
    df["ball_length_encoded"] = df["ball_length"].map(BALL_LENGTH_ENCODING).fillna(UNKNOWN_ENCODING).astype(int)
    df["ball_line_encoded"] = df["ball_line"].map(BALL_LINE_ENCODING).fillna(UNKNOWN_ENCODING).astype(int)
    return df


def add_targets(df: pd.DataFrame) -> pd.DataFrame:
    df["will_dismiss"] = df["is_wicket"].astype(int)
    df["dismissal_type_encoded"] = (
        df["dismissal_type"].map(DISMISSAL_TYPE_ENCODING).fillna(UNKNOWN_ENCODING).astype(int)
    )
    return df


def build_features(deliveries: pd.DataFrame, logger=None) -> pd.DataFrame:
    """Run the full feature engineering pipeline on parsed deliveries."""
    logger = logger or get_logger(__name__)
    if deliveries.empty:
        logger.warning("No deliveries to build features from.")
        return deliveries

    df = deliveries.copy()
    df["is_wicket"] = df["is_wicket"].astype(bool)
    df = _sort_deliveries(df)

    df = add_phase(df)
    df = add_batsman_rolling_features(df)
    df = add_bowler_rolling_features(df)
    df = add_match_context_features(df)
    df = add_historical_batsman_features(df)
    df = add_encodings(df)
    df = add_targets(df)

    logger.info("Built features for %s deliveries", len(df))
    return df


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Engineer ML features from parsed deliveries.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logger = get_logger(__name__)

    if not args.input.exists():
        logger.error("Input file not found: %s", args.input)
        return 1

    deliveries = pd.read_csv(args.input)
    matches = read_frame(args.input.with_name("matches"))
    if "date" in matches.columns:
        dates = dict(zip(matches["match_id"].astype(str), matches["date"], strict=True))
        deliveries["match_date"] = deliveries["match_id"].astype(str).map(dates)
    features = build_features(deliveries, logger=logger)
    if features.empty:
        return 1
    features = features.drop(columns="match_date", errors="ignore")  # the matches table has it

    csv_path = write_frame(features, args.output.with_suffix(""))
    logger.info("Wrote feature table to %s (+ .parquet)", csv_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
