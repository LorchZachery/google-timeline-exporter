import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "google-timeline-exporter", "scripts")
sys.path.insert(0, SCRIPTS)


def run(script, *args, env=None):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], capture_output=True, text=True,
                       encoding="utf-8", env=dict(os.environ, **(env or {})))
    return p.returncode, p.stdout, p.stderr


def drive(day, kind, meters):
    return {"startTime": f"2026-03-0{day}T08:00:00.000-07:00", "endTime": f"2026-03-0{day}T08:20:00.000-07:00",
            "activity": {"start": {"latLng": "39.7392°, -104.9903°"}, "end": {"latLng": "39.8392°, -104.9942°"},
                         "topCandidate": {"type": kind, "probability": 0.8}, "distanceMeters": meters}}


class UnknownMode(unittest.TestCase):
    def test_trips_left_out_of_the_log_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "Timeline.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"semanticSegments": [drive(1, "IN_PASSENGER_VEHICLE", 16093.44),
                                                drive(2, "UNKNOWN_ACTIVITY_TYPE", 32186.88)]}, f)
            code, out, err = run("mileage.py", p, "--year", "2026", "-o", os.path.join(d, "a.csv"), "--json")
            self.assertEqual(0, code, err)
            r = json.loads(out)
            self.assertEqual(1, r["drives"])
            self.assertTrue(any("1 trip (20.0 mi) had no travel mode" in w for w in r["warnings"]), r["warnings"])
            code, out, err = run("mileage.py", p, "--mode", "driving,unknown", "-o", os.path.join(d, "b.csv"), "--json")
            self.assertEqual((2, []), (json.loads(out)["drives"], json.loads(out)["warnings"]))


if __name__ == "__main__":
    unittest.main()
