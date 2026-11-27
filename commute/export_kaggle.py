"""Build a Kaggle-ready dataset folder from the collected data.

    python -m commute.export_kaggle
    kaggle datasets create -p kaggle_export      # first upload
    kaggle datasets version -p kaggle_export -m "Monthly update"   # later updates

Before the first upload, check that TomTom's terms allow publishing
travel times derived from their API (see the README, "Publishing").
"""

from __future__ import annotations

import json
from pathlib import Path

from commute import analyze

OUT_DIR = analyze.ROOT / "kaggle_export"
SLUG = "warsaw-park-and-ride-stoklosy-travel-times"

COLUMNS = {
    "timestamp_utc": "When the sample was taken (UTC)",
    "timestamp_local": "Same moment in Europe/Warsaw time",
    "date": "Local date",
    "weekday": "Mon..Sun",
    "slot": "Local time rounded to the nearest 10 minutes",
    "direction": "to_pr = SW suburbs (Falenty Nowe) -> P+R Stokłosy (metro M1, Ursynów); to_home = reverse",
    "route_rank": "0 = fastest route at that moment, 1-2 = alternatives",
    "route_label": "Two longest roads of the route, e.g. 'S8 + Aleje Jerozolimskie'",
    "route_roads": "Up to four longest roads, '|'-separated",
    "travel_min": "Predicted travel time with live traffic (minutes)",
    "no_traffic_min": "Travel time with free-flowing traffic (minutes)",
    "historic_min": "Travel time from historical traffic for that time (minutes)",
    "live_min": "Travel time from live incidents (minutes)",
    "delay_min": "Delay caused by traffic (minutes)",
    "length_km": "Route length (km)",
    "temp_c": "Air temperature at 2 m (C), Open-Meteo",
    "precip_mm": "Precipitation (mm), Open-Meteo",
    "rain_mm": "Rain (mm), Open-Meteo",
    "snow_cm": "Snowfall (cm), Open-Meteo",
    "weather_code": "WMO weather code, Open-Meteo",
    "cloud_pct": "Cloud cover (%), Open-Meteo",
    "wind_kmh": "Wind speed at 10 m (km/h), Open-Meteo",
    "is_holiday": "Polish public holiday",
    "is_bridge_day": "Working day between a holiday and a weekend",
    "school_break": "Mazowieckie school break name, empty on school days",
}


def build(username: str = "ondrejmarvan") -> Path:
    df = analyze.load().drop(columns=["is_off_day"])
    df = df.sort_values(["timestamp_utc", "direction", "route_rank"])
    OUT_DIR.mkdir(exist_ok=True)
    csv_name = "warsaw_commute.csv"
    df[list(COLUMNS)].to_csv(OUT_DIR / csv_name, index=False)

    first, last, days = df["date"].min(), df["date"].max(), df["date"].nunique()
    meta = {
        "title": "Warsaw P+R Stokłosy Drive Times (10-min, live traffic)",
        "subtitle": "Car travel times SW suburbs <-> P+R Stokłosy every 10 min, with weather",
        "id": f"{username}/{SLUG}",
        "licenses": [{"name": "other"}],
        "keywords": ["transportation", "time series", "europe", "weather"],
        "resources": [{
            "path": csv_name,
            "description": "One row per sample, direction and route variant",
            "schema": {"fields": [{"name": k, "description": v} for k, v in COLUMNS.items()]},
        }],
    }
    (OUT_DIR / "dataset-metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False),
                                                   encoding="utf-8")
    card = f"""# Warsaw P+R Stokłosy Drive Times

Car travel time between the south-west suburbs of Warsaw (Falenty Nowe, Raszyn area)
and the P+R Stokłosy car park at metro M1 Stokłosy (Ursynów), sampled **every 10 minutes,
24/7**, in both directions, with up to three route variants and the weather at the same
moment. Useful for park-and-ride commuting: when to leave to catch the metro.

- Period: {first} to {last} ({days} days), {len(df):,} rows
- Traffic: TomTom Routing API (live + historic + free-flow travel times)
- Weather: Open-Meteo (CC BY 4.0)
- Calendar: Polish public holidays, bridge days, Mazowieckie school breaks
- Collector code: https://github.com/OndrejMarvan/pr-stoklosy-tracker

## Ideas
- When to leave to save the most time, per weekday
- How much rain or snow slows the commute
- Forecast travel time from calendar + weather
- Which route wins at which time of day
- Compare with the city-centre commute dataset (same origin, same method)

## Notes
- GitHub Actions runs on a schedule that can be a few minutes late or skip a run,
  so use `slot` for grouping and `timestamp_utc` for exact times.
- Travel times are routing-engine estimates, not GPS traces of real drives.
"""
    (OUT_DIR / "README.md").write_text(card, encoding="utf-8")
    return OUT_DIR


if __name__ == "__main__":
    print(f"Kaggle folder ready: {build()}")
