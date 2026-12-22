#!/usr/bin/env python3
"""Build a mileage log from Google Maps Timeline: every drive with date, times, from, to and miles,
ready for a tax deduction, an expense report or reimbursement.

  python3 scripts/mileage.py Timeline.json --year 2026                    # -> mileage-2026.xlsx
  python3 scripts/mileage.py location-history.json --from 2026-07-01 --until 2026-09-30 -o q3.csv
  python3 scripts/mileage.py Timeline.json --year 2026 --names places.csv --weekdays --min-miles 1
  python3 scripts/mileage.py Timeline.json --year 2026 --rate 0.50          # your employer's rate

Each drive is one row. Purpose and Business columns are left blank for the user to fill in: a log is only
valid with the business purpose written down. The IRS standard rate for the drive's date is filled in
(2026: 72.5 cents Jan-Jun, 76 cents Jul-Dec) so the Value column shows what each business mile is worth.
This is a record-keeping aid, not tax advice.
"""
import argparse
import bisect
import collections
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works with python3 -I too
from tablekit import Formula, write_csv, write_xlsx
from tlkit import (DRIVING_MODES, HOME_TYPES, MODE_LABELS, Names, TimelineError, Trip, _utc, check_range, haversine_m, load,
                   local, parse_day, parse_modes, place_label, plural, tz_from_name)

# IRS standard mileage rates, dollars per mile: (first day, business, medical/moving, charity)
IRS_RATES = [
    (dt.date(2013, 1, 1), 0.565, 0.24, 0.14), (dt.date(2014, 1, 1), 0.56, 0.235, 0.14),
    (dt.date(2015, 1, 1), 0.575, 0.23, 0.14), (dt.date(2016, 1, 1), 0.54, 0.19, 0.14),
    (dt.date(2017, 1, 1), 0.535, 0.17, 0.14), (dt.date(2018, 1, 1), 0.545, 0.18, 0.14),
    (dt.date(2019, 1, 1), 0.58, 0.20, 0.14), (dt.date(2020, 1, 1), 0.575, 0.17, 0.14),
    (dt.date(2021, 1, 1), 0.56, 0.16, 0.14), (dt.date(2022, 1, 1), 0.585, 0.18, 0.14),
    (dt.date(2022, 7, 1), 0.625, 0.22, 0.14), (dt.date(2023, 1, 1), 0.655, 0.22, 0.14),
    (dt.date(2024, 1, 1), 0.67, 0.21, 0.14), (dt.date(2025, 1, 1), 0.70, 0.21, 0.14),
    (dt.date(2026, 1, 1), 0.725, 0.205, 0.14), (dt.date(2026, 7, 1), 0.76, 0.235, 0.14),
]
RATES_KNOWN_UNTIL = dt.date(2026, 12, 31)
KIND_COL = {"business": 1, "medical": 2, "moving": 2, "charity": 3}
MI = 1609.344


def irs_rate(day, kind="business"):
    if day < IRS_RATES[0][0]:
        return None
    rate = None
    for row in IRS_RATES:
        if day >= row[0]:
            rate = row[KIND_COL[kind]]
    return rate


def _join_stops(trips, minutes):
    """Merge drives separated by a stop shorter than `minutes` (gas, drive-through, traffic light read as a stop)."""
    if minutes <= 0 or not trips:
        return trips, 0
    out, merged = [trips[0]], 0
    for t in trips[1:]:
        prev = out[-1]
        gap = (_utc(t.start) - _utc(prev.end)).total_seconds() / 60
        if 0 <= gap <= minutes and haversine_m(prev.elat, prev.elon, t.slat, t.slon) < 1000:
            n = Trip(prev.start, t.end, prev.slat, prev.slon, t.elat, t.elon, (prev.distance_m or 0) + (t.distance_m or 0),
                     prev.mode, prev.raw_mode, None, prev.path + t.path, prev.source)
            n.distance_source = prev.distance_source if prev.distance_source == t.distance_source else "mixed"
            out[-1] = n
            merged += 1
        else:
            out.append(t)
    return out, merged


class _VisitIndex:
    """Visits sorted by end time and by start time, so each drive looks only at visits within 45 minutes."""

    def __init__(self, visits):
        self.by = {}
        for before in (True, False):
            vs = sorted(visits, key=lambda v: _utc(v.end if before else v.start))
            self.by[before] = ([_utc(v.end if before else v.start) for v in vs], vs)

    def near(self, when, before, window=dt.timedelta(minutes=45)):
        keys, vs = self.by[before]
        w = _utc(when)
        return vs[bisect.bisect_left(keys, w - window):bisect.bisect_right(keys, w + window)]


def _kind(v, frequent, label):
    """'Home', 'Work' or '' for a drive end, from Google's own place type, so it survives the user's names."""
    if v is not None:
        k = HOME_TYPES.get(v.semantic) or (frequent or {}).get(v.place_id, "")
        if k in ("Home", "Work"):
            return k
    return label if label in ("Home", "Work") else ""


def _endpoint_label(tl, names, lat, lon, when, before, tz, index=None):
    """Label of the visit next to a trip end: the one ending at the trip start, or starting at the trip end."""
    best = None
    for v in (index or _VisitIndex(tl.visits)).near(when, before):
        edge = v.end if before else v.start
        gap = abs((_utc(edge) - _utc(when)).total_seconds())
        if gap > 45 * 60:
            continue
        d = haversine_m(v.lat, v.lon, lat, lon)
        if d > 800:
            continue
        score = gap / 60 + d / 100
        if best is None or score < best[0]:
            best = (score, v)
    if best:
        return place_label(best[1], names, tl.frequent_places), best[1]
    if names:
        n = names.lookup("", lat, lon)
        if n:
            return n, None
    return f"{lat:.5f}, {lon:.5f}", None


def build(a):
    tz = tz_from_name(a.tz)
    tl = load(a.inputs, tz)
    names = Names(a.names)
    if a.year:
        after, before = dt.date(a.year, 1, 1), dt.date(a.year, 12, 31)
    else:
        after = parse_day(a.after) if a.after else None
        before = parse_day(a.before) if a.before else None
    check_range(after, before)
    modes = parse_modes(a.mode or ["driving,motorcycling"])
    all_trips = len(tl.trips)
    first, last = tl.first_last()
    unknown = [] if "unknown" in modes else [
        t for t in tl.trips if t.mode == "unknown" and (t.distance_m or 0) >= 1000 and t.start is not None
        and (after is None or local(t.start, tz).date() >= after)
        and (before is None or local(t.start, tz).date() <= before)]
    tl.filter(after, before, modes, tz)
    trips, merged = _join_stops(tl.trips, a.join_stops)
    unit_m = MI if a.unit == "mi" else 1000.0
    min_m = (a.min_miles or 0) * (MI if a.unit == "mi" else 1000)
    rows, warnings = [], list(tl.warnings) + tl.item_warnings()
    if unknown:
        far = sum(t.distance_m or 0 for t in unknown) / unit_m
        warnings.append(f"{plural(len(unknown), 'trip')} ({far:,.1f} {a.unit}) had no travel mode in Google's data and "
                        "were left out, so the log can be short some drives. To add them: "
                        "--mode driving,motorcycling,unknown, then delete the rows that weren't drives.")
    skipped_short = skipped_weekend = 0
    index = _VisitIndex(tl.visits)
    for t in trips:
        s, e = local(t.start, tz), local(t.end, tz)
        if (t.distance_m or 0) < min_m:
            skipped_short += 1
            continue
        if a.weekdays and s.weekday() >= 5:
            skipped_weekend += 1
            continue
        frm, fv = _endpoint_label(tl, names, t.slat, t.slon, t.start, True, tz, index)
        to, tv = _endpoint_label(tl, names, t.elat, t.elon, t.end, False, tz, index)
        dist = (t.distance_m or 0) / unit_m
        notes = []
        kinds = {_kind(fv, tl.frequent_places, frm), _kind(tv, tl.frequent_places, to)}
        if kinds == {"Home", "Work"}:
            notes.append("Commute (home to a regular workplace is usually not deductible)")
        if t.distance_source in ("straight line", "path", "mixed"):
            notes.append(f"distance from {t.distance_source}")
        if a.rate is not None:
            rate = a.rate
        else:
            rate = irs_rate(s.date(), a.rate_type)
            if a.unit == "km" and rate is not None:
                rate = round(rate / 1.609344, 4)
        rows.append({
            "date": s.date(), "weekday": s.strftime("%a"), "start": s.replace(tzinfo=None).time().replace(second=0, microsecond=0),
            "end": e.replace(tzinfo=None).time().replace(second=0, microsecond=0), "from": frm, "to": to,
            "distance": round(dist, 1), "exact": dist, "mode": MODE_LABELS.get(t.mode, t.mode), "purpose": "", "business": "",
            # value = the Miles shown x rate, so the spreadsheet adds up when checked by hand
            "notes": "; ".join(notes), "rate": rate,
            "value": round(round(dist, 1) * rate, 2) if rate is not None else None,
            "from_coords": f"{t.slat:.5f}, {t.slon:.5f}", "to_coords": f"{t.elat:.5f}, {t.elon:.5f}",
            "minutes": round(t.minutes),
        })
    if not rows:
        span = f" The file covers {first:%Y-%m-%d} to {last:%Y-%m-%d}." if first else ""
        raise TimelineError("No drives found for these dates and filters." + span + " Run info.py to see the dates "
                            "and travel modes in the file (Timeline must have been on while driving).")
    if a.rate is None and any(r["date"] > RATES_KNOWN_UNTIL for r in rows):
        warnings.append(f"Some drives are after {RATES_KNOWN_UNTIL}; this version only knows IRS rates up to then and "
                        "used the last one. Check irs.gov for the current rate or pass --rate.")
    if a.rate is None and any(r["rate"] is None for r in rows):
        warnings.append("Drives before 2013 have no IRS rate here; pass --rate to fill them in.")
    months = collections.OrderedDict()
    for r in rows:
        m = months.setdefault(r["date"].strftime("%Y-%m"), [0, 0.0, 0.0])
        m[0] += 1
        m[1] += r["distance"]
        m[2] += r["value"] or 0
    routes = collections.Counter((r["from"], r["to"]) for r in rows)
    total = round(sum(r["distance"] for r in rows), 1)
    out = a.output or _default_name(a, after, before)
    if os.path.exists(out) and not a.overwrite:
        raise TimelineError(f"{out} already exists; pass --overwrite or choose another -o.")
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    U = "Miles" if a.unit == "mi" else "Km"
    rate_h = f"Rate ($/{'mile' if a.unit == 'mi' else 'km'})"
    vlabel = "Value if business ($)" if a.rate_type == "business" or a.rate is not None else f"Value at {a.rate_type} rate ($)"
    headers = ["Date", "Day", "Start", "End", "From", "To", U, "Purpose", "Business? (Y/N)", "Notes", rate_h,
               vlabel, "From (lat, lon)", "To (lat, lon)", "Minutes"]
    keys = ["date", "weekday", "start", "end", "from", "to", "distance", "purpose", "business", "notes", "rate", "value",
            "from_coords", "to_coords", "minutes"]
    data = [[r[k] for k in keys] for r in rows]
    if out.lower().endswith(".csv"):
        write_csv(out, headers, data)
    else:
        n = len(data) + 1  # last data row; formulas follow rows the user deletes
        total_row = ["Total", "", "", "", Formula(f'COUNT(A2:A{n})&" drives"', plural(len(rows), "drive")), "",
                     Formula(f"SUM(G2:G{n})", total), "", "", "", "",
                     Formula(f"SUM(L2:L{n})", round(sum(r["value"] or 0 for r in rows), 2)), "", "", ""]
        summary = [[k, v[0], round(v[1], 1), round(v[2], 2)] for k, v in months.items()]
        m = len(summary) + 1
        summary.append(["Total", Formula(f"SUM(B2:B{m})", len(rows)), Formula(f"SUM(C2:C{m})", total),
                        Formula(f"SUM(D2:D{m})", round(sum(v[2] for v in months.values()), 2))])
        route_rows = [[f, t, n] for (f, t), n in routes.most_common(50)]
        about = [["Made from", ", ".join(os.path.basename(x) for x in a.inputs)],
                 ["Dates", f"{rows[0]['date']} to {rows[-1]['date']}"],
                 ["Rate used", f"{a.rate} per {'mile' if a.unit == 'mi' else 'km'} (yours)" if a.rate is not None
                  else f"IRS standard {a.rate_type} rate for each drive's date"],
                 ["How to use", "Fill in Purpose and Business for each business drive; delete personal drives or mark N."],
                 ["Records", "The IRS asks for date, destination, business purpose and miles for each trip, recorded "
                             "at or near the time. Keep this file with your notes."],
                 ["Distances", "Google's own route distances from Timeline; rows marked in Notes were estimated."],
                 ["Not tax advice", "Check with a tax professional for what you can deduct."]]
        write_xlsx(out, [("Mileage log", headers, data + [total_row],
                          [11, 5, 8, 8, 28, 28, 8, 30, 10, 34, 10, 12, 20, 20, 8], [len(data) + 1], 1),
                         ("By month", ["Month", "Drives", U, vlabel], summary, [10, 8, 10, 14],
                          [len(summary)], 1),
                         ("Frequent routes", ["From", "To", "Drives"], route_rows, [30, 30, 8]),
                         ("About", ["Item", "Detail"], about, [16, 100])])
    return {"output": out, "drives": len(rows), "distance": total, "unit": a.unit, "rate_type": a.rate_type,
            "value": round(sum(r["value"] or 0 for r in rows), 2),
            "first": rows[0]["date"].isoformat(), "last": rows[-1]["date"].isoformat(),
            "by_month": [{"month": k, "drives": v[0], "distance": round(v[1], 1), "value": round(v[2], 2)}
                         for k, v in months.items()],
            "top_routes": [{"from": f, "to": t, "drives": n} for (f, t), n in routes.most_common(5)],
            "rates": sorted({r["rate"] for r in rows if r["rate"] is not None}),
            "rate_source": "user" if a.rate is not None else f"IRS standard {a.rate_type}",
            "merged_stops": merged, "skipped_short": skipped_short, "skipped_weekend": skipped_weekend,
            "trips_in_file": all_trips, "commute_rows": sum(1 for r in rows if r["notes"].startswith("Commute")),
            "warnings": warnings}


def _default_name(a, after, before):
    if a.year:
        return f"mileage-{a.year}.xlsx"
    if after or before:
        return f"mileage-{after or 'start'}-to-{before or 'end'}.xlsx"
    return "mileage-log.xlsx"


def to_markdown(r):
    u = r["unit"]
    L = [f"**Done:** mileage log with {plural(r['drives'], 'drive')} written to `{r['output']}`", "",
         "| | |", "|---|---|",
         f"| Dates | {r['first']} to {r['last']} |",
         f"| Drives | {r['drives']:,} |",
         f"| Total distance | {r['distance']:,} {u} |",
         f"| Value if every drive were {r['rate_type'] if r['rate_source'] != 'user' else 'business'} | ${r['value']:,.2f} ({r['rate_source']} rate"
         f"{'s' if len(r['rates']) > 1 else ''}: {', '.join(str(x) for x in r['rates'])} per {'mile' if u == 'mi' else 'km'}) |",
         ]
    if r["commute_rows"]:
        L.append(f"| Home-to-work commutes (marked in Notes) | {r['commute_rows']:,} |")
    if r["merged_stops"]:
        L.append(f"| Short stops joined into one drive | {r['merged_stops']:,} |")
    if r["skipped_short"]:
        L.append(f"| Drives under the minimum distance, left out | {r['skipped_short']:,} |")
    if r["skipped_weekend"]:
        L.append(f"| Weekend drives left out | {r['skipped_weekend']:,} |")
    L += ["", "| Month | Drives | Distance | Value if business |", "|---|---|---|---|"]
    for m in r["by_month"]:
        L.append(f"| {m['month']} | {m['drives']} | {m['distance']:,} {u} | ${m['value']:,.2f} |")
    if r["top_routes"]:
        L += ["", "Most frequent routes:"] + [f"- {x['from']} → {x['to']}: {plural(x['drives'], 'drive')}" for x in r["top_routes"]]
    L += ["", "Next: fill in Purpose and Business (Y/N) for each drive. Only business drives count; the value column is "
              "what each would be worth at that rate. Not tax advice."]
    if r["warnings"]:
        L += ["", "Warnings:"] + [f"- {w}" for w in r["warnings"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="Timeline.json, location-history.json, Semantic Location History "
                                              "files, a Takeout .zip, or a folder")
    ap.add_argument("--year", type=int, help="one calendar year, e.g. 2026")
    ap.add_argument("--from", dest="after", help="first date (YYYY-MM-DD)")
    ap.add_argument("--until", dest="before", help="last date (YYYY-MM-DD, inclusive)")
    ap.add_argument("-o", "--output", help="output .xlsx (default) or .csv")
    ap.add_argument("--unit", choices=["mi", "km"], default="mi", help="miles (default) or km")
    ap.add_argument("--mode", action="append", help="travel modes to log (default driving,motorcycling)")
    ap.add_argument("--min-miles", type=float, default=0.3, help="leave out drives shorter than this (default 0.3; "
                                                                 "in km with --unit km)")
    ap.add_argument("--weekdays", action="store_true", help="only Monday to Friday")
    ap.add_argument("--join-stops", type=int, default=0, metavar="MIN",
                    help="join drives split by a stop shorter than MIN minutes (e.g. 5 for gas stops)")
    ap.add_argument("--rate", type=float, help="your own rate per mile (or per km with --unit km)")
    ap.add_argument("--rate-type", choices=["business", "medical", "moving", "charity"], default="business",
                    help="which IRS standard rate to fill in (default business)")
    ap.add_argument("--names", help="CSV of your own place names (name + place_id, or name + lat + lon)")
    ap.add_argument("--tz", help="time zone for dates and times (default: the offset Google recorded)")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing output file")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    a = ap.parse_args(argv)
    if a.year and (a.after or a.before):
        ap.error("use --year or --from/--until, not both")
    try:
        r = build(a)
    except TimelineError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: can't read or write {e.filename or 'a file'} ({e.strerror or e}).", file=sys.stderr)
        return 1
    print(json.dumps(r, indent=2, default=str) if a.json else to_markdown(r))
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
