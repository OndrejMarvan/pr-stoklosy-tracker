"""Collect one travel-time sample per direction (home <-> P+R Stokłosy), plus weather.

Run every 10 minutes (GitHub Actions cron). Each run appends rows to
data/YYYY-MM.csv. Only the Python standard library is used, so the job
starts fast and needs no installs.

Per run and direction TomTom returns the fastest route and up to two
alternatives (one request either way). Each route gets a row:
    route_rank 0  = fastest right now (what the main charts use)
    route_rank 1+ = alternatives, labelled by their main roads, so routes
                    like S8 vs Al. Jerozolimskie can be compared later.
Weather from Open-Meteo (free, no key) is added to every row of the run.

Environment variables:
    TOMTOM_API_KEY   required
    HOME_COORDS      "lat,lon" of home   (default: droga Hrabska, Falenty Nowe)
    PR_COORDS        "lat,lon" of the P+R (default: P+R Stokłosy)
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Warsaw")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

DEFAULT_HOME = "52.1365,20.9398"  # droga Hrabska, Falenty Nowe (street, not a house)
DEFAULT_PR = "52.1537293,21.0378769"  # P+R Stokłosy (metro M1 Stokłosy), Ursynów

TOMTOM_URL = "https://api.tomtom.com/routing/1/calculateRoute/{locs}/json"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_VARS = {
    "temperature_2m": "temp_c",
    "precipitation": "precip_mm",
    "rain": "rain_mm",
    "snowfall": "snow_cm",
    "weather_code": "weather_code",
    "cloud_cover": "cloud_pct",
    "wind_speed_10m": "wind_kmh",
}

FIELDS = [
    "timestamp_utc",
    "timestamp_local",
    "date",
    "weekday",
    "slot",
    "direction",
    "route_rank",
    "route_label",
    "route_roads",
    "travel_min",
    "no_traffic_min",
    "historic_min",
    "live_min",
    "delay_min",
    "length_km",
    *WEATHER_VARS.values(),
]


def round_to_slot(dt: datetime, minutes: int = 10) -> str:
    """Round a local datetime to the nearest slot, e.g. 07:34 -> '07:30'."""
    total = dt.hour * 60 + dt.minute + dt.second / 60
    slot = int(round(total / minutes) * minutes) % (24 * 60)
    return f"{slot // 60:02d}:{slot % 60:02d}"


def _get_json(url: str, retries: int = 3) -> dict:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if 400 <= err.code < 500 and err.code != 429:
                raise  # bad request or key: retrying will not help
            last_err = err
        except (urllib.error.URLError, TimeoutError) as err:
            last_err = err
        if attempt < retries - 1:
            time.sleep(_retry_wait(last_err, attempt))
    raise RuntimeError(f"request failed after {retries} tries: {_describe_error(last_err)}")


def _retry_wait(err: Exception, attempt: int) -> float:
    """Seconds to wait before the next try. Rate limits (429) get a longer pause:
    GitHub runners share IPs, so free APIs like Open-Meteo often throttle them."""
    if isinstance(err, urllib.error.HTTPError) and err.code == 429:
        try:
            return min(float(err.headers.get("Retry-After", "")), 30)
        except (TypeError, ValueError):
            return 10 * (attempt + 1)
    return 2 * (attempt + 1)


def _describe_error(err: Exception) -> str:
    """Error text plus the start of an HTTP error body (TomTom explains 401/403 there)."""
    if isinstance(err, urllib.error.HTTPError):
        try:
            body = err.read().decode("utf-8", "replace").strip()
        except Exception:
            body = ""
        if body:
            return f"{err} - {' '.join(body.split())[:300]}"
    return str(err)


def fetch_routes(origin: str, destination: str, key: str) -> dict:
    base = {
        "key": key,
        "traffic": "true",
        "travelMode": "car",
        "routeType": "fastest",
        "departAt": "now",
        "computeTravelTimeFor": "all",
    }
    extra = {"maxAlternatives": "2", "instructionsType": "coded", "language": "pl-PL"}
    url = TOMTOM_URL.format(locs=f"{origin}:{destination}")
    try:
        return _get_json(url + "?" + urllib.parse.urlencode({**base, **extra}))
    except urllib.error.HTTPError as err:
        # If TomTom ever rejects the extra options, still record the main route.
        if err.code != 400:
            raise
        return _get_json(url + "?" + urllib.parse.urlencode(base))


def fetch_weather(lat: float, lon: float) -> dict:
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "current": ",".join(WEATHER_VARS),
        "timezone": "Europe/Warsaw",
    }
    data = _get_json(WEATHER_URL + "?" + urllib.parse.urlencode(params), retries=4)
    current = data.get("current", {})
    return {col: current.get(var, "") for var, col in WEATHER_VARS.items()}


def route_roads(route: dict, top: int = 4) -> list[str]:
    """Main roads of a route, longest first, from TomTom guidance.

    Uses the road number for numbered roads (S8, DW634) and the street name
    otherwise. Distance per road = gap to the next instruction's offset.
    """
    instructions = route.get("guidance", {}).get("instructions", [])
    dist: dict[str, float] = defaultdict(float)
    for cur, nxt in zip(instructions, instructions[1:]):
        numbers = cur.get("roadNumbers") or []
        name = numbers[0] if numbers else cur.get("street", "")
        if name:
            dist[name] += nxt.get("routeOffsetInMeters", 0) - cur.get("routeOffsetInMeters", 0)
    return [name for name, d in sorted(dist.items(), key=lambda kv: -kv[1]) if d > 0][:top]


def route_label(roads: list[str]) -> str:
    """Short label from the two longest roads, e.g. 'S8 + Aleje Jerozolimskie'."""
    return " + ".join(roads[:2]) if roads else ""


def route_to_row(route: dict, rank: int, direction: str, now_utc: datetime, weather: dict) -> dict:
    summary = route["summary"]
    local = now_utc.astimezone(TZ)

    def minutes(field: str) -> float | str:
        value = summary.get(field)
        return round(value / 60, 2) if value is not None else ""

    roads = route_roads(route)
    return {
        "timestamp_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timestamp_local": local.strftime("%Y-%m-%d %H:%M:%S"),
        "date": local.strftime("%Y-%m-%d"),
        "weekday": local.strftime("%a"),
        "slot": round_to_slot(local),
        "direction": direction,
        "route_rank": rank,
        "route_label": route_label(roads),
        "route_roads": "|".join(roads),
        "travel_min": minutes("travelTimeInSeconds"),
        "no_traffic_min": minutes("noTrafficTravelTimeInSeconds"),
        "historic_min": minutes("historicTrafficTravelTimeInSeconds"),
        "live_min": minutes("liveTrafficIncidentsTravelTimeInSeconds"),
        "delay_min": minutes("trafficDelayInSeconds"),
        "length_km": round(summary.get("lengthInMeters", 0) / 1000, 2),
        **{col: weather.get(col, "") for col in WEATHER_VARS.values()},
    }


def append_rows(rows: list[dict], now_utc: datetime) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"{now_utc.astimezone(TZ):%Y-%m}.csv"
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            header = next(csv.reader(f), [])
        if header != FIELDS:
            _migrate(path)
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)
    return path


def _migrate(path: Path) -> None:
    """Rewrite a file with an older header to the current columns (new ones blank)."""
    with path.open(newline="", encoding="utf-8") as f:
        old = list(csv.DictReader(f))
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in old:
            row.setdefault("route_rank", 0)
            writer.writerow(row)


def _midpoint(a: str, b: str) -> tuple[float, float]:
    (lat1, lon1), (lat2, lon2) = (map(float, x.split(",")) for x in (a, b))
    return (lat1 + lat2) / 2, (lon1 + lon2) / 2


def main() -> int:
    key = os.environ.get("TOMTOM_API_KEY")
    if not key:
        print("TOMTOM_API_KEY is not set", file=sys.stderr)
        return 1
    home = os.environ.get("HOME_COORDS") or DEFAULT_HOME
    pr = os.environ.get("PR_COORDS") or DEFAULT_PR

    now_utc = datetime.now(timezone.utc)
    errors: list[str] = []
    try:
        weather = fetch_weather(*_midpoint(home, pr))
    except Exception as err:  # weather is a bonus; never lose a traffic sample over it
        weather = {}
        errors.append(f"weather: {_describe_error(err)}")

    rows = []
    for direction, (a, b) in {"to_pr": (home, pr), "to_home": (pr, home)}.items():
        try:
            data = fetch_routes(a, b, key)
            for rank, route in enumerate(data["routes"]):
                rows.append(route_to_row(route, rank, direction, now_utc, weather))
        except Exception as err:  # keep the other direction even if one fails
            errors.append(f"{direction}: {_describe_error(err)}")

    if rows:
        path = append_rows(rows, now_utc)
        for r in rows:
            print(f"{r['timestamp_local']} {r['direction']:8s} #{r['route_rank']} "
                  f"{r['travel_min']:>6} min  {r['route_label']} -> {path.name}")
    for e in errors:
        print(e, file=sys.stderr)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
