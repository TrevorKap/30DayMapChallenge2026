"""Build 24-NETWORK-germany-rail-travel/data/trains.json from gtfs.de DB feeds.

Picks one representative weekday, keeps every train running that day,
classifies by route short-name prefix, and writes compact per-trip
[minute, lon, lat] polylines for the browser to interpolate between.
"""
import csv
import json
import os

DATA = os.path.dirname(__file__) + "/data"
TARGET_DATE = "20261001"  # Thursday
WEEKDAY_COL = "thursday"

CATEGORY_PREFIXES = [
    ("high_speed", ("ICE", "RJ")),
    ("intercity", ("IC", "EC")),  # covers IC, EC, ECE
    ("night", ("EN", "NJ")),
]


def classify(short_name):
    name = (short_name or "").strip().upper()
    for cat, prefixes in CATEGORY_PREFIXES:
        if name.startswith(prefixes):
            return cat
    return "regional"


def active_service_ids(gtfs_dir, date, weekday_col):
    active = set()
    with open(f"{gtfs_dir}/calendar.txt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["start_date"] <= date <= row["end_date"] and row[weekday_col] == "1":
                active.add(row["service_id"])
    cal_dates = f"{gtfs_dir}/calendar_dates.txt"
    if os.path.exists(cal_dates):
        with open(cal_dates, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["date"] != date:
                    continue
                if row["exception_type"] == "1":
                    active.add(row["service_id"])
                elif row["exception_type"] == "2":
                    active.discard(row["service_id"])
    return active


def load_trips(gtfs_dir, service_ids):
    route_cat = {}
    with open(f"{gtfs_dir}/routes.txt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            route_cat[row["route_id"]] = classify(row["route_short_name"])

    trip_cat = {}
    with open(f"{gtfs_dir}/trips.txt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["service_id"] in service_ids:
                trip_cat[row["trip_id"]] = route_cat.get(row["route_id"], "regional")
    return trip_cat


def load_stops(gtfs_dir):
    stops = {}
    with open(f"{gtfs_dir}/stops.txt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                stops[row["stop_id"]] = (float(row["stop_lon"]), float(row["stop_lat"]))
            except ValueError:
                pass
    return stops


def to_minutes(hms):
    h, m, s = hms.split(":")
    return int(h) * 60 + int(m) + int(s) / 60


def load_trip_points(gtfs_dir, trip_cat, stops):
    rows_by_trip = {}
    with open(f"{gtfs_dir}/stop_times.txt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            tid = row["trip_id"]
            if tid not in trip_cat:
                continue
            ll = stops.get(row["stop_id"])
            if ll is None:
                continue
            rows_by_trip.setdefault(tid, []).append(
                (int(row["stop_sequence"]), to_minutes(row["arrival_time"]), ll)
            )

    trips = []
    for tid, pts in rows_by_trip.items():
        pts.sort(key=lambda p: p[0])
        if len(pts) < 2:
            continue
        poly = [[round(t, 1), round(lon, 4), round(lat, 4)] for _, t, (lon, lat) in pts]
        trips.append({"c": trip_cat[tid], "p": poly})
    return trips


def build(gtfs_dir):
    service_ids = active_service_ids(gtfs_dir, TARGET_DATE, WEEKDAY_COL)
    trip_cat = load_trips(gtfs_dir, service_ids)
    stops = load_stops(gtfs_dir)
    return load_trip_points(gtfs_dir, trip_cat, stops)


def main():
    trips = build(f"{DATA}/gtfs_fv") + build(f"{DATA}/gtfs_rv")
    counts = {}
    for t in trips:
        counts[t["c"]] = counts.get(t["c"], 0) + 1
    print("trips by category:", counts, "total:", len(trips))

    out_path = f"{DATA}/trains.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(trips, f, separators=(",", ":"))
    print("wrote", out_path, os.path.getsize(out_path) / 1e6, "MB")

    # unique stop-to-stop edges inside Germany's bbox, drawn as the static track layer
    in_de = lambda lon, lat: 5.5 <= lon <= 15.2 and 47.2 <= lat <= 55.1
    edges = set()
    for t in trips:
        for a, b in zip(t["p"], t["p"][1:]):
            A, B = (a[1], a[2]), (b[1], b[2])
            if A != B and in_de(*A) and in_de(*B):
                edges.add((A, B) if A < B else (B, A))
    geo = {"type": "Feature", "properties": {},
           "geometry": {"type": "MultiLineString", "coordinates": [[list(a), list(b)] for a, b in edges]}}
    with open(f"{DATA}/tracks.geojson", "w", encoding="utf-8") as f:
        json.dump(geo, f, separators=(",", ":"))
    print("tracks:", len(edges), "edges")


if __name__ == "__main__":
    main()
