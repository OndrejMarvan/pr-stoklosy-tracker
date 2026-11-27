from datetime import date, datetime, timedelta, timezone

import pandas as pd

from commute.calendar_pl import day_flags, school_break
from commute.model import FEATURES, features


def test_school_breaks_mazowieckie():
    assert school_break(date(2027, 2, 3)) == "winter_ferie"
    assert school_break(date(2026, 12, 28)) == "christmas"
    assert school_break(date(2027, 3, 1)) == ""


def test_bridge_day():
    flags = day_flags([date(2025, 5, 2), date(2026, 11, 11), date(2026, 11, 12)])
    assert flags[date(2025, 5, 2)]["is_bridge_day"]       # Fri between 1 May and weekend
    assert flags[date(2026, 11, 11)]["is_holiday"]
    assert not flags[date(2026, 11, 12)]["is_bridge_day"]  # Thursday, not next to weekend


def test_features_shape_and_freezing_flag():
    df = pd.DataFrame({
        "direction": ["to_pr", "to_home"],
        "date": [date(2026, 12, 1), date(2026, 12, 1)],
        "slot": ["08:00", "17:30"],
        "is_off_day": [False, False],
        "school_break": ["", "christmas"],
        "precip_mm": [0.0, 1.2],
        "snow_cm": [0.0, 0.0],
        "temp_c": [3.0, -1.0],
    })
    X = features(df)
    assert list(X.columns) == FEATURES
    assert X["minute_of_day"].tolist() == [480, 1050]
    assert X["is_freezing"].tolist() == [0, 1]
    assert X["is_school_break"].tolist() == [0, 1]
