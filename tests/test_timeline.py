import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
FX = os.path.join(HERE, "fixtures")
SCRIPTS = os.path.join(os.path.dirname(HERE), "skills", "google-timeline-exporter", "scripts")
sys.path.insert(0, SCRIPTS)

import tlkit  # noqa: E402
import mileage  # noqa: E402

if not os.path.exists(os.path.join(FX, "Timeline.json")):
    subprocess.run([sys.executable, os.path.join(HERE, "make_fixtures.py")], check=True)


def run(script, *args):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def fx(name):
    return os.path.join(FX, name)


class TestParsing(unittest.TestCase):
    def test_latlng_variants(self):
        self.assertEqual(tlkit.parse_latlng("37.4219983°, -122.0840000°"), (37.4219983, -122.084))
        self.assertEqual(tlkit.parse_latlng("geo:27.720022,-97.347951"), (27.720022, -97.347951))
        self.assertEqual(tlkit.parse_latlng({"latLng": "1.5°, 2.5°"}), (1.5, 2.5))
        self.assertEqual(tlkit.parse_latlng({"latitudeE7": 397392000, "longitudeE7": -1049903000}), (39.7392, -104.9903))
        self.assertIsNone(tlkit.parse_latlng("geo:0,0"))
        self.assertIsNone(tlkit.parse_latlng("91.0°, 10°"))

    def test_unsigned_e7_wraps(self):
        lat, lon = tlkit.parse_latlng({"latitudeE7": 397392000, "longitudeE7": -1049903000 + 4294967296})
        self.assertAlmostEqual(lon, -104.9903, places=6)

    def test_time_variants(self):
        t = tlkit.parse_time("2026-03-06T08:00:00.000-07:00")
        self.assertEqual(t.utcoffset(), dt.timedelta(hours=-7))
        self.assertEqual(tlkit.parse_time("1401634800000"), dt.datetime(2014, 6, 1, 15, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(tlkit.parse_time("2014-06-01T15:00:00Z").hour, 15)
        self.assertIsNone(tlkit.parse_time("yesterday"))
        # offset minutes win over the string's own offset
        self.assertEqual(tlkit.parse_time("2026-03-06T15:00:00.000Z", -420).hour, 8)

    def test_modes(self):
        self.assertEqual(tlkit.norm_mode("IN_PASSENGER_VEHICLE"), "driving")
        self.assertEqual(tlkit.norm_mode("in passenger vehicle"), "driving")
        self.assertEqual(tlkit.norm_mode("ON_BICYCLE"), "cycling")
        self.assertEqual(tlkit.norm_mode("SOMETHING_NEW"), "other")


class TestFormats(unittest.TestCase):
    def test_android(self):
        tl = tlkit.load(fx("Timeline.json"))
        self.assertEqual(tl.formats, ["android"])
        self.assertEqual((len(tl.visits), len(tl.trips), len(tl.points)), (17, 13, 13))
        self.assertEqual(tl.duplicates_removed, 2)
        self.assertEqual(tl.frequent_places["ChIJhome0000000000000000001"], "Home")
        # every trip got the timelinePath points inside its time window
        self.assertTrue(all(len(t.path) == 4 for t in tl.trips))
        nodist = [t for t in tl.trips if t.distance_source != "google"]
        self.assertEqual(len(nodist), 1)
        self.assertEqual(nodist[0].distance_source, "path")

    def test_ios_matches_android(self):
        a, i = tlkit.load(fx("Timeline.json")), tlkit.load(fx("location-history.json"))
        self.assertEqual(i.formats, ["ios"])
        self.assertEqual(len(i.visits), len(a.visits))
        self.assertEqual(len(i.trips), len(a.trips))
        self.assertAlmostEqual(sum(t.distance_m for t in i.trips if t.distance_source == "google"),
                               sum(t.distance_m for t in a.trips if t.distance_source == "google"))
        self.assertEqual(len(i.memories), 1)
        self.assertEqual(i.visits[0].semantic, "HOME")

    def test_semantic_has_names(self):
        tl = tlkit.load(fx("2026_MARCH.json"))
        self.assertEqual(tl.formats, ["semantic"])
        self.assertIn("Union Station", {v.name for v in tl.visits})
        self.assertTrue(all(t.path for t in tl.trips))

    def test_records_and_junk(self):
        tl = tlkit.load(fx("Records.json"))
        self.assertEqual(len(tl.points), 30)
        self.assertEqual(tl.skipped, 1)
        self.assertTrue(all(-105 < p.lon < -104 for p in tl.points))

    def test_takeout_zip_skips_settings(self):
        tl = tlkit.load(fx("takeout-location-history.zip"))
        self.assertEqual(sorted(tl.formats), ["records", "semantic"])
        self.assertFalse(any("Settings.json" in f for f in tl.files))

    def test_bad_inputs(self):
        with self.assertRaises(tlkit.TimelineError):
            tlkit.load(fx("not-timeline.json"))
        with self.assertRaises(tlkit.TimelineError):
            tlkit.load(fx("cut-off.json"))
        with self.assertRaises(tlkit.TimelineError):
            tlkit.load(fx("nope.json"))

    def test_folder_input(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("Timeline.json", "Records.json"):
                with open(fx(n), "rb") as s, open(os.path.join(d, n), "wb") as o:
                    o.write(s.read())
            tl = tlkit.load(d)
            self.assertEqual(sorted(tl.formats), ["android", "records"])


class TestInfo(unittest.TestCase):
    def test_json_report(self):
        code, out, err = run("info.py", fx("Timeline.json"), "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(out)
        self.assertEqual(r["visits"], 17)
        drive = [m for m in r["by_mode"] if m["mode"] == "Driving"][0]
        self.assertEqual(drive["trips"], 11)
        self.assertEqual(r["top_places"][0]["place"], "Home")

    def test_date_filter(self):
        code, out, _ = run("info.py", fx("Timeline.json"), "--from", "2026-07-01", "--json")
        r = json.loads(out)
        self.assertEqual(r["trips"], 2)
        self.assertEqual(r["in_file_before_date_filter"]["trips"], 13)

    def test_markdown_and_error(self):
        code, out, _ = run("info.py", fx("location-history.json"), "--unit", "mi")
        self.assertEqual(code, 0)
        self.assertIn("## Distance by travel mode", out)
        code, _, err = run("info.py", fx("not-timeline.json"))
        self.assertEqual(code, 1)
        self.assertIn("not a Google Timeline export", err)


class TestExport(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def out(self, n):
        return os.path.join(self.d, n)

    def test_gpx_valid(self):
        code, _, err = run("export.py", fx("Timeline.json"), "--to", "gpx", "-o", self.out("t.gpx"))
        self.assertEqual(code, 0, err)
        root = ET.parse(self.out("t.gpx")).getroot()
        ns = {"g": "http://www.topografix.com/GPX/1/1"}
        self.assertEqual(len(root.findall("g:wpt", ns)), 17)
        self.assertEqual(len(root.findall("g:trk", ns)), 13)
        # start + 4 path points + end
        self.assertEqual(len(root.findall("g:trk", ns)[0].findall(".//g:trkpt", ns)), 6)

    def test_kml_split_month(self):
        code, out, err = run("export.py", fx("Timeline.json"), "--to", "kml", "--split", "month", "-o", self.out("k"))
        self.assertEqual(code, 0, err)
        files = sorted(os.listdir(self.out("k")))
        self.assertEqual(files, ["Timeline-2026-03.kml", "Timeline-2026-07.kml"])
        ET.parse(os.path.join(self.out("k"), files[0]))

    def test_xlsx_sheets(self):
        code, _, err = run("export.py", fx("Timeline.json"), "--to", "xlsx", "-o", self.out("t.xlsx"))
        self.assertEqual(code, 0, err)
        names = zipfile.ZipFile(self.out("t.xlsx")).namelist()
        self.assertIn("xl/worksheets/sheet2.xml", names)
        wb = zipfile.ZipFile(self.out("t.xlsx")).read("xl/workbook.xml").decode()
        self.assertIn('name="Visits"', wb)
        self.assertIn('name="Trips"', wb)

    def test_csv_mode_filter(self):
        code, _, err = run("export.py", fx("Timeline.json"), "--to", "csv", "--mode", "walking", "-o", self.out("w.csv"))
        self.assertEqual(code, 0, err)
        rows = open(self.out("w.csv"), encoding="utf-8-sig").read().strip().splitlines()
        self.assertEqual(len(rows), 3)
        self.assertIn("Walking", rows[1])

    def test_points_only(self):
        code, _, err = run("export.py", fx("Records.json"), "--to", "gpx", "-o", self.out("p.gpx"))
        self.assertEqual(code, 0, err)
        self.assertIn("raw points", open(self.out("p.gpx")).read())

    def test_geojson(self):
        code, _, err = run("export.py", fx("2026_MARCH.json"), "--to", "geojson", "-o", self.out("g.geojson"))
        self.assertEqual(code, 0, err)
        g = json.load(open(self.out("g.geojson")))
        self.assertEqual(len(g["features"]), 25)

    def test_refuses_overwrite(self):
        p = self.out("t.gpx")
        open(p, "w").write("x")
        code, _, err = run("export.py", fx("Timeline.json"), "-o", p)
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(open(p).read(), "x")

    def test_tz_shifts_dates(self):
        code, _, err = run("export.py", fx("2026_MARCH.json"), "--to", "csv", "--what", "visits", "--tz",
                           "America/Denver", "-o", self.out("v.csv"))
        self.assertEqual(code, 0, err)
        first = open(self.out("v.csv"), encoding="utf-8-sig").read().splitlines()[1]
        self.assertTrue(first.startswith("2026-03-06,00:00"), first)


class TestMileage(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_rates_by_date(self):
        self.assertEqual(mileage.irs_rate(dt.date(2026, 6, 30)), 0.725)
        self.assertEqual(mileage.irs_rate(dt.date(2026, 7, 1)), 0.76)
        self.assertEqual(mileage.irs_rate(dt.date(2025, 3, 1)), 0.70)
        self.assertEqual(mileage.irs_rate(dt.date(2022, 8, 1)), 0.625)
        self.assertEqual(mileage.irs_rate(dt.date(2026, 8, 1), "medical"), 0.235)
        self.assertEqual(mileage.irs_rate(dt.date(2026, 8, 1), "charity"), 0.14)

    def test_log(self):
        out = os.path.join(self.d, "m.xlsx")
        code, so, err = run("mileage.py", fx("Timeline.json"), "--year", "2026", "--names", fx("places.csv"),
                            "--join-stops", "10", "-o", out, "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(so)
        self.assertEqual(r["drives"], 10)
        self.assertEqual(r["merged_stops"], 1)
        self.assertEqual(r["commute_rows"], 2)
        self.assertEqual(r["rates"], [0.725, 0.76])
        self.assertEqual(r["top_routes"][0]["to"], "Acme client office")
        # value = miles x rate per drive
        jul = [m for m in r["by_month"] if m["month"] == "2026-07"][0]
        self.assertAlmostEqual(jul["value"], round(19700 / 1609.344 * 0.76, 2), places=1)
        self.assertEqual(len(zipfile.ZipFile(out).namelist()), 9)

    def test_weekday_and_min(self):
        out = os.path.join(self.d, "m.csv")
        code, so, err = run("mileage.py", fx("Timeline.json"), "--year", "2026", "--weekdays", "--min-miles", "2",
                            "-o", out, "--json")
        r = json.loads(so)
        self.assertEqual(r["skipped_weekend"], 3)
        self.assertEqual(r["skipped_short"], 2)
        self.assertEqual(r["drives"], 6)

    def test_own_rate_km(self):
        out = os.path.join(self.d, "k.csv")
        code, so, err = run("mileage.py", fx("location-history.json"), "--from", "2026-07-15", "--until", "2026-07-15",
                            "--unit", "km", "--rate", "0.5", "-o", out, "--json")
        r = json.loads(so)
        self.assertEqual(r["rates"], [0.5])
        self.assertAlmostEqual(r["distance"], 19.7, places=1)

    def test_no_drives(self):
        code, _, err = run("mileage.py", fx("Records.json"), "-o", os.path.join(self.d, "x.xlsx"))
        self.assertEqual(code, 1)
        self.assertIn("No drives", err)


class TestSkillMd(unittest.TestCase):
    def test_frontmatter(self):
        text = open(os.path.join(SCRIPTS, "..", "SKILL.md"), encoding="utf-8").read()
        fm = text.split("---")[1]
        desc = [l for l in fm.splitlines() if l.startswith("description:")][0][len("description:"):].strip().strip('"')
        self.assertLessEqual(len(desc), 1024)
        self.assertNotIn("<", desc)
        self.assertIn("name: google-timeline-exporter", fm)

    def test_help(self):
        for s in ("info.py", "export.py", "mileage.py"):
            code, out, _ = run(s, "--help")
            self.assertEqual(code, 0)




def _tmpjson(obj, name="x.json"):
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    return p


SEM_OLD = {"timelineObjects": [
    {"activitySegment": {  # mode only in activities[], no start/end location, path only
        "duration": {"startTimestampMs": "1367420400000", "endTimestampMs": "1367422200000"},
        "activities": [{"activityType": "IN_PASSENGER_VEHICLE", "probability": 90}],
        "waypointPath": {"waypoints": [{"latE7": 374000000, "lngE7": -1221000000},
                                       {"latE7": 374500000, "lngE7": -1221500000}]}}},
    {"placeVisit": {"location": {"latitudeE7": 374500000, "longitudeE7": -1221500000, "name": "Chevron"},
                    "duration": {"startTimestampMs": "1367422200000", "endTimestampMs": "1367425800000"},
                    "visitConfidence": 85,
                    "childVisits": [{"location": {"latitudeE7": 374501000, "longitudeE7": -1221501000,
                                                  "name": "Subway Restaurant"},
                                     "duration": {"startTimestampMs": "1367422800000",
                                                  "endTimestampMs": "1367424000000"}}]}},
]}


class TestRealInputFixes(unittest.TestCase):
    """Regression tests for problems found by testing on real public exports."""

    def test_old_semantic_mode_from_activities_and_path_endpoints(self):
        tl = tlkit.load(_tmpjson(SEM_OLD))
        self.assertEqual(len(tl.trips), 1)
        self.assertEqual(tl.trips[0].mode, "driving")
        self.assertAlmostEqual(tl.trips[0].slat, 37.4)
        self.assertAlmostEqual(tl.trips[0].elat, 37.45)
        self.assertEqual(tl.skipped, 0)

    def test_child_visits_and_confidence_scale(self):
        tl = tlkit.load(_tmpjson(SEM_OLD))
        names = [v.name for v in tl.visits]
        self.assertIn("Subway Restaurant", names)
        self.assertEqual([v.level for v in tl.visits if v.name == "Subway Restaurant"], [1])
        self.assertEqual([v.prob for v in tl.visits if v.name == "Chevron"], [0.85])

    def test_utc_warning_for_old_takeout(self):
        tl = tlkit.load(_tmpjson(SEM_OLD))
        self.assertTrue(any("--tz" in w for w in tl.warnings))
        tl = tlkit.load(_tmpjson(SEM_OLD), tlkit.tz_from_name("America/Los_Angeles"))
        self.assertFalse(any("--tz" in w for w in tl.warnings))

    def test_orphan_path_points_kept(self):
        ios = [{"startTime": "2025-01-01T10:00:00.000-07:00", "endTime": "2025-01-01T12:00:00.000-07:00",
                "timelinePath": [{"point": "geo:39.7,-105.0", "durationMinutesOffsetFromStartTime": "0"},
                                 {"point": "geo:39.8,-105.1", "durationMinutesOffsetFromStartTime": "60"},
                                 {"point": "geo:39.9,-105.2", "durationMinutesOffsetFromStartTime": "120"}]}]
        tl = tlkit.load(_tmpjson(ios))
        self.assertEqual(len(tl.points), 3)
        self.assertTrue(any("path points" in w for w in tl.warnings))
        code, out, err = run("export.py", _tmpjson(ios), "--to", "gpx", "-o", os.path.join(tempfile.mkdtemp(), "p.gpx"))
        self.assertEqual(code, 0, err)

    def test_day_includes_overnight_visit(self):
        tl = tlkit.load(fx("Timeline.json"))
        v = tl.visits[0]
        start_day = tlkit.local(v.start).date()
        # a visit that started the evening before still counts for the next day
        v.end = v.start + dt.timedelta(days=1)
        tl.filter(start_day + dt.timedelta(days=1), start_day + dt.timedelta(days=1))
        self.assertIn(v, tl.visits)

    def test_unknown_mode_is_an_error(self):
        with self.assertRaises(tlkit.TimelineError) as c:
            tlkit.parse_modes(["drivng"])
        self.assertIn("driving", str(c.exception))
        self.assertEqual(tlkit.parse_modes(["car,bike"]), {"driving", "cycling"})
        code, out, err = run("export.py", fx("Timeline.json"), "--mode", "teleport")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)

    def test_names_csv_errors_are_clean(self):
        d = tempfile.mkdtemp()
        bad = os.path.join(d, "n.csv")
        with open(bad, "w") as f:
            f.write("name,lat,lon\nSmith, Jones,39.7,-105.0\n")
        u16 = os.path.join(d, "u16.csv")
        with open(u16, "w", encoding="utf-16") as f:
            f.write("name,lat,lon\nGym,39.7,-105.0\n")
        self.assertTrue(tlkit.Names(u16))
        for p in (bad, os.path.join(d, "missing.csv")):
            code, out, err = run("export.py", fx("Timeline.json"), "--names", p, "-o", os.path.join(d, "o.gpx"))
            self.assertEqual(code, 1, err)
            self.assertNotIn("Traceback", err)

    def test_split_onto_existing_file_and_wrong_extension(self):
        d = tempfile.mkdtemp()
        f = os.path.join(d, "exists.gpx")
        open(f, "w").close()
        code, out, err = run("export.py", fx("Timeline.json"), "--split", "day", "-o", f)
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        code, out, err = run("export.py", fx("Timeline.json"), "--to", "kml", "-o", os.path.join(d, "x.gpx"))
        self.assertEqual(code, 1)
        self.assertIn(".gpx", err)

    def test_visit_leave_date_column(self):
        d = tempfile.mkdtemp()
        code, out, err = run("export.py", fx("Timeline.json"), "--to", "csv", "--what", "visits", "-o",
                             os.path.join(d, "v.csv"))
        self.assertEqual(code, 0, err)
        with open(os.path.join(d, "v.csv"), encoding="utf-8-sig") as f:
            self.assertIn("Leave date", f.readline())

    def test_mileage_value_is_shown_miles_times_rate(self):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "m.csv")
        code, o, err = run("mileage.py", fx("Timeline.json"), "-o", out)
        self.assertEqual(code, 0, err)
        import csv
        with open(out, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            self.assertAlmostEqual(float(r["Value if business ($)"]),
                                   round(float(r["Miles"]) * float(r["Rate ($/mile)"]), 2), places=2)

    def test_info_outside_range_and_reversed_range(self):
        code, out, err = run("info.py", fx("Timeline.json"), "--from", "1999-01-01", "--until", "1999-12-31")
        self.assertEqual(code, 0, err)
        self.assertIn("The file covers", out)
        code, out, err = run("info.py", fx("Timeline.json"), "--from", "2026-12-31", "--until", "2026-01-01")
        self.assertEqual(code, 1)
        self.assertIn("swap", err)

    def test_runs_isolated(self):
        p = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "info.py"), fx("Timeline.json")],
                           capture_output=True, text=True, cwd=tempfile.gettempdir())
        self.assertEqual(p.returncode, 0, p.stderr)


class TestPonytailFixes(unittest.TestCase):
    """Regression tests for the ponytail review and audit findings."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_commute_still_flagged_with_own_place_names(self):
        names = os.path.join(self.d, "names.csv")
        with open(names, "w") as f:
            f.write("name,place_id,lat,lon\nMy house,ChIJhome0000000000000000001,,\n"
                    "Main office,ChIJwork0000000000000000002,,\n")
        code, so, err = run("mileage.py", fx("Timeline.json"), "--year", "2026", "--names", names,
                            "-o", os.path.join(self.d, "m.csv"), "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(so)
        self.assertEqual(r["commute_rows"], 2)
        self.assertIn("Main office", {x["to"] for x in r["top_routes"]} | {x["from"] for x in r["top_routes"]})

    def test_visit_index_matches_full_scan(self):
        tl = tlkit.load(fx("Timeline.json"))
        idx = mileage._VisitIndex(tl.visits)
        for t in tl.trips:
            for when, before in ((t.start, True), (t.end, False)):
                window = [v for v in tl.visits if abs((tlkit._utc(v.end if before else v.start) - tlkit._utc(when))
                                                      .total_seconds()) <= 45 * 60]
                self.assertEqual(sorted(map(id, idx.near(when, before))), sorted(map(id, window)))

    def test_join_stops(self):
        T = tlkit.Trip
        a = dt.datetime(2026, 3, 2, 8, 0, tzinfo=dt.timezone.utc)
        t1 = T(a, a + dt.timedelta(minutes=20), 39.70, -104.90, 39.71, -104.91, 10000, "driving")
        t2 = T(a + dt.timedelta(minutes=24), a + dt.timedelta(minutes=40), 39.7101, -104.9101, 39.80, -104.95, 5000,
               "driving")
        t3 = T(a + dt.timedelta(hours=3), a + dt.timedelta(hours=4), 39.80, -104.95, 39.70, -104.90, 7000, "driving")
        out, merged = mileage._join_stops([t1, t2, t3], 5)
        self.assertEqual((len(out), merged), (2, 1))
        self.assertEqual(out[0].distance_m, 15000)
        self.assertEqual(mileage._join_stops([t1, t2, t3], 0)[1], 0)

    def test_csv_guard_keeps_coordinates_plain(self):
        import tablekit
        self.assertEqual(tablekit._csv_text("-33.86000, 151.20000"), "-33.86000, 151.20000")
        self.assertEqual(tablekit._csv_text("-12.5"), "-12.5")
        self.assertEqual(tablekit._csv_text("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(tablekit._csv_text("-2+3"), "'-2+3")
        self.assertEqual(tablekit._csv_text("@SUM(A1)"), "'@SUM(A1)")

    def test_xlsx_totals_are_formulas_outside_filter(self):
        out = os.path.join(self.d, "m.xlsx")
        code, so, err = run("mileage.py", fx("Timeline.json"), "--year", "2026", "-o", out, "--json")
        self.assertEqual(code, 0, err)
        n = json.loads(so)["drives"]
        z = zipfile.ZipFile(out)
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn(f"<f>SUM(G2:G{n + 1})</f>", sheet)
        self.assertIn(f'<autoFilter ref="A1:O{n + 1}"/>', sheet)
        self.assertIn(f"$A$1:$O${n + 1}<", z.read("xl/workbook.xml").decode())

    def test_xlsx_sheet_name_apostrophe(self):
        import tablekit
        p = os.path.join(self.d, "a.xlsx")
        tablekit.write_xlsx(p, [("Don't", ["a"], [[1]])])
        self.assertIn("'Don''t'!", zipfile.ZipFile(p).read("xl/workbook.xml").decode())

    def test_what_with_spaces_and_all_plus_points(self):
        code, so, err = run("export.py", fx("Timeline.json"), "--to", "csv", "--what", "visits, trips",
                            "-o", os.path.join(self.d, "a.csv"), "--json")
        self.assertEqual(code, 0, err)
        code, so, err = run("export.py", fx("Timeline.json"), "--to", "gpx", "--what", "all,points",
                            "-o", os.path.join(self.d, "b.gpx"), "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(so)
        self.assertTrue(r["visits"] and r["trips"] and r["points"])

    def test_day_with_range_is_an_error(self):
        code, _, err = run("export.py", fx("Timeline.json"), "--day", "2026-03-02", "--from", "2026-03-01",
                           "-o", os.path.join(self.d, "x.gpx"))
        self.assertEqual(code, 1)
        self.assertIn("--day", err)

    def test_broken_zip_in_folder_and_unwritable_output(self):
        with open(os.path.join(self.d, "takeout-half.zip"), "wb") as f:
            f.write(b"PK\x03\x04 half a download")
        with open(fx("Timeline.json"), "rb") as src, open(os.path.join(self.d, "Timeline.json"), "wb") as dst:
            dst.write(src.read())
        code, so, err = run("info.py", self.d, "--json")
        self.assertEqual(code, 0, err)
        self.assertIn("not a complete zip", so)
        blocker = os.path.join(self.d, "file")
        open(blocker, "w").close()
        code, _, err = run("mileage.py", fx("Timeline.json"), "-o", os.path.join(blocker, "sub", "m.xlsx"))
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)

    def test_too_big_file_has_clear_error(self):
        old = tlkit.MAX_JSON_BYTES
        tlkit.MAX_JSON_BYTES = 100
        try:
            with self.assertRaises(tlkit.TimelineError) as cm:
                tlkit.load(fx("Timeline.json"))
            self.assertIn("Semantic Location History", str(cm.exception))
        finally:
            tlkit.MAX_JSON_BYTES = old


if __name__ == "__main__":
    unittest.main()
