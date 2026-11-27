"""Polish public holidays and Mazowieckie school breaks, as day-level flags.

School breaks follow the MEN school-year calendar for mazowieckie.
Add the next school year here when MEN publishes it (usually in May).
"""

from __future__ import annotations

from datetime import date, timedelta

# (first day off, last day off, name) - mazowieckie
SCHOOL_BREAKS = [
    # 2026/2027
    (date(2026, 12, 23), date(2027, 1, 3), "christmas"),
    (date(2027, 1, 30), date(2027, 2, 14), "winter_ferie"),
    (date(2027, 3, 25), date(2027, 3, 30), "easter"),
    (date(2027, 6, 26), date(2027, 8, 31), "summer"),
]


def school_break(d: date) -> str:
    """Name of the school break on day d, or '' on a normal school day/weekend."""
    for start, end, name in SCHOOL_BREAKS:
        if start <= d <= end:
            return name
    return ""


def _pl_holidays(years):
    try:
        import holidays

        return holidays.country_holidays("PL", years=sorted(set(years)))
    except ImportError:
        return {}


def day_flags(dates) -> dict[date, dict]:
    """Flags for each date: is_holiday, is_bridge_day, school_break."""
    dates = sorted(set(dates))
    pl = _pl_holidays(d.year for d in dates) if dates else {}
    out = {}
    for d in dates:
        # a working day squeezed between a holiday and a weekend ("długi weekend")
        prev_off = (d - timedelta(days=1)) in pl or (d - timedelta(days=1)).weekday() >= 5
        next_off = (d + timedelta(days=1)) in pl or (d + timedelta(days=1)).weekday() >= 5
        is_bridge = d.weekday() < 5 and d not in pl and prev_off and next_off and (
            (d - timedelta(days=1)) in pl or (d + timedelta(days=1)) in pl
        )
        out[d] = {
            "is_holiday": d in pl,
            "is_bridge_day": bool(is_bridge),
            "school_break": school_break(d),
        }
    return out
