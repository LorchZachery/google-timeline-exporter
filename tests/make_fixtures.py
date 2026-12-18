#!/usr/bin/env python3
"""Write synthetic Google Timeline exports in all four formats to tests/fixtures/ (deterministic).

Places are public landmarks in Denver, CO (no real person's data)."""
import datetime as dt
import io
import json
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FX = os.path.join(HERE, "fixtures")

HOME = ("ChIJhome0000000000000000001", 39.7392, -104.9903)     # Colorado State Capitol
WORK = ("ChIJwork0000000000000000002", 39.7559, -104.9942)     # Union Station
CLIENT = ("ChIJclnt0000000000000000003", 39.6780, -104.9619)   # University of Denver
GAS = ("ChIJgas00000000000000000004", 39.7100, -104.9800)
PARK = ("ChIJpark0000000000000000005", 39.7487, -104.9502)     # City Park


def ll_android(lat, lon):
    return f"{lat:.7f}°, {lon:.7f}°"


def ll_ios(lat, lon):
    return f"geo:{lat:.6f},{lon:.6f}"


def ts(d, off_h):
    tz = dt.timezone(dt.timedelta(hours=off_h))
    return d.replace(tzinfo=tz).isoformat(timespec="milliseconds")


def days():
    """(day, offset hours, plan). Plan items: ('visit', place, start_h, end_h) / ('drive', a, b, start_h, end_h, meters)."""
    out = []
    # Fri 2026-03-06 (MST -7): home -> work -> client -> work -> home
    out.append((dt.datetime(2026, 3, 6), -7, [
        ("visit", HOME, 0, 8.0), ("drive", HOME, WORK, 8.0, 8.33, 2400),
        ("visit", WORK, 8.33, 10.0), ("drive", WORK, CLIENT, 10.0, 10.4, 11800),
        ("visit", CLIENT, 10.4, 12.0), ("drive", CLIENT, WORK, 12.0, 12.45, 12100),
        ("visit", WORK, 12.45, 17.0), ("drive", WORK, HOME, 17.0, 17.3, 2500), ("visit", HOME, 17.3, 23.99)]))
    # Sat 2026-03-07: walk to the park, drive with a gas stop
    out.append((dt.datetime(2026, 3, 7), -7, [
        ("visit", HOME, 0, 9.0), ("walk", HOME, PARK, 9.0, 9.6, 3900), ("visit", PARK, 9.6, 11.0),
        ("walk", PARK, HOME, 11.0, 11.6, 3950), ("visit", HOME, 11.6, 14.0),
        ("drive", HOME, GAS, 14.0, 14.2, 3600), ("visit", GAS, 14.2, 14.27), ("drive", GAS, CLIENT, 14.27, 14.5, 4100),
        ("visit", CLIENT, 14.5, 16.0), ("drive_nodist", CLIENT, HOME, 16.0, 16.4, None), ("visit", HOME, 16.4, 23.99)]))
    # Mon 2026-03-09 (MDT -6 after DST): client visit
    out.append((dt.datetime(2026, 3, 9), -6, [
        ("visit", HOME, 0, 8.5), ("drive", HOME, CLIENT, 8.5, 8.9, 9800), ("visit", CLIENT, 8.9, 11.0),
        ("drive", CLIENT, HOME, 11.0, 11.4, 9900), ("visit", HOME, 11.4, 23.99)]))
    # Wed 2026-07-15 (MDT): after the July 1 IRS rate change
    out.append((dt.datetime(2026, 7, 15), -6, [
        ("visit", HOME, 0, 9.0), ("drive", HOME, CLIENT, 9.0, 9.4, 9800), ("visit", CLIENT, 9.4, 12.0),
        ("drive", CLIENT, HOME, 12.0, 12.4, 9900), ("visit", HOME, 12.4, 23.99)]))
    return out


def _at(day, off, h):
    return day + dt.timedelta(hours=h), off


def interp(a, b, n=4):
    return [(a[1] + (b[1] - a[1]) * i / (n + 1) + 0.002 * (i % 2), a[2] + (b[2] - a[2]) * i / (n + 1)) for i in range(1, n + 1)]


def android():
    segs, raw = [], []
    for day, off, plan in days():
        for item in plan:
            kind = item[0]
            if kind == "visit":
                _, pl, sh, eh = item
                sem = "INFERRED_HOME" if pl is HOME else "INFERRED_WORK" if pl is WORK else "UNKNOWN"
                segs.append({"startTime": ts(day + dt.timedelta(hours=sh), off),
                             "endTime": ts(day + dt.timedelta(hours=eh), off),
                             "startTimeTimezoneUtcOffsetMinutes": off * 60, "endTimeTimezoneUtcOffsetMinutes": off * 60,
                             "visit": {"hierarchyLevel": 0, "probability": 0.91,
                                       "topCandidate": {"placeId": pl[0], "semanticType": sem, "probability": 0.8,
                                                        "placeLocation": {"latLng": ll_android(pl[1], pl[2])}}}})
            else:
                _, a, b, sh, eh, meters = item
                typ = "WALKING" if kind == "walk" else "IN_PASSENGER_VEHICLE"
                act = {"start": {"latLng": ll_android(a[1], a[2])}, "end": {"latLng": ll_android(b[1], b[2])},
                       "topCandidate": {"type": typ, "probability": 0.87}, "probability": 0.95}
                if meters:
                    act["distanceMeters"] = float(meters)
                st, en = day + dt.timedelta(hours=sh), day + dt.timedelta(hours=eh)
                segs.append({"startTime": ts(st, off), "endTime": ts(en, off),
                             "startTimeTimezoneUtcOffsetMinutes": off * 60, "endTimeTimezoneUtcOffsetMinutes": off * 60,
                             "activity": act})
                pts = interp(a, b)
                step = (en - st) / (len(pts) + 1)
                segs.append({"startTime": ts(st, off), "endTime": ts(en, off),
                             "timelinePath": [{"point": ll_android(la, lo), "time": ts(st + step * (i + 1), off)}
                                              for i, (la, lo) in enumerate(pts)]})
                raw.append({"position": {"LatLng": ll_android(pts[0][0], pts[0][1]), "accuracyMeters": 12,
                                         "altitudeMeters": 1609.0, "source": "GPS", "timestamp": ts(st + step, off)}})
    segs.append(dict(segs[1]))  # duplicate drive, as real exports have
    segs.append(dict(segs[0]))  # duplicate visit
    raw.append({"wifiScan": {"deliveryTime": "2026-03-06T08:00:00.000-07:00", "devicesRecords": []}})
    return {"semanticSegments": segs, "rawSignals": raw,
            "userLocationProfile": {"frequentPlaces": [{"placeId": HOME[0], "placeLocation": ll_android(HOME[1], HOME[2]), "label": "HOME"},
                                                       {"placeId": WORK[0], "placeLocation": ll_android(WORK[1], WORK[2]), "label": "WORK"}]}}


def ios():
    out = []
    for day, off, plan in days():
        for item in plan:
            kind = item[0]
            if kind == "visit":
                _, pl, sh, eh = item
                sem = "Home" if pl is HOME else "Work" if pl is WORK else "Unknown"
                out.append({"startTime": ts(day + dt.timedelta(hours=sh), off), "endTime": ts(day + dt.timedelta(hours=eh), off),
                            "visit": {"hierarchyLevel": "0", "probability": "0.910000",
                                      "topCandidate": {"probability": "0.800000", "semanticType": sem,
                                                       "placeID": pl[0], "placeLocation": ll_ios(pl[1], pl[2])}}})
            else:
                _, a, b, sh, eh, meters = item
                typ = "walking" if kind == "walk" else "in passenger vehicle"
                act = {"probability": "0.950000", "start": ll_ios(a[1], a[2]), "end": ll_ios(b[1], b[2]),
                       "topCandidate": {"type": typ, "probability": "0.870000"}}
                if meters:
                    act["distanceMeters"] = f"{meters:.1f}"
                st, en = day + dt.timedelta(hours=sh), day + dt.timedelta(hours=eh)
                out.append({"startTime": ts(st, off), "endTime": ts(en, off), "activity": act})
                pts = interp(a, b)
                mins = (en - st).total_seconds() / 60
                out.append({"startTime": ts(st, off), "endTime": ts(en, off),
                            "timelinePath": [{"point": ll_ios(la, lo), "durationMinutesOffsetFromStartTime": str(int(mins * (i + 1) / (len(pts) + 1)))}
                                             for i, (la, lo) in enumerate(pts)]})
    out.append({"startTime": "2026-03-06T00:00:00.000-07:00", "endTime": "2026-03-09T23:00:00.000-06:00",
                "timelineMemory": {"destinations": [{"identifier": CLIENT[0]}], "distanceFromOriginKms": "12"}})
    return out


def e7(x):
    return int(round(x * 1e7))


def semantic():
    objs = []
    names = {HOME[0]: ("Colorado State Capitol", "200 E Colfax Ave, Denver, CO 80203, USA"),
             WORK[0]: ("Union Station", "1701 Wynkoop St, Denver, CO 80202, USA"),
             CLIENT[0]: ("University of Denver", "2199 S University Blvd, Denver, CO 80208, USA"),
             GAS[0]: ("Gas station", ""), PARK[0]: ("City Park", "Denver, CO, USA")}
    for day, off, plan in days()[:3]:
        for item in plan:
            st = lambda h: (day + dt.timedelta(hours=h) - dt.timedelta(hours=off)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            if item[0] == "visit":
                _, pl, sh, eh = item
                nm, addr = names[pl[0]]
                objs.append({"placeVisit": {"location": {"latitudeE7": e7(pl[1]), "longitudeE7": e7(pl[2]), "placeId": pl[0],
                                                         "address": addr, "name": nm, "semanticType": "TYPE_HOME" if pl is HOME else "TYPE_UNKNOWN",
                                                         "locationConfidence": 90.1},
                                            "duration": {"startTimestamp": st(sh), "endTimestamp": st(eh)},
                                            "placeConfidence": "HIGH_CONFIDENCE", "visitConfidence": 95}})
            else:
                _, a, b, sh, eh, meters = item
                seg = {"startLocation": {"latitudeE7": e7(a[1]), "longitudeE7": e7(a[2])},
                       "endLocation": {"latitudeE7": e7(b[1]), "longitudeE7": e7(b[2])},
                       "duration": {"startTimestamp": st(sh), "endTimestamp": st(eh)},
                       "activityType": "WALKING" if item[0] == "walk" else "IN_PASSENGER_VEHICLE", "confidence": "HIGH",
                       "simplifiedRawPath": {"points": [{"latE7": e7(la), "lngE7": e7(lo), "timestamp": st(sh + 0.05 * (i + 1))}
                                                        for i, (la, lo) in enumerate(interp(a, b, 2))]}}
                if meters:
                    seg["distance"] = meters
                objs.append({"activitySegment": seg})
    return {"timelineObjects": objs}


def records():
    locs = []
    base = dt.datetime(2014, 6, 1, 15, 0, tzinfo=dt.timezone.utc)
    for i in range(30):
        t = base + dt.timedelta(minutes=2 * i)
        la, lo = 39.74 + i * 0.001, -104.99 + i * 0.0005
        loc = {"latitudeE7": e7(la), "longitudeE7": e7(lo), "accuracy": 10, "source": "GPS"}
        if i % 2:
            loc["timestamp"] = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        else:
            loc["timestampMs"] = str(int(t.timestamp() * 1000))
        if i == 5:  # very old exports wrote negative E7 as unsigned 32-bit
            loc["longitudeE7"] = e7(lo) + 4294967296
        locs.append(loc)
    locs.append({"latitudeE7": 0, "longitudeE7": 0, "timestamp": "2014-06-01T16:30:00Z"})  # junk point
    return {"locations": locs}


def main():
    os.makedirs(FX, exist_ok=True)

    def dump(name, obj, indent=2):
        with open(os.path.join(FX, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=indent, ensure_ascii=False)

    dump("Timeline.json", android())
    dump("location-history.json", ios())
    dump("2026_MARCH.json", semantic())
    dump("Records.json", records())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Takeout/Location History (Timeline)/Records.json", json.dumps(records()))
        z.writestr("Takeout/Location History (Timeline)/Semantic Location History/2026/2026_MARCH.json", json.dumps(semantic()))
        z.writestr("Takeout/Location History (Timeline)/Settings.json", json.dumps({"createdTime": "2014-01-01"}))
        z.writestr("Takeout/archive_browser.html", "<html></html>")
    with open(os.path.join(FX, "takeout-location-history.zip"), "wb") as f:
        f.write(buf.getvalue())
    with open(os.path.join(FX, "places.csv"), "w", encoding="utf-8") as f:
        f.write("name,place_id,lat,lon\nAcme client office,ChIJclnt0000000000000000003,,\nCorner gas,,39.7100,-104.9800\n")
    with open(os.path.join(FX, "not-timeline.json"), "w") as f:
        json.dump({"hello": "world"}, f)
    with open(os.path.join(FX, "cut-off.json"), "w") as f:
        f.write('{"semanticSegments": [{"startTime": "2026-')


if __name__ == "__main__":
    main()
