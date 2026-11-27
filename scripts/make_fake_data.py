"""Write a month of FAKE samples in the real CSV format, for trying the pipeline.

    python scripts/make_fake_data.py /tmp/fake && \\
    COMMUTE_DATA_DIR=/tmp/fake/data COMMUTE_REPORT_DIR=/tmp/fake/reports python -m commute.analyze

Never point it at the real data/ folder.
"""

from __future__ import annotations

import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import commute.collect as c  # noqa: E402

ROUTES = {
    "to_pr": [("S2 + Puławska", 12.4, 1.00), ("Aleja Krakowska + Poleczki", 11.8, 1.05),
              ("DW721 + Puławska", 13.1, 1.08)],
    "to_home": [("Puławska + S2", 12.6, 1.00), ("Poleczki + Aleja Krakowska", 11.9, 1.04),
                ("Puławska + DW721", 13.2, 1.07)],
}


def main(out: Path) -> None:
    c.DATA_DIR = out / "data"
    rnd = random.Random(1)
    t = datetime(2026, 11, 2, tzinfo=timezone.utc)
    end = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rain_until = t
    while t < end:
        loc = t.astimezone(c.TZ)
        h = loc.hour + loc.minute / 60
        workday = loc.weekday() < 5 and loc.date().day != 11  # 11 Nov holiday
        if t >= rain_until and rnd.random() < 0.01:
            rain_until = t + timedelta(hours=rnd.uniform(1, 5))
        raining = t < rain_until
        weather = {"temp_c": round(4 + 3 * math.sin(h / 24 * 2 * math.pi), 1),
                   "precip_mm": round(rnd.uniform(0.2, 2.0), 1) if raining else 0.0,
                   "rain_mm": 0.0, "snow_cm": 0.0, "weather_code": 61 if raining else 3,
                   "cloud_pct": 100 if raining else 60, "wind_kmh": 12.0}
        weather["rain_mm"] = weather["precip_mm"]
        rows = []
        for direction, peak in (("to_pr", 8.2), ("to_home", 16.6)):
            amp = (20 if workday else 4) * math.exp(-((h - peak) / 1.1) ** 2)
            if loc.weekday() == 4 and direction == "to_home":
                amp *= 1.25
            base = 15 + amp * (1.25 if raining else 1.0)
            options = sorted(
                ((label, km, base * f + rnd.gauss(0, 2.5)) for label, km, f in ROUTES[direction]),
                key=lambda r: r[2],
            )
            for rank, (label, km, minutes) in enumerate(options):
                route = {"summary": {"travelTimeInSeconds": minutes * 60, "lengthInMeters": km * 1000,
                                     "noTrafficTravelTimeInSeconds": 1200,
                                     "trafficDelayInSeconds": max(0, minutes - 20) * 60}}
                row = c.route_to_row(route, rank, direction, t, weather)
                row["route_label"] = label
                rows.append(row)
        c.append_rows(rows, t)
        t += timedelta(minutes=10)
    print(f"fake data in {c.DATA_DIR}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/make_fake_data.py OUTPUT_DIR")
    main(Path(sys.argv[1]))
