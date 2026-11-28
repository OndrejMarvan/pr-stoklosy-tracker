import csv
from datetime import datetime, timezone

import commute.collect as c
from commute.collect import TZ, round_to_slot, route_label, route_roads, route_to_row

SUMMARY = {
    "lengthInMeters": 18500,
    "travelTimeInSeconds": 2700,
    "trafficDelayInSeconds": 900,
    "noTrafficTravelTimeInSeconds": 1500,
    "historicTrafficTravelTimeInSeconds": 2400,
    "liveTrafficIncidentsTravelTimeInSeconds": 2650,
}
GUIDANCE = {
    "instructions": [
        {"routeOffsetInMeters": 0, "street": "droga Hrabska"},
        {"routeOffsetInMeters": 1500, "roadNumbers": ["S8"], "street": "Trasa Salomea-Wolica"},
        {"routeOffsetInMeters": 9000, "street": "Aleje Jerozolimskie"},
        {"routeOffsetInMeters": 15000, "street": "Emilii Plater"},
        {"routeOffsetInMeters": 18500},
    ]
}
WEATHER = {"temp_c": 3.1, "precip_mm": 0.4, "rain_mm": 0.4, "snow_cm": 0.0,
           "weather_code": 61, "cloud_pct": 100, "wind_kmh": 14.0}


def test_round_to_slot():
    assert round_to_slot(datetime(2026, 12, 1, 7, 34, tzinfo=TZ)) == "07:30"
    assert round_to_slot(datetime(2026, 12, 1, 7, 35, tzinfo=TZ)) == "07:40"
    assert round_to_slot(datetime(2026, 12, 1, 23, 56, tzinfo=TZ)) == "00:00"


def test_route_roads_and_label():
    roads = route_roads({"guidance": GUIDANCE})
    assert roads == ["S8", "Aleje Jerozolimskie", "Emilii Plater", "droga Hrabska"]
    assert route_label(roads) == "S8 + Aleje Jerozolimskie"
    assert route_roads({}) == []


def test_route_to_row_local_time_minutes_and_weather():
    route = {"summary": SUMMARY, "guidance": GUIDANCE}
    # 06:58 UTC on 1 Dec = 07:58 in Warsaw (CET)
    row = route_to_row(route, 0, "to_pr", datetime(2026, 12, 1, 6, 58, tzinfo=timezone.utc), WEATHER)
    assert row["timestamp_local"] == "2026-12-01 07:58:00"
    assert row["weekday"] == "Tue"
    assert row["slot"] == "08:00"
    assert row["travel_min"] == 45.0
    assert row["delay_min"] == 15.0
    assert row["length_km"] == 18.5
    assert row["route_label"] == "S8 + Aleje Jerozolimskie"
    assert row["rain_mm"] == 0.4
    assert set(row) == set(c.FIELDS)


def test_missing_fields_stay_blank():
    row = route_to_row({"summary": {"travelTimeInSeconds": 600}}, 1, "to_home",
                       datetime(2026, 7, 1, 15, 0, tzinfo=timezone.utc), {})
    assert row["historic_min"] == ""
    assert row["temp_c"] == ""
    assert row["timestamp_local"].endswith("17:00:00")  # CEST in summer


def test_old_header_is_migrated(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "DATA_DIR", tmp_path)
    old = tmp_path / "2026-12.csv"
    old.write_text("timestamp_utc,direction,travel_min\n2026-12-01T06:00:00Z,to_pr,30\n")
    now = datetime(2026, 12, 1, 6, 10, tzinfo=timezone.utc)
    c.append_rows([route_to_row({"summary": SUMMARY}, 0, "to_pr", now, WEATHER)], now)
    rows = list(csv.DictReader(old.open()))
    assert list(rows[0]) == c.FIELDS
    assert rows[0]["travel_min"] == "30" and rows[0]["route_rank"] == "0"
    assert rows[1]["travel_min"] == "45.0"


def test_describe_error_includes_http_body():
    import io
    import urllib.error

    err = urllib.error.HTTPError("https://x", 401, "Unauthorized", {}, io.BytesIO(b"<h1>Developer\n Inactive</h1>"))
    assert c._describe_error(err) == "HTTP Error 401: Unauthorized - <h1>Developer Inactive</h1>"
    assert c._describe_error(ValueError("boom")) == "boom"


def test_get_json_waits_longer_on_rate_limit(monkeypatch):
    import io
    import urllib.error

    calls, waits = [], []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO(b"slow down"))
        return Resp(b'{"ok": 1}')

    monkeypatch.setattr(c.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(c.time, "sleep", waits.append)
    assert c._get_json("https://x") == {"ok": 1}
    assert waits == [10]
