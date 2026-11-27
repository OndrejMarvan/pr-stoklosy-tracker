"""Small model: predict travel time from weekday, time, calendar and weather.

Train and evaluate (writes reports/model.md):
    python -m commute.model

Predict one trip with the model trained on all data:
    python -m commute.model --depart "2026-12-01 08:00" --direction to_pr --precip 1.5

The test set is the last 20% of days (a time-based split), so the score shows
how well the model does on days it has not seen. The baseline is the simple
"median for this weekday and 10-min slot" from the training days.
"""

from __future__ import annotations

import argparse
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import mean_absolute_error

from commute import analyze
from commute.calendar_pl import day_flags
from commute.collect import round_to_slot

FEATURES = [
    "to_pr",
    "weekday_num",
    "minute_of_day",
    "is_off_day",
    "is_school_break",
    "precip_mm",
    "snow_cm",
    "is_freezing",
]
# Temperature goes in only as "freezing or not" (ice risk). Raw temperature follows
# the time of day so closely that the model would use it as a clock.
MIN_DAYS = 14


def features(df: pd.DataFrame) -> pd.DataFrame:
    slot = pd.to_datetime(df["slot"], format="%H:%M")
    out = pd.DataFrame(index=df.index)
    out["to_pr"] = (df["direction"] == "to_pr").astype(int)
    out["weekday_num"] = pd.to_datetime(df["date"]).dt.weekday
    out["minute_of_day"] = slot.dt.hour * 60 + slot.dt.minute
    out["is_off_day"] = df["is_off_day"].astype(int)
    out["is_school_break"] = df["school_break"].fillna("").ne("").astype(int)
    for col in ("precip_mm", "snow_cm"):
        out[col] = pd.to_numeric(df[col], errors="coerce") if col in df else np.nan
    temp = pd.to_numeric(df["temp_c"], errors="coerce") if "temp_c" in df else pd.Series(np.nan, index=df.index)
    out["is_freezing"] = (temp <= 0).astype(int)
    return out[FEATURES]


def _model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=400, learning_rate=0.05,
        categorical_features=[FEATURES.index("weekday_num")], random_state=0,
    )


def load_main() -> pd.DataFrame:
    df = analyze.load()
    return df[df["route_rank"] == 0].dropna(subset=["travel_min"]).reset_index(drop=True)


def evaluate(df: pd.DataFrame) -> dict | None:
    days = sorted(df["date"].unique())
    if len(days) < MIN_DAYS:
        print(f"Not enough data for the model yet: {len(days)} of {MIN_DAYS} days.")
        return None
    cut = days[int(len(days) * 0.8)]
    train, test = df[df["date"] < cut], df[df["date"] >= cut]

    model = _model().fit(features(train), train["travel_min"])
    pred = model.predict(features(test))

    base_table = train.groupby(["direction", "weekday", "slot"])["travel_min"].median()
    base = test.join(base_table.rename("base"), on=["direction", "weekday", "slot"])["base"]
    base = base.fillna(train["travel_min"].median())

    imp = permutation_importance(model, features(test), test["travel_min"],
                                 scoring="neg_mean_absolute_error", n_repeats=5, random_state=0)
    importance = pd.Series(imp.importances_mean, index=FEATURES).sort_values(ascending=False)

    peak = test["travel_min"] >= test["travel_min"].quantile(0.75)
    return {
        "train_days": f"{train['date'].min()} to {train['date'].max()} ({train['date'].nunique()} days)",
        "test_days": f"{test['date'].min()} to {test['date'].max()} ({test['date'].nunique()} days)",
        "mae_model": mean_absolute_error(test["travel_min"], pred),
        "mae_base": mean_absolute_error(test["travel_min"], base),
        "mae_model_peak": mean_absolute_error(test.loc[peak, "travel_min"], pred[peak.values]),
        "mae_base_peak": mean_absolute_error(test.loc[peak, "travel_min"], base[peak]),
        "importance": importance,
    }


def write_report(r: dict) -> None:
    gain = 1 - r["mae_model"] / r["mae_base"]
    lines = [
        "# Travel-time model", "",
        f"Train: {r['train_days']}  ",
        f"Test: {r['test_days']}", "",
        "Mean absolute error on the test days (lower is better):", "",
        "| | All slots | Busiest 25% of trips |",
        "|---|---|---|",
        f"| Baseline (median per weekday + slot) | {r['mae_base']:.1f} min | {r['mae_base_peak']:.1f} min |",
        f"| Model | {r['mae_model']:.1f} min | {r['mae_model_peak']:.1f} min |",
        "",
        f"The model is {gain:.0%} {'better' if gain >= 0 else 'worse'} than the baseline overall.", "",
        "## What drives the prediction", "",
        "Permutation importance: how much the error grows (minutes) when a feature is shuffled.", "",
        "| Feature | Importance |", "|---|---|",
        *[f"| {k} | {v:.2f} |" for k, v in r["importance"].items()],
        "",
    ]
    analyze.REPORT_DIR.mkdir(exist_ok=True)
    (analyze.REPORT_DIR / "model.md").write_text("\n".join(lines), encoding="utf-8")


def predict_one(df: pd.DataFrame, depart: datetime, direction: str, precip: float,
                snow: float, temp: float | None) -> float:
    model = _model().fit(features(df), df["travel_min"])
    d = depart.date()
    flags = day_flags([d])[d]
    row = pd.DataFrame([{
        "direction": direction,
        "date": d,
        "slot": round_to_slot(depart),
        "is_off_day": flags["is_holiday"] or flags["is_bridge_day"],
        "school_break": flags["school_break"],
        "precip_mm": precip,
        "snow_cm": snow,
        "temp_c": temp if temp is not None else 5.0,
    }])
    return float(model.predict(features(row))[0])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--depart", help='local departure time, e.g. "2026-12-01 08:00"')
    ap.add_argument("--direction", choices=["to_pr", "to_home"], default="to_pr")
    ap.add_argument("--precip", type=float, default=0.0, help="precipitation mm/h")
    ap.add_argument("--snow", type=float, default=0.0, help="snowfall cm/h")
    ap.add_argument("--temp", type=float, default=None, help="temperature in C (only below/above 0 matters)")
    args = ap.parse_args()

    df = load_main()
    if args.depart:
        when = datetime.strptime(args.depart, "%Y-%m-%d %H:%M")
        minutes = predict_one(df, when, args.direction, args.precip, args.snow, args.temp)
        print(f"{args.direction} departing {when:%a %Y-%m-%d %H:%M}: about {minutes:.0f} min")
        return
    r = evaluate(df)
    if r is None:
        return
    write_report(r)
    print(f"MAE model {r['mae_model']:.1f} min vs baseline {r['mae_base']:.1f} min "
          f"-> {analyze.REPORT_DIR / 'model.md'}")


if __name__ == "__main__":
    main()
