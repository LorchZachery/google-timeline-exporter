"""Read every Google Maps Timeline / Location History export format into one simple model.

Formats (detected from content, not the file name):
  android   Timeline.json exported on an Android phone (Settings > Location > Timeline > Export):
            {"semanticSegments": [...], "rawSignals": [...], "userLocationProfile": {...}}
  ios       location-history.json exported from Google Maps on iPhone: a list of
            {"startTime", "endTime", "visit" | "activity" | "timelinePath" | "timelineMemory"}
  semantic  old Google Takeout "Semantic Location History/2019/2019_MARCH.json": {"timelineObjects": [...]}
  records   old Google Takeout "Records.json" (raw points): {"locations": [...]}

Inputs can be .json files, a Takeout .zip, or a folder. Nothing is uploaded; nothing is changed.
"""
import datetime as dt
import io
import json
import math
import os
import re
import zipfile

__all__ = ["Visit", "Trip", "Point", "Timeline", "TimelineError", "load", "parse_day", "fmt_km", "MODE_LABELS",
           "DRIVING_MODES", "haversine_m", "place_label", "maps_link"]

# json.loads needs about 8x the file size in memory, so larger files get killed in sandboxes without a word
MAX_JSON_BYTES = 300_000_000
TOO_BIG = ("is {mb:,} MB; files over 300 MB need more memory than this tool can count on. For old Takeout, pass the "
           "Semantic Location History folder instead of Records.json (it has the visits and trips). For a phone "
           "export, export again for a shorter date range if your phone offers one.")


class TimelineError(Exception):
    """Bad input: the message says what to do."""


UTC = dt.timezone.utc

# Google activity type -> our mode
_MODE = {
    "in_passenger_vehicle": "driving", "in_vehicle": "driving", "in_road_vehicle": "driving", "driving": "driving",
    "in_car": "driving", "in_taxi": "driving", "taxi": "driving",
    "motorcycling": "motorcycling",
    "in_bus": "bus", "bus": "bus",
    "in_train": "train", "in_rail_vehicle": "train", "train": "train",
    "in_subway": "subway", "subway": "subway", "in_tram": "tram", "tram": "tram",
    "flying": "flying",
    "in_ferry": "boat", "boating": "boat", "sailing": "boat", "kayaking": "boat", "rowing": "boat",
    "walking": "walking", "on_foot": "walking", "hiking": "walking", "walking_nordic": "walking",
    "running": "running",
    "cycling": "cycling", "on_bicycle": "cycling",
    "skiing": "skiing", "downhill_skiing": "skiing", "cross_country_skiing": "skiing", "snowboarding": "skiing",
    "horseback_riding": "other", "skating": "other", "surfing": "other", "swimming": "other", "wheelchair": "other",
    "still": "still", "tilting": "unknown", "exiting_vehicle": "unknown",
    "unknown": "unknown", "unknown_activity_type": "unknown", "": "unknown",
    # words people type for --mode
    "car": "driving", "drive": "driving", "drives": "driving", "auto": "driving", "motorcycle": "motorcycling",
    "walk": "walking", "foot": "walking", "run": "running", "bike": "cycling", "bicycle": "cycling",
    "plane": "flying", "flight": "flying", "fly": "flying", "ferry": "boat", "metro": "subway", "ski": "skiing",
}
MODE_LABELS = {
    "driving": "Driving", "motorcycling": "Motorcycling", "bus": "Bus", "train": "Train", "subway": "Subway",
    "tram": "Tram", "flying": "Flying", "boat": "Boat", "walking": "Walking", "running": "Running",
    "cycling": "Cycling", "skiing": "Skiing", "other": "Other", "still": "Still", "unknown": "Unknown",
}
DRIVING_MODES = ("driving", "motorcycling")
HOME_TYPES = {"HOME": "Home", "INFERRED_HOME": "Home", "WORK": "Work", "INFERRED_WORK": "Work",
              "SEARCHED_ADDRESS": "Searched address", "ALIASED_LOCATION": "Saved place"}


def norm_mode(raw):
    key = re.sub(r"[\s-]+", "_", str(raw or "").strip().lower())
    return _MODE.get(key, "other" if key else "unknown")


def parse_modes(values):
    """--mode values (repeatable, comma lists) -> set of our modes. Unknown words are an error, not 'other'."""
    out = set()
    for part in values or []:
        for m in str(part).split(","):
            key = re.sub(r"[\s-]+", "_", m.strip().lower())
            if not key:
                continue
            if key in MODE_LABELS:
                out.add(key)
            elif key in _MODE:
                out.add(_MODE[key])
            else:
                raise TimelineError(f"Unknown travel mode {m.strip()!r}. Use one of: {', '.join(MODE_LABELS)}.")
    return out


def check_range(after, before):
    if after and before and after > before:
        raise TimelineError(f"--from {after} is after --until {before}; swap them.")


def plural(n, word, many=None):
    return f"{n:,} {word if n == 1 else (many or word + 's')}"


class Visit:
    __slots__ = ("start", "end", "lat", "lon", "place_id", "name", "address", "semantic", "prob", "level", "source")

    def __init__(self, start, end, lat, lon, place_id="", name="", address="", semantic="", prob=None, level=0,
                 source=""):
        self.start, self.end, self.lat, self.lon = start, end, lat, lon
        self.place_id, self.name, self.address, self.semantic = place_id or "", name or "", address or "", semantic or ""
        self.prob, self.level, self.source = prob, level, source

    @property
    def minutes(self):
        return max(0.0, (self.end - self.start).total_seconds() / 60) if self.start and self.end else 0.0


class Trip:
    __slots__ = ("start", "end", "slat", "slon", "elat", "elon", "distance_m", "distance_source", "mode", "raw_mode",
                 "prob", "path", "source")

    def __init__(self, start, end, slat, slon, elat, elon, distance_m=None, mode="unknown", raw_mode="", prob=None,
                 path=None, source=""):
        self.start, self.end = start, end
        self.slat, self.slon, self.elat, self.elon = slat, slon, elat, elon
        self.distance_m, self.distance_source = distance_m, "google" if distance_m else ""
        self.mode, self.raw_mode, self.prob = mode, raw_mode, prob
        self.path = path or []  # [(datetime|None, lat, lon)]
        self.source = source

    @property
    def minutes(self):
        return max(0.0, (self.end - self.start).total_seconds() / 60) if self.start and self.end else 0.0


class Point:
    __slots__ = ("time", "lat", "lon", "accuracy", "altitude", "source")

    def __init__(self, time, lat, lon, accuracy=None, altitude=None, source=""):
        self.time, self.lat, self.lon, self.accuracy, self.altitude, self.source = time, lat, lon, accuracy, altitude, source


class Timeline:
    def __init__(self):
        self.visits, self.trips, self.points, self.paths = [], [], [], []
        self.formats, self.files, self.warnings = [], [], []
        self.frequent_places = {}  # place_id -> "Home"/"Work"
        self.duplicates_removed = 0
        self.skipped = 0
        self.memories = []  # (start, end, km, n_destinations)

    # --------------------------------------------------------------- helpers
    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    def first_last(self):
        times = [v.start for v in self.visits] + [t.start for t in self.trips] + [p.time for p in self.points]
        ends = [v.end for v in self.visits] + [t.end for t in self.trips] + [p.time for p in self.points]
        times = [t for t in times if t]
        ends = [t for t in ends if t]
        if not times:
            return None, None
        return min(times, key=_utc), max(ends, key=_utc)

    def item_warnings(self):
        """Warnings about the items left after filtering (so a one-day export doesn't talk about the whole file)."""
        out = []
        nest = sum(1 for v in self.visits if v.level > 0)
        if nest:
            out.append(f"{plural(nest, 'visit')} {'is a place' if nest == 1 else 'are places'} inside another visit "
                       "(for example a shop inside a mall); kept but not double-counted in time totals.")
        est = sum(1 for t in self.trips if t.distance_source == "straight line")
        if est:
            out.append(f"{plural(est, 'trip')} had no distance from Google and no path, so the distance is a "
                       "straight line (shorter than the real route).")
        return out

    def filter(self, after=None, before=None, modes=None, tz=None):
        """after/before are dates (inclusive), compared with each item's local start date."""
        def ok(t, t_end=None):
            if t is None:
                return False
            d = local(t, tz).date()
            d_end = local(t_end, tz).date() if t_end else d
            # an item counts for a day if any part of it falls on that day (overnight stays)
            return (after is None or d_end >= after) and (before is None or d <= before)
        self.visits = [v for v in self.visits if ok(v.start, v.end)]
        self.trips = [t for t in self.trips if ok(t.start) and (not modes or t.mode in modes)]
        self.points = [p for p in self.points if ok(p.time)]
        return self


# ----------------------------------------------------------------- parsing helpers

_FLOAT = r"[-+]?\d+(?:\.\d+)?"
_LL_RE = re.compile(rf"({_FLOAT})\s*°?\s*,\s*({_FLOAT})")


def parse_latlng(v):
    """'37.42°, -122.08°' | 'geo:37.42,-122.08' | {'latLng': ...} | {'latitudeE7':..} -> (lat, lon) or None."""
    if v is None:
        return None
    if isinstance(v, dict):
        if "latLng" in v:
            return parse_latlng(v["latLng"])
        if "LatLng" in v:
            return parse_latlng(v["LatLng"])
        for la, lo in (("latitudeE7", "longitudeE7"), ("latE7", "lngE7"), ("centerLatE7", "centerLngE7")):
            if la in v and lo in v:
                return _e7(v[la], v[lo])
        if "lat" in v and ("lng" in v or "lon" in v):
            return _valid(_num(v["lat"]), _num(v.get("lng", v.get("lon"))))
        return None
    m = _LL_RE.search(str(v))
    if not m:
        return None
    return _valid(float(m.group(1)), float(m.group(2)))


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _valid(lat, lon):
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if lat == 0 and lon == 0:
        return None
    return lat, lon


def _e7(la, lo):
    la, lo = _num(la), _num(lo)
    if la is None or lo is None:
        return None
    # very old exports stored negative E7 values as unsigned 32-bit numbers
    if la > 900000000:
        la -= 4294967296
    if lo > 1800000000:
        lo -= 4294967296
    return _valid(la / 1e7, lo / 1e7)


_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?\s*(Z|[+-]\d{2}:?\d{2})?$")


def parse_time(v, offset_min=None):
    """ISO 8601 string or epoch milliseconds -> aware datetime (UTC if no offset given)."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        ms = float(v)
        if ms > 1e14:  # microseconds
            ms /= 1000
        elif ms < 1e11:  # seconds
            ms *= 1000
        try:
            t = dt.datetime.fromtimestamp(ms / 1000, UTC)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        m = _TS_RE.match(str(v).strip())
        if not m:
            return None
        y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
        s = int(m.group(6) or 0)
        frac = (m.group(7) or "0")[:6].ljust(6, "0")
        tz = m.group(8)
        if not tz or tz == "Z":
            tzinfo = UTC
        else:
            sign = -1 if tz[0] == "-" else 1
            digits = tz[1:].replace(":", "")
            tzinfo = dt.timezone(sign * dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4])))
        try:
            t = dt.datetime(y, mo, d, h, mi, s, int(frac), tzinfo)
        except ValueError:
            return None
    if offset_min is not None:
        try:
            t = t.astimezone(dt.timezone(dt.timedelta(minutes=int(offset_min))))
        except (TypeError, ValueError):
            pass
    return t


def _utc(t):
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


def local(t, tz=None):
    """The time shown to the user: in --tz if given, else in the offset Google recorded for it."""
    if t is None:
        return None
    if tz is not None:
        return t.astimezone(tz)
    return t


def parse_day(s):
    try:
        return dt.date.fromisoformat(str(s).strip())
    except ValueError:
        raise TimelineError(f"Not a date: {s!r}. Use YYYY-MM-DD, for example 2024-03-01.")


def haversine_m(a_lat, a_lon, b_lat, b_lon):
    r = 6371008.8
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def path_length_m(pts):
    return sum(haversine_m(a[1], a[2], b[1], b[2]) for a, b in zip(pts, pts[1:]))


def fmt_km(m, unit="km"):
    if m is None:
        return ""
    return f"{m / 1609.344:,.1f} mi" if unit == "mi" else f"{m / 1000:,.1f} km"


def maps_link(lat, lon, place_id=""):
    if place_id and place_id.startswith("ChIJ"):
        return f"https://www.google.com/maps/search/?api=1&query={lat:.6f}%2C{lon:.6f}&query_place_id={place_id}"
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f}%2C{lon:.6f}"


def place_label(v, names=None, frequent=None):
    """Best human label for a visit: user's own name > Google's name > Home/Work > coordinates."""
    if names:
        n = names.lookup(v.place_id, v.lat, v.lon)
        if n:
            return n
    if v.name:
        return v.name
    if v.semantic in HOME_TYPES:
        return HOME_TYPES[v.semantic]
    if frequent and v.place_id in frequent:
        return frequent[v.place_id]
    if v.address:
        return v.address.split("\n")[0]
    return f"{v.lat:.5f}, {v.lon:.5f}"


# ----------------------------------------------------------------- readers

def _prob(v):
    f = _num(v)
    return round(f, 3) if f is not None else None


def _pct(v):
    """Semantic files give confidence 0-100; the new formats give 0-1. Always return 0-1."""
    f = _num(v)
    if f is None:
        return None
    return round(f / 100 if f > 1 else f, 3)


def _read_android(data, tl, src):
    segs = data.get("semanticSegments") or []
    for s in segs:
        if not isinstance(s, dict):
            tl.skipped += 1
            continue
        so, eo = s.get("startTimeTimezoneUtcOffsetMinutes"), s.get("endTimeTimezoneUtcOffsetMinutes")
        start, end = parse_time(s.get("startTime"), so), parse_time(s.get("endTime"), eo)
        if "visit" in s:
            v = s["visit"] or {}
            tc = v.get("topCandidate") or {}
            ll = parse_latlng(tc.get("placeLocation"))
            if not ll or not start:
                tl.skipped += 1
                continue
            tl.visits.append(Visit(start, end or start, ll[0], ll[1], tc.get("placeId", ""), "", "",
                                   str(tc.get("semanticType", "")).upper(), _prob(tc.get("probability")),
                                   int(_num(v.get("hierarchyLevel")) or 0), src))
        elif "activity" in s:
            a = s["activity"] or {}
            st, en = parse_latlng(a.get("start")), parse_latlng(a.get("end"))
            if not st or not en or not start:
                tl.skipped += 1
                continue
            tc = a.get("topCandidate") or {}
            tl.trips.append(Trip(start, end or start, st[0], st[1], en[0], en[1], _num(a.get("distanceMeters")),
                                 norm_mode(tc.get("type")), str(tc.get("type", "")), _prob(tc.get("probability")),
                                 source=src))
        elif "timelinePath" in s:
            pts = []
            for p in s.get("timelinePath") or []:
                ll = parse_latlng((p or {}).get("point"))
                t = parse_time((p or {}).get("time"), so)
                if ll:
                    pts.append((t, ll[0], ll[1]))
            if pts:
                tl.paths.append(pts)
        elif "timelineMemory" in s:
            tm = (s.get("timelineMemory") or {}).get("trip") or {}
            tl.memories.append((start, end, _num(tm.get("distanceFromOriginKms")), len(tm.get("destinations") or [])))
        else:
            tl.skipped += 1
    for r in data.get("rawSignals") or []:
        pos = (r or {}).get("position")
        if not pos:
            continue
        ll = parse_latlng(pos.get("LatLng") or pos.get("latLng"))
        t = parse_time(pos.get("timestamp"))
        if ll and t:
            tl.points.append(Point(t, ll[0], ll[1], _num(pos.get("accuracyMeters")), _num(pos.get("altitudeMeters")),
                                   str(pos.get("source", ""))))
    prof = data.get("userLocationProfile") or {}
    for fp in prof.get("frequentPlaces") or []:
        if isinstance(fp, dict) and fp.get("placeId") and fp.get("label"):
            tl.frequent_places[fp["placeId"]] = HOME_TYPES.get(str(fp["label"]).upper(), str(fp["label"]).title())


def _read_ios(data, tl, src):
    for s in data:
        if not isinstance(s, dict):
            tl.skipped += 1
            continue
        start, end = parse_time(s.get("startTime")), parse_time(s.get("endTime"))
        if "visit" in s:
            v = s["visit"] or {}
            tc = v.get("topCandidate") or {}
            ll = parse_latlng(tc.get("placeLocation"))
            if not ll or not start:
                tl.skipped += 1
                continue
            sem = re.sub(r"\s+", "_", str(tc.get("semanticType", "")).strip()).upper()
            tl.visits.append(Visit(start, end or start, ll[0], ll[1], tc.get("placeID") or tc.get("placeId") or "",
                                   "", "", sem, _prob(tc.get("probability")), int(_num(v.get("hierarchyLevel")) or 0),
                                   src))
        elif "activity" in s:
            a = s["activity"] or {}
            st, en = parse_latlng(a.get("start")), parse_latlng(a.get("end"))
            if not st or not en or not start:
                tl.skipped += 1
                continue
            tc = a.get("topCandidate") or {}
            tl.trips.append(Trip(start, end or start, st[0], st[1], en[0], en[1], _num(a.get("distanceMeters")),
                                 norm_mode(tc.get("type")), str(tc.get("type", "")), _prob(tc.get("probability")),
                                 source=src))
        elif "timelinePath" in s:
            pts = []
            for p in s.get("timelinePath") or []:
                ll = parse_latlng((p or {}).get("point"))
                off = _num((p or {}).get("durationMinutesOffsetFromStartTime"))
                t = start + dt.timedelta(minutes=off) if (start and off is not None) else None
                if ll:
                    pts.append((t, ll[0], ll[1]))
            if pts:
                tl.paths.append(pts)
        elif "timelineMemory" in s:
            tm = s.get("timelineMemory") or {}
            tl.memories.append((start, end, _num(tm.get("distanceFromOriginKms")), len(tm.get("destinations") or [])))
        else:
            tl.skipped += 1


def _dur(d):
    d = d or {}
    return (parse_time(d.get("startTimestamp") or d.get("startTimestampMs")),
            parse_time(d.get("endTimestamp") or d.get("endTimestampMs")))


def _read_semantic(data, tl, src):
    for obj in data.get("timelineObjects") or []:
        if not isinstance(obj, dict):
            tl.skipped += 1
            continue
        if "placeVisit" in obj:
            pv = obj["placeVisit"] or {}
            loc = pv.get("location") or {}
            ll = parse_latlng(loc) or parse_latlng(pv)
            start, end = _dur(pv.get("duration"))
            if not ll or not start:
                tl.skipped += 1
                continue
            tl.visits.append(Visit(start, end or start, ll[0], ll[1], loc.get("placeId", ""), loc.get("name", ""),
                                   loc.get("address", ""), str(loc.get("semanticType", "")).replace("TYPE_", ""),
                                   _pct(pv.get("visitConfidence")), 0, src))
            for cv in pv.get("childVisits") or []:
                if not isinstance(cv, dict):
                    continue
                cl = cv.get("location") or {}
                cll = parse_latlng(cl) or parse_latlng(cv)
                cs, ce = _dur(cv.get("duration"))
                cs, ce = cs or start, ce or cs or end or start
                if cll:
                    tl.visits.append(Visit(cs, ce, cll[0], cll[1], cl.get("placeId", ""), cl.get("name", ""),
                                           cl.get("address", ""), str(cl.get("semanticType", "")).replace("TYPE_", ""),
                                           _pct(cv.get("visitConfidence")), 1, src))
        elif "activitySegment" in obj:
            a = obj["activitySegment"] or {}
            st, en = parse_latlng(a.get("startLocation")), parse_latlng(a.get("endLocation"))
            start, end = _dur(a.get("duration"))
            if not start:
                tl.skipped += 1
                continue
            path = []
            for p in ((a.get("simplifiedRawPath") or {}).get("points") or []):
                ll = parse_latlng(p)
                if ll:
                    path.append((parse_time(p.get("timestamp") or p.get("timestampMs")), ll[0], ll[1]))
            if not path:
                for p in ((a.get("waypointPath") or {}).get("waypoints") or []):
                    ll = parse_latlng(p)
                    if ll:
                        path.append((None, ll[0], ll[1]))
            # older files only have the start/end inside the path
            st = st or (path[0][1:] if path else None)
            en = en or (path[-1][1:] if path else None)
            if not st or not en:
                tl.skipped += 1
                continue
            dist = _num(a.get("distance")) or _num((a.get("waypointPath") or {}).get("distanceMeters"))
            raw = a.get("activityType") or ""
            if not raw:  # older files keep the mode only in the activities list
                acts = [x for x in (a.get("activities") or []) if isinstance(x, dict)]
                if acts:
                    raw = acts[0].get("activityType") or acts[0].get("type") or ""
            tl.trips.append(Trip(start, end or start, st[0], st[1], en[0], en[1], dist, norm_mode(raw), str(raw),
                                 None, path, src))
        else:
            tl.skipped += 1


def _read_records(data, tl, src):
    n = 0
    for loc in data.get("locations") or []:
        if not isinstance(loc, dict):
            continue
        ll = parse_latlng(loc)
        t = parse_time(loc.get("timestamp") or loc.get("timestampMs"))
        if ll and t:
            tl.points.append(Point(t, ll[0], ll[1], _num(loc.get("accuracy")), _num(loc.get("altitude")),
                                   str(loc.get("source", ""))))
            n += 1
        else:
            tl.skipped += 1
    return n


def detect(data):
    if isinstance(data, dict):
        if any(k in data for k in ("semanticSegments", "rawSignals", "userLocationProfile")):
            return "android"
        if "timelineObjects" in data:
            return "semantic"
        if "locations" in data:
            return "records"
    if isinstance(data, list) and data[:1] and isinstance(data[0], dict) and "startTime" in data[0] and any(
            k in data[0] for k in ("visit", "activity", "timelinePath", "timelineMemory")):
        return "ios"
    if isinstance(data, list) and not data:
        return "ios"
    return None


_READERS = {"android": _read_android, "ios": _read_ios, "semantic": _read_semantic, "records": _read_records}
FORMAT_NAMES = {
    "android": "Timeline.json from an Android phone (on-device Timeline)",
    "ios": "location-history.json from Google Maps on iPhone",
    "semantic": "Google Takeout Semantic Location History (before 2024)",
    "records": "Google Takeout Records.json raw points (before 2024)",
}


def _feed(raw, name, tl):
    try:
        data = json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except MemoryError:
        raise TimelineError(f"{os.path.basename(name)}: ran out of memory reading it. " +
                            TOO_BIG.format(mb=len(raw) // 1_000_000).split("; ", 1)[1])
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        if name.lower().endswith(".json"):
            tl.warn(f"{name}: not valid JSON ({str(e)[:80]}). If the file was cut off, export it again.")
        return False
    fmt = detect(data)
    if not fmt:
        return False
    _READERS[fmt](data, tl, os.path.basename(name))
    if fmt not in tl.formats:
        tl.formats.append(fmt)
    tl.files.append(name)
    return True


def _interesting(name):
    low = name.replace("\\", "/").lower()
    base = low.rsplit("/", 1)[-1]
    if not base.endswith(".json") or base.startswith("._"):
        return False
    if "/settings.json" in "/" + low or base in ("timeline edits.json", "tombstones.json", "encrypted backups.txt"):
        return False
    return True


def load(paths, tz=None):
    """Read every input path. Returns a Timeline with duplicates removed and trips linked to paths."""
    tl = Timeline()
    if isinstance(paths, str):
        paths = [paths]
    for p in paths:
        if not os.path.exists(p):
            raise TimelineError(f"File not found: {p}")
        if os.path.isdir(p):
            found = False
            for root, _dirs, files in os.walk(p):
                for f in sorted(files):
                    fp = os.path.join(root, f)
                    if _interesting(fp):
                        if os.path.getsize(fp) > MAX_JSON_BYTES:
                            tl.warn(f"{fp} " + TOO_BIG.format(mb=os.path.getsize(fp) // 1_000_000) + " Skipped.")
                            continue
                        with open(fp, "rb") as fh:
                            found = _feed(fh.read(), fp, tl) or found
                    elif f.lower().endswith(".zip"):
                        if not zipfile.is_zipfile(fp):
                            tl.warn(f"{fp}: not a complete zip (the download may not have finished); skipped.")
                            continue
                        found = _load_zip(fp, tl) or found
            if not found:
                tl.warn(f"{p}: no Timeline or Location History files found in this folder.")
        elif zipfile.is_zipfile(p):
            if not _load_zip(p, tl):
                tl.warn(f"{p}: this zip has no Timeline or Location History files. "
                        "Since 2024 Timeline is stored on the phone, so Google Takeout no longer has it: "
                        "export it from the phone (see references/getting-your-timeline.md).")
        else:
            if os.path.getsize(p) > MAX_JSON_BYTES:
                raise TimelineError(f"{os.path.basename(p)} " + TOO_BIG.format(mb=os.path.getsize(p) // 1_000_000))
            with open(p, "rb") as fh:
                raw = fh.read()
            if not _feed(raw, p, tl):
                raise TimelineError(
                    f"{os.path.basename(p)} is not a Google Timeline export this tool knows. Expected Timeline.json "
                    "(Android), location-history.json (iPhone), Records.json or a Semantic Location History month file.")
    if not tl.files:
        raise TimelineError("No Timeline data found in the inputs. See references/getting-your-timeline.md for how "
                            "to export it from your phone.")
    _finish(tl)
    if tz is None and any(f in tl.formats for f in ("semantic", "records")):
        tl.warn("Old Takeout files store times in UTC, so dates and times below are UTC. "
                "Pass --tz with your time zone (for example --tz America/Denver) to show local times.")
    return tl


def _load_zip(path, tl):
    found = False
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir() or not _interesting(info.filename):
                continue
            if info.file_size > MAX_JSON_BYTES:
                tl.warn(f"{info.filename} " + TOO_BIG.format(mb=info.file_size // 1_000_000) + " Skipped.")
                continue
            low = info.filename.lower()
            if not any(k in low for k in ("location", "timeline", "records", "semantic")):
                # Takeout zips hold many other products; only peek at small unknown JSON files
                if info.file_size > 50_000_000:
                    continue
            found = _feed(z.read(info), f"{os.path.basename(path)}:{info.filename}", tl) or found
    return found


def _finish(tl):
    # sort and drop exact duplicates (Android exports often repeat segments)
    def vkey(v):
        return (_utc(v.start), _utc(v.end), round(v.lat, 5), round(v.lon, 5))

    def tkey(t):
        return (_utc(t.start), _utc(t.end), round(t.slat, 4), round(t.slon, 4), round(t.elat, 4), round(t.elon, 4))

    before = len(tl.visits) + len(tl.trips) + len(tl.points)
    seen, vs = set(), []
    for v in sorted(tl.visits, key=lambda v: (_utc(v.start), v.level)):
        k = vkey(v)
        if k not in seen:
            seen.add(k)
            vs.append(v)
    seen, ts = set(), []
    for t in sorted(tl.trips, key=lambda t: _utc(t.start)):
        k = tkey(t)
        if k not in seen:
            seen.add(k)
            ts.append(t)
    seen, ps = set(), []
    for p in sorted(tl.points, key=lambda p: _utc(p.time)):
        k = (_utc(p.time), round(p.lat, 6), round(p.lon, 6))
        if k not in seen:
            seen.add(k)
            ps.append(p)
    tl.duplicates_removed = before - len(vs) - len(ts) - len(ps)
    tl.visits, tl.trips, tl.points = vs, ts, ps
    # attach timelinePath points to the trips they fall inside
    if tl.paths:
        flat = sorted((p for path in tl.paths for p in path if p[0] is not None), key=lambda p: _utc(p[0]))
        times = [_utc(p[0]) for p in flat]
        import bisect
        used = [False] * len(flat)
        for t in tl.trips:
            i = bisect.bisect_left(times, _utc(t.start))
            j = bisect.bisect_right(times, _utc(t.end))
            for k in range(i, j):
                used[k] = True
            if not t.path:
                t.path = flat[i:j]
        # path points outside every trip are kept as plain points, so nothing disappears
        known = {(_utc(p.time), round(p.lat, 6), round(p.lon, 6)) for p in tl.points}
        orphans = 0
        for k, p in enumerate(flat):
            if used[k]:
                continue
            key = (_utc(p[0]), round(p[1], 6), round(p[2], 6))
            if key not in known:
                known.add(key)
                tl.points.append(Point(p[0], p[1], p[2], source="timelinePath"))
                orphans += 1
        untimed = sum(1 for path in tl.paths for p in path if p[0] is None)
        if orphans:
            tl.points.sort(key=lambda p: _utc(p.time))
            tl.warn(f"{orphans} path points were not part of any trip; they are kept as points "
                    "(export them with --what points).")
        if untimed:
            tl.warn(f"{untimed} path points had no time and were left out.")
    # distance when Google didn't give one
    for t in tl.trips:
        if not t.distance_m:
            pts = [(None, t.slat, t.slon)] + list(t.path) + [(None, t.elat, t.elon)]
            t.distance_m = path_length_m(pts)
            t.distance_source = "path" if t.path else "straight line"
    if tl.skipped:
        tl.warn(f"{tl.skipped} entries could not be read (no time or no location) and were skipped.")


# ----------------------------------------------------------------- user place names

class Names:
    """Optional CSV of the user's own place names: columns name + place_id, or name + lat + lon (+ radius_m)."""

    def __init__(self, path=None):
        self.by_id, self.by_ll = {}, []
        if not path:
            return
        import csv
        if not os.path.isfile(path):
            raise TimelineError(f"Place names file not found: {path}")
        with open(path, "rb") as f:
            raw = f.read()
        text = None
        for enc in (("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ()) + ("utf-8-sig", "cp1252"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise TimelineError(f"{path}: can't read this file. Save it as CSV UTF-8 and try again.")
        try:
            rows = list(csv.DictReader(io.StringIO(text, newline="")))
        except csv.Error as e:
            raise TimelineError(f"{path}: not a valid CSV ({e}).")
        for n, r in enumerate(rows, start=2):
            if r.get(None):
                raise TimelineError(f"{path} line {n} has more columns than the header. Put names that contain "
                                    'a comma in double quotes, for example "Smith, Jones & Co".')
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            name = r.get("name") or r.get("label")
            if not name:
                continue
            if r.get("place_id"):
                self.by_id[r["place_id"]] = name
            lat, lon = _num(r.get("lat") or r.get("latitude")), _num(r.get("lon") or r.get("lng") or r.get("longitude"))
            if lat is not None and lon is not None:
                self.by_ll.append((lat, lon, _num(r.get("radius_m")) or 150, name))
        if not self.by_id and not self.by_ll:
            raise TimelineError(f"{path}: needs a name column and either place_id or lat and lon columns.")

    def __bool__(self):
        return bool(self.by_id or self.by_ll)

    def lookup(self, place_id, lat, lon):
        if place_id and place_id in self.by_id:
            return self.by_id[place_id]
        best = None
        for la, lo, r, name in self.by_ll:
            d = haversine_m(lat, lon, la, lo)
            if d <= r and (best is None or d < best[0]):
                best = (d, name)
        return best[1] if best else ""


def tz_from_name(name):
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo, available_timezones
    except ImportError:
        raise TimelineError("--tz needs Python 3.9 or newer.")
    try:
        return ZoneInfo(name)
    except Exception:
        if not available_timezones():  # Windows ships no time zone data; Python's tzdata package adds it
            raise TimelineError("This Python has no time zone data (common on Windows). Install the tzdata package from PyPI")
        raise TimelineError(f"Unknown time zone {name!r}. Use an IANA name like America/Chicago or Europe/Berlin.")
