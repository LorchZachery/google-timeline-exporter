#!/usr/bin/env python3
"""Export Google Maps Timeline data to GPX, KML, GeoJSON, CSV or Excel.

  python3 scripts/export.py Timeline.json --to kml                    # Google Earth / My Maps
  python3 scripts/export.py Timeline.json --to gpx --split day -o gpx/ # one GPX per day
  python3 scripts/export.py location-history.json --to xlsx --from 2025-01-01 --until 2025-12-31
  python3 scripts/export.py Records.json --to gpx --what points        # raw points, one track per day
  python3 scripts/export.py Timeline.json --to csv --what trips --mode driving

Visits become waypoints/placemarks, trips become tracks/lines (with the recorded path when there is one),
raw points become one track per day. Nothing is uploaded. The input is never changed.
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works with python3 -I too
from tablekit import write_csv, write_xlsx
from tlkit import (MODE_LABELS, Names, TimelineError, check_range, fmt_km, load, local, maps_link, parse_day,
                   parse_modes, place_label, plural, tz_from_name)

MODE_COLORS = {  # KML is aabbggrr
    "driving": "ff3c14dc", "motorcycling": "ff3c14dc", "bus": "ff00a5ff", "train": "ff8b008b", "subway": "ff8b008b",
    "tram": "ff8b008b", "flying": "ff7f7f7f", "boat": "ffd4a017", "walking": "ff32cd32", "running": "ff00d7ff",
    "cycling": "ffff901e", "skiing": "ffffbf00",
}
MYMAPS_LIMIT = 2000


def _iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else ""


def _num(x, p):
    return f"{x:.{p}f}"


def _bucket(t, split, tz):
    lt = local(t, tz)
    return {"day": lt.strftime("%Y-%m-%d"), "month": lt.strftime("%Y-%m"), "year": lt.strftime("%Y")}.get(split, "all")


class Ctx:
    def __init__(self, a, tl, names, tz):
        self.a, self.tl, self.names, self.tz = a, tl, names, tz
        self.p = a.precision
        self.unit = a.unit

    def vname(self, v):
        return place_label(v, self.names, self.tl.frequent_places)

    def trip_title(self, t):
        lt = local(t.start, self.tz)
        return f"{lt:%Y-%m-%d %H:%M} {MODE_LABELS.get(t.mode, t.mode)} {fmt_km(t.distance_m, self.unit)}"

    def trip_pts(self, t):
        pts = [(t.start, t.slat, t.slon)] + [p for p in t.path] + [(t.end, t.elat, t.elon)]
        out = []
        for p in pts:
            if not out or (round(out[-1][1], 6), round(out[-1][2], 6)) != (round(p[1], 6), round(p[2], 6)):
                out.append(p)
        return out


# ------------------------------------------------------------------ writers

def gpx(ctx, visits, trips, points):
    p = ctx.p
    L = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<gpx version="1.1" creator="google-timeline-exporter (Lorch Labs)" xmlns="http://www.topografix.com/GPX/1/1">']
    for v in visits:
        lt, le = local(v.start, ctx.tz), local(v.end, ctx.tz)
        leave = le.strftime("%H:%M" if le.date() == lt.date() else "%Y-%m-%d %H:%M")
        desc = f"{lt:%Y-%m-%d %H:%M} to {leave} ({v.minutes:.0f} min)"
        if v.address:
            desc += f" · {v.address}"
        L.append(f'<wpt lat="{_num(v.lat, p)}" lon="{_num(v.lon, p)}"><time>{_iso(v.start)}</time>'
                 f'<name>{escape(ctx.vname(v))}</name><desc>{escape(desc)}</desc><type>visit</type></wpt>')
    for t in trips:
        L.append(f"<trk><name>{escape(ctx.trip_title(t))}</name><type>{escape(MODE_LABELS.get(t.mode, t.mode))}</type><trkseg>")
        for (tm, la, lo) in ctx.trip_pts(t):
            L.append(f'<trkpt lat="{_num(la, p)}" lon="{_num(lo, p)}">' + (f"<time>{_iso(tm)}</time>" if tm else "") + "</trkpt>")
        L.append("</trkseg></trk>")
    for day, pts in _points_by_day(ctx, points):
        L.append(f"<trk><name>{day} raw points</name><type>points</type><trkseg>")
        for pt in pts:
            ele = f"<ele>{pt.altitude:.1f}</ele>" if pt.altitude is not None else ""
            L.append(f'<trkpt lat="{_num(pt.lat, p)}" lon="{_num(pt.lon, p)}">{ele}<time>{_iso(pt.time)}</time></trkpt>')
        L.append("</trkseg></trk>")
    L.append("</gpx>")
    return "\n".join(L)


def _points_by_day(ctx, points):
    groups = collections.OrderedDict()
    for pt in points:
        groups.setdefault(local(pt.time, ctx.tz).strftime("%Y-%m-%d"), []).append(pt)
    return groups.items()


def kml(ctx, visits, trips, points, title):
    p = ctx.p
    L = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
         f"<name>{escape(title)}</name>"]
    for m, c in MODE_COLORS.items():
        L.append(f'<Style id="{m}"><LineStyle><color>{c}</color><width>4</width></LineStyle></Style>')
    L.append('<Style id="other"><LineStyle><color>ff999999</color><width>3</width></LineStyle></Style>')
    if visits:
        L.append("<Folder><name>Visits</name>")
        for v in visits:
            lt = local(v.start, ctx.tz)
            desc = f"{lt:%Y-%m-%d %H:%M} to {local(v.end, ctx.tz):%Y-%m-%d %H:%M} ({v.minutes:.0f} min)"
            if v.address:
                desc += f"\n{v.address}"
            L.append(f"<Placemark><name>{escape(ctx.vname(v))}</name><description>{escape(desc)}</description>"
                     f"<TimeSpan><begin>{_iso(v.start)}</begin><end>{_iso(v.end)}</end></TimeSpan>"
                     f"<Point><coordinates>{_num(v.lon, p)},{_num(v.lat, p)}</coordinates></Point></Placemark>")
        L.append("</Folder>")
    if trips:
        L.append("<Folder><name>Trips</name>")
        for t in trips:
            coords = " ".join(f"{_num(lo, p)},{_num(la, p)}" for (_, la, lo) in ctx.trip_pts(t))
            style = t.mode if t.mode in MODE_COLORS else "other"
            desc = (f"{local(t.start, ctx.tz):%Y-%m-%d %H:%M} to {local(t.end, ctx.tz):%H:%M}, "
                    f"{fmt_km(t.distance_m, ctx.unit)} ({t.distance_source})")
            L.append(f"<Placemark><name>{escape(ctx.trip_title(t))}</name><description>{escape(desc)}</description>"
                     f"<TimeSpan><begin>{_iso(t.start)}</begin><end>{_iso(t.end)}</end></TimeSpan>"
                     f"<styleUrl>#{style}</styleUrl><LineString><tessellate>1</tessellate>"
                     f"<coordinates>{coords}</coordinates></LineString></Placemark>")
        L.append("</Folder>")
    if points:
        L.append("<Folder><name>Raw points</name>")
        for day, pts in _points_by_day(ctx, points):
            coords = " ".join(f"{_num(x.lon, p)},{_num(x.lat, p)}" for x in pts)
            L.append(f"<Placemark><name>{day}</name><styleUrl>#other</styleUrl><LineString><tessellate>1</tessellate>"
                     f"<coordinates>{coords}</coordinates></LineString></Placemark>")
        L.append("</Folder>")
    L.append("</Document></kml>")
    return "\n".join(L)


def geojson(ctx, visits, trips, points):
    p = ctx.p
    feats = []
    for v in visits:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(v.lon, p), round(v.lat, p)]},
                      "properties": {"kind": "visit", "name": ctx.vname(v), "start": local(v.start, ctx.tz).isoformat(),
                                     "end": local(v.end, ctx.tz).isoformat(), "minutes": round(v.minutes),
                                     "place_id": v.place_id, "address": v.address}})
    for t in trips:
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [
            [round(lo, p), round(la, p)] for (_, la, lo) in ctx.trip_pts(t)]},
            "properties": {"kind": "trip", "mode": MODE_LABELS.get(t.mode, t.mode),
                           "start": local(t.start, ctx.tz).isoformat(), "end": local(t.end, ctx.tz).isoformat(),
                           "distance_km": round((t.distance_m or 0) / 1000, 3), "distance_source": t.distance_source}})
    for day, pts in _points_by_day(ctx, points):
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [
            [round(x.lon, p), round(x.lat, p)] for x in pts]}, "properties": {"kind": "points", "date": day}})
    return json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False)


def table_rows(ctx, visits, trips, points):
    tz = ctx.tz
    vh = ["Date", "Arrive", "Leave date", "Leave", "Minutes", "Place", "Type", "Address", "Latitude", "Longitude", "Place ID",
          "Confidence", "Google Maps"]
    vr = []
    for v in visits:
        s, e = local(v.start, tz), local(v.end, tz)
        vr.append([s.date(), s.replace(tzinfo=None).time(), e.date(), e.replace(tzinfo=None).time(), round(v.minutes),
                   ctx.vname(v), v.semantic.replace("_", " ").title() if v.semantic else "", v.address,
                   round(v.lat, 6), round(v.lon, 6), v.place_id, v.prob, maps_link(v.lat, v.lon, v.place_id)])
    dist_h = "Miles" if ctx.unit == "mi" else "Km"
    th = ["Date", "Start", "End", "Minutes", "Mode", dist_h, "Distance from", "From lat", "From lon", "To lat",
          "To lon", "Path points", "Google activity", "Confidence"]
    tr = []
    for t in trips:
        s, e = local(t.start, tz), local(t.end, tz)
        d = (t.distance_m or 0) / (1609.344 if ctx.unit == "mi" else 1000)
        tr.append([s.date(), s.replace(tzinfo=None).time(), e.replace(tzinfo=None).time(), round(t.minutes),
                   MODE_LABELS.get(t.mode, t.mode), round(d, 2), t.distance_source, round(t.slat, 6), round(t.slon, 6),
                   round(t.elat, 6), round(t.elon, 6), len(t.path), t.raw_mode, t.prob])
    ph = ["Time", "Latitude", "Longitude", "Accuracy (m)", "Altitude (m)", "Source"]
    pr = [[local(x.time, tz).replace(tzinfo=None, microsecond=0), round(x.lat, 7), round(x.lon, 7), x.accuracy,
           x.altitude, x.source] for x in points]
    return (vh, vr), (th, tr), (ph, pr)


# ------------------------------------------------------------------ main

def build(a):
    tz = tz_from_name(a.tz)
    tl = load(a.inputs, tz)
    names = Names(a.names)
    modes = parse_modes(a.mode) or None
    after, before = (parse_day(a.after) if a.after else None), (parse_day(a.before) if a.before else None)
    if a.day:
        if a.after or a.before:
            raise TimelineError("--day picks one day; leave out --from/--until, or drop --day.")
        after = before = parse_day(a.day)
    check_range(after, before)
    asked = {w.strip().lower() for w in a.what.split(",") if w.strip()} or {"all"}
    bad = asked - {"all", "visits", "trips", "points"}
    if bad:
        raise TimelineError(f"Unknown --what {', '.join(sorted(bad))}. Use visits, trips, points or a comma list.")
    only_all = asked == {"all"}
    first, last = tl.first_last()
    tl.filter(after, before, modes, tz)
    what = (asked - {"all"}) | ({"visits", "trips"} if "all" in asked else set())
    if only_all and not tl.visits and not tl.trips:
        what = {"points"}
    visits = tl.visits if "visits" in what else []
    trips = tl.trips if "trips" in what else []
    points = tl.points if "points" in what else []
    if modes and only_all:
        visits = []  # --mode asks for trips; add --what visits,trips to keep visits too
    if not (visits or trips or points):
        span = f" The file covers {first:%Y-%m-%d} to {last:%Y-%m-%d}." if first else " The file has no visits, trips or points."
        raise TimelineError("Nothing to export after the filters (dates, --mode, --what)." + span +
                            " Run info.py to see what the file holds.")
    ctx = Ctx(a, tl, names, tz)
    base = a.name or _base_name(a.inputs, after, before)
    ext = {"gpx": ".gpx", "kml": ".kml", "geojson": ".geojson", "csv": ".csv", "xlsx": ".xlsx"}[a.to]
    split = a.split
    if a.output and split == "none":
        oext = os.path.splitext(a.output)[1].lower()
        if oext and oext != ext and not (a.to == "geojson" and oext == ".json"):
            raise TimelineError(f"-o {a.output} ends in {oext} but --to is {a.to}; use a {ext} name or change --to.")
    if a.to in ("csv", "xlsx") and split != "none":
        raise TimelineError("--split works with gpx, kml and geojson; spreadsheets hold every row in one file.")
    # output location
    if split != "none":
        outdir = a.output or base + "-" + a.to
        if os.path.exists(outdir) and not os.path.isdir(outdir):
            raise TimelineError(f"With --split, -o is a folder, but {outdir} is a file. Give a folder name.")
        os.makedirs(outdir, exist_ok=True)
    else:
        outdir = os.path.dirname(a.output) if a.output else ""
        if outdir:
            os.makedirs(outdir, exist_ok=True)
    written = []

    def target(name):
        path = os.path.join(outdir, name)
        if os.path.exists(path) and not a.overwrite:
            raise TimelineError(f"{path} already exists; pass --overwrite or choose another -o.")
        return path

    if a.to in ("gpx", "kml", "geojson"):
        groups = collections.OrderedDict()
        for kind, items, tkey in (("v", visits, lambda x: x.start), ("t", trips, lambda x: x.start),
                                  ("p", points, lambda x: x.time)):
            for it in items:
                g = groups.setdefault(_bucket(tkey(it), split, tz), {"v": [], "t": [], "p": []})
                g[kind].append(it)
        for key, g in groups.items():
            if split == "none":
                fname = os.path.basename(a.output) if a.output else base + ext
            else:
                fname = f"{base}-{key}{ext}"
            path = target(fname)
            if a.to == "gpx":
                text = gpx(ctx, g["v"], g["t"], g["p"])
            elif a.to == "kml":
                text = kml(ctx, g["v"], g["t"], g["p"], f"Google Timeline {key if split != 'none' else base}")
            else:
                text = geojson(ctx, g["v"], g["t"], g["p"])
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            written.append({"path": path, "visits": len(g["v"]), "trips": len(g["t"]), "points": len(g["p"]),
                            "bytes": os.path.getsize(path)})
    else:
        (vh, vr), (th, tr), (ph, pr) = table_rows(ctx, visits, trips, points)
        if a.to == "xlsx":
            path = target(os.path.basename(a.output) if a.output else base + ".xlsx")
            sheets = []
            if visits:
                sheets.append(("Visits", vh, vr, [11, 9, 11, 9, 8, 30, 14, 34, 11, 12, 30, 10, 40]))
            if trips:
                sheets.append(("Trips", th, tr, [11, 9, 9, 8, 12, 9, 14, 11, 12, 11, 12, 10, 22, 10]))
            if points:
                if len(pr) > 1_000_000:
                    raise TimelineError(f"{len(pr):,} raw points is more than Excel's 1,048,576 rows. Use --to csv "
                                        "or a date range.")
                sheets.append(("Points", ph, pr, [20, 12, 12, 12, 12, 10]))
            write_xlsx(path, sheets)
            written.append({"path": path, "visits": len(visits), "trips": len(trips), "points": len(points),
                            "bytes": os.path.getsize(path)})
        else:
            if a.output and len([x for x in (visits, trips, points) if x]) == 1:
                stem = os.path.splitext(os.path.basename(a.output))[0]
                single = True
            else:
                stem = os.path.splitext(os.path.basename(a.output))[0] if a.output else base
                single = False
            for kind, (h, rows), items in (("visits", (vh, vr), visits), ("trips", (th, tr), trips),
                                           ("points", (ph, pr), points)):
                if not items:
                    continue
                path = target(stem + ".csv" if single else f"{stem}-{kind}.csv")
                write_csv(path, h, rows)
                written.append({"path": path, kind: len(items), "bytes": os.path.getsize(path)})
    warnings = list(tl.warnings) + tl.item_warnings()
    placemarks = len(visits) + len(trips) + len({local(p.time, tz).date() for p in points})
    if a.to == "kml" and split == "none" and placemarks > MYMAPS_LIMIT:
        warnings.append(f"{placemarks:,} placemarks: Google My Maps imports at most {MYMAPS_LIMIT:,} "
                        "per layer and 5 MB per file. Google Earth opens it fine; for My Maps use --split month.")
    if a.to == "gpx" and any(w["bytes"] > 25_000_000 for w in written):
        warnings.append("A GPX file is over 25 MB; many apps reject that. Use --split month or --split day.")
    return {"to": a.to, "files": written, "visits": len(visits), "trips": len(trips), "points": len(points),
            "first": min((local(x.start, tz) for x in visits + trips), default=None),
            "last": max((local(x.end, tz) for x in visits + trips), default=None),
            "km": round(sum(t.distance_m or 0 for t in trips) / 1000, 1),
            "miles": round(sum(t.distance_m or 0 for t in trips) / 1609.344, 1),
            "warnings": warnings}


def _base_name(inputs, after, before):
    stem = os.path.splitext(os.path.basename(os.path.normpath(inputs[0])))[0] or "timeline"
    stem = re.sub(r"[^\w.-]+", "-", stem).strip("-") or "timeline"
    if after and before and after == before:
        return f"{stem}-{after}"
    if after or before:
        return f"{stem}-{after or 'start'}-to-{before or 'end'}"
    return stem


def to_markdown(r, unit):
    n = len(r["files"])
    L = [f"**Done:** {plural(n, r['to'].upper() + ' file')} written", "",
         "| | Count |", "|---|---|",
         f"| Visits | {r['visits']:,} |", f"| Trips | {r['trips']:,} |"]
    if r["points"]:
        L.append(f"| Raw points | {r['points']:,} |")
    if r["trips"]:
        L.append(f"| Trip distance | {r['km'] if unit == 'km' else r['miles']:,} {unit} |")
    if r["first"]:
        L += ["", f"Dates: {r['first']:%Y-%m-%d} to {r['last']:%Y-%m-%d}"]
    L.append("")
    for f in r["files"][:30]:
        L.append(f"- `{f['path']}` ({f['bytes'] / 1024:,.0f} KB)")
    if n > 30:
        L.append(f"- ... and {n - 30} more")
    if r["warnings"]:
        L += ["", "Warnings:"] + [f"- {w}" for w in r["warnings"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="Timeline.json, location-history.json, Records.json, Semantic "
                                              "Location History files, a Takeout .zip, or a folder")
    ap.add_argument("--to", choices=["gpx", "kml", "geojson", "csv", "xlsx"], default="gpx", help="output format (default gpx)")
    ap.add_argument("--what", default="all",
                    help="visits, trips, points or a comma list (default: visits and trips; raw points only when "
                         "the file has nothing else)")
    ap.add_argument("--from", dest="after", help="only from this date (YYYY-MM-DD)")
    ap.add_argument("--until", dest="before", help="only up to this date (YYYY-MM-DD, inclusive)")
    ap.add_argument("--day", help="only this one day (YYYY-MM-DD)")
    ap.add_argument("--mode", action="append", help="only trips of these modes, e.g. driving or walking,cycling")
    ap.add_argument("--split", choices=["none", "day", "month", "year"], default="none",
                    help="one file per day, month or year (gpx/kml/geojson)")
    ap.add_argument("-o", "--output", help="output file (or folder with --split)")
    ap.add_argument("--name", help="base name for output files")
    ap.add_argument("--names", help="CSV of your own place names (name + place_id, or name + lat + lon)")
    ap.add_argument("--unit", choices=["km", "mi"], default="km", help="distance unit in reports and tables")
    ap.add_argument("--tz", help="write times in this time zone (default: the offset Google recorded)")
    ap.add_argument("--precision", type=int, default=6, choices=range(3, 10), metavar="3-9",
                    help="decimal places for coordinates (default 6, about 10 cm)")
    ap.add_argument("--overwrite", action="store_true", help="replace existing output files")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    a = ap.parse_args(argv)
    try:
        r = build(a)
    except TimelineError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: can't read or write {e.filename or 'a file'} ({e.strerror or e}).", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(r, indent=2, default=str, ensure_ascii=False))
    else:
        print(to_markdown(r, a.unit))
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
