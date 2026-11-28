import csv

import matplotlib

matplotlib.use("Agg")

import commute.analyze as a
from commute.collect import FIELDS


def test_report_builds_from_weekend_only_data(tmp_path, monkeypatch):
    """First samples are often a Saturday: no Mon-Fri data must not crash the report."""
    data, reports = tmp_path / "data", tmp_path / "reports"
    data.mkdir()
    with (data / "2026-11.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for direction in a.DIRECTIONS:
            for slot in ("07:30", "16:30"):
                w.writerow({"date": "2026-11-28", "weekday": "Sat", "slot": slot,
                            "direction": direction, "route_rank": 0, "route_label": "S8",
                            "travel_min": 20, "length_km": 15, "precip_mm": 0, "snow_cm": 0})
    monkeypatch.setattr(a, "DATA_DIR", data)
    monkeypatch.setattr(a, "REPORT_DIR", reports)
    a.main()
    assert (reports / "summary.md").exists()
