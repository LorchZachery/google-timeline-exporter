#!/usr/bin/env python3
"""Summarize a Google Maps Timeline export: what's in it, dates covered, distance by travel mode,
most-visited places, and which export to run next. Changes nothing.

  python3 scripts/info.py Timeline.json
  python3 scripts/info.py location-history.json --from 2025-01-01 --until 2025-12-31 --unit mi
  python3 scripts/info.py takeout.zip --json
"""
import argparse
import collections
import json
import sys

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works with python3 -I too
from tlkit import (FORMAT_NAMES, MODE_LABELS, Names, TimelineError, check_range, plural, fmt_km, load, local, maps_link, parse_day,
                   place_label, tz_from_name)


def _range_warnings(tl, total_all, file_first, file_last):
    if tl.visits or tl.trips or tl.points:
        return []
    if not any(total_all):
        return ["The file has no visits, trips or raw points. It may be an empty export: on the phone, check that "
                "Timeline is on and has history, then export again."]
    return [f"Nothing in the chosen dates. The file covers {file_first:%Y-%m-%d} to {file_last:%Y-%m-%d}."]


def build(a):
    tz = tz_from_name(a.tz)
    tl = load(a.inputs, tz)
    total_all = (len(tl.visits), len(tl.trips), len(tl.points))
    after, before = (parse_day(a.after) if a.after else None), (parse_day(a.before) if a.before else None)
    check_range(after, before)
    file_first, file_last = tl.first_last()
    if after or before:
        tl.filter(after, before, tz=tz)
    names = Names(a.names)
    first, last = tl.first_last()
    by_mode = collections.defaultdict(lambda: [0, 0.0, 0.0])
    for t in tl.trips:
        m = by_mode[t.mode]
        m[0] += 1
        m[1] += t.distance_m or 0
        m[2] += t.minutes
    by_year = collections.defaultdict(lambda: [0, 0, 0.0])
    for v in tl.visits:
        by_year[local(v.start, tz).year][0] += 1
    for t in tl.trips:
        y = by_year[local(t.start, tz).year]
        y[1] += 1
        y[2] += t.distance_m or 0
    for p in tl.points:
        by_year[local(p.time, tz).year]
    places = {}
    for v in tl.visits:
        key = v.place_id or f"{v.lat:.4f},{v.lon:.4f}"
        e = places.setdefault(key, {"label": place_label(v, names, tl.frequent_places), "visits": 0, "minutes": 0.0,
                                    "lat": v.lat, "lon": v.lon, "place_id": v.place_id,
                                    "first": v.start, "last": v.start})
        e["visits"] += 1
        if v.level == 0:
            e["minutes"] += v.minutes
        e["last"] = max(e["last"], v.start)
    top = sorted(places.values(), key=lambda e: (-e["visits"], -e["minutes"]))[: a.top]
    days = sorted({local(x.start, tz).date() for x in tl.visits + tl.trips} | {local(p.time, tz).date() for p in tl.points})
    gaps = []
    for d1, d2 in zip(days, days[1:]):
        if (d2 - d1).days > a.gap_days:
            gaps.append((d1, d2, (d2 - d1).days - 1))
    gaps.sort(key=lambda g: -g[2])
    longest = max(tl.trips, key=lambda t: t.distance_m or 0, default=None)
    has_names = any(v.name for v in tl.visits)
    steps = []
    if tl.trips or tl.visits:
        steps.append("Map it in Google Earth or Google My Maps: `export.py INPUT --to kml` (use `--split month` "
                     "for My Maps, which takes 2,000 places per layer).")
        steps.append("GPX for Strava, Garmin, Gaia or OsmAnd: `export.py INPUT --to gpx` (`--split day` for one file per day).")
        steps.append("Spreadsheet of every visit and trip: `export.py INPUT --to xlsx`.")
    if by_mode.get("driving"):
        steps.append("Mileage log for taxes or reimbursement: `mileage.py INPUT --year YYYY`.")
    if tl.points and not tl.trips:
        steps.append("Raw points only: `export.py INPUT --to gpx --what points` draws one track per day.")
    report = {
        "inputs": a.inputs, "files_read": tl.files, "formats": [FORMAT_NAMES[f] for f in tl.formats],
        "first": first.isoformat() if first else None, "last": last.isoformat() if last else None,
        "days_with_data": len(days),
        "visits": len(tl.visits), "trips": len(tl.trips), "raw_points": len(tl.points),
        "in_file_before_date_filter": {"visits": total_all[0], "trips": total_all[1], "raw_points": total_all[2]},
        "duplicates_removed": tl.duplicates_removed, "place_names_in_file": has_names,
        "by_mode": [{"mode": MODE_LABELS.get(k, k), "trips": v[0], "km": round(v[1] / 1000, 1),
                     "miles": round(v[1] / 1609.344, 1), "hours": round(v[2] / 60, 1)}
                    for k, v in sorted(by_mode.items(), key=lambda kv: -kv[1][1])],
        "by_year": [{"year": y, "visits": v[0], "trips": v[1], "km": round(v[2] / 1000, 1),
                     "miles": round(v[2] / 1609.344, 1)} for y, v in sorted(by_year.items())],
        "top_places": [{"place": e["label"], "visits": e["visits"], "hours": round(e["minutes"] / 60, 1),
                        "lat": round(e["lat"], 6), "lon": round(e["lon"], 6), "place_id": e["place_id"],
                        "last_visit": local(e["last"], tz).date().isoformat(),
                        "map": maps_link(e["lat"], e["lon"], e["place_id"])} for e in top],
        "longest_trip": None if not longest else {
            "date": local(longest.start, tz).date().isoformat(), "mode": MODE_LABELS.get(longest.mode),
            "km": round((longest.distance_m or 0) / 1000, 1), "miles": round((longest.distance_m or 0) / 1609.344, 1)},
        "gaps": [{"from": g[0].isoformat(), "to": g[1].isoformat(), "days_missing": g[2]} for g in gaps[:5]],
        "trip_memories": len(tl.memories),
        "warnings": tl.warnings + tl.item_warnings() + _range_warnings(tl, total_all, file_first, file_last),
        "next_steps": steps,
    }
    return report


def to_markdown(r, unit):
    km = unit == "km"
    L = ["# Google Timeline export", ""]
    L.append(f"**Format:** {'; '.join(r['formats'])}")
    if r["first"]:
        L.append(f"**Dates:** {r['first'][:10]} to {r['last'][:10]} ({plural(r['days_with_data'], 'day')} with data)")
    L.append("")
    L.append("| | Count |\n|---|---|")
    L.append(f"| Visits (stays at a place) | {r['visits']:,} |")
    L.append(f"| Trips (moves between places) | {r['trips']:,} |")
    L.append(f"| Raw GPS points | {r['raw_points']:,} |")
    if r["duplicates_removed"]:
        L.append(f"| Duplicate entries removed | {r['duplicates_removed']:,} |")
    if r["by_mode"]:
        L += ["", "## Distance by travel mode", "", f"| Mode | Trips | Distance | Hours |", "|---|---|---|---|"]
        for m in r["by_mode"]:
            L.append(f"| {m['mode']} | {m['trips']:,} | {m['km'] if km else m['miles']:,} {unit} | {m['hours']:,} |")
    if len(r["by_year"]) > 1 or r["by_year"]:
        L += ["", "## By year", "", f"| Year | Visits | Trips | Distance |", "|---|---|---|---|"]
        for y in r["by_year"]:
            L.append(f"| {y['year']} | {y['visits']:,} | {y['trips']:,} | {y['km'] if km else y['miles']:,} {unit} |")
    if r["top_places"]:
        L += ["", "## Most visited places", "", "| Place | Visits | Hours | Last visit |", "|---|---|---|---|"]
        for p in r["top_places"]:
            L.append(f"| [{p['place']}]({p['map']}) | {p['visits']:,} | {p['hours']:,} | {p['last_visit']} |")
        if not r["place_names_in_file"]:
            L.append("")
            L.append("New Timeline exports have no place names, only coordinates and Google place IDs; the links open "
                     "each place in Google Maps. Add your own names with `--names places.csv`.")
    if r["longest_trip"]:
        lt = r["longest_trip"]
        L += ["", f"Longest trip: {lt['date']}, {lt['mode']}, {lt['km'] if km else lt['miles']:,} {unit}."]
    if r["gaps"]:
        L += ["", "## Biggest gaps (no data)", ""]
        for g in r["gaps"]:
            L.append(f"- {g['from']} to {g['to']}: {plural(g['days_missing'], 'day')} missing")
    if r["warnings"]:
        L += ["", "## Issues found", ""] + [f"- {w}" for w in r["warnings"]]
    if r["next_steps"]:
        L += ["", "## Suggested next steps", ""] + [f"- {s}" for s in r["next_steps"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", help="Timeline.json, location-history.json, Records.json, Semantic Location "
                                              "History files, a Takeout .zip, or a folder")
    ap.add_argument("--from", dest="after", help="only from this date (YYYY-MM-DD)")
    ap.add_argument("--until", dest="before", help="only up to this date (YYYY-MM-DD, inclusive)")
    ap.add_argument("--unit", choices=["km", "mi"], default="km", help="distance unit (default km)")
    ap.add_argument("--top", type=int, default=10, help="how many top places to list (default 10)")
    ap.add_argument("--gap-days", type=int, default=7, help="report gaps longer than this many days (default 7)")
    ap.add_argument("--names", help="CSV of your own place names (name + place_id, or name + lat + lon)")
    ap.add_argument("--tz", help="show times in this time zone (default: the offset Google recorded)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    a = ap.parse_args(argv)
    if not a.inputs:
        import find_files
        return find_files.main(["--json"] if a.json else [])
    try:
        r = build(a)
    except TimelineError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: can't read or write {e.filename or 'a file'} ({e.strerror or e}).", file=sys.stderr)
        return 1
    print(json.dumps(r, indent=2, ensure_ascii=False) if a.json else to_markdown(r, a.unit))
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
