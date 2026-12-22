---
name: google-timeline-exporter
description: "Google Maps Timeline exporter and mileage log maker that runs tested scripts on the real export instead of guessing. Use it when someone has a Google Timeline or Location History export (Timeline.json from an Android phone, location-history.json from Google Maps on iPhone, or old Google Takeout Records.json and Semantic Location History files) and wants to open, view or understand it, export Google Timeline to Excel, CSV, GPX, KML or GeoJSON, see it in Google Earth or Google My Maps, list every place visited or every trip, find where they were on a date, total miles driven, walked or flown per year, or build a mileage log for taxes, IRS deduction or work reimbursement from Timeline drives. Reads all four export formats and Takeout zips, fixes duplicates and missing distances, and fills in the IRS standard mileage rate for each drive date (2026: 72.5 cents to June 30, 76 cents from July 1). Also explains how to export Timeline from the phone now that Takeout no longer has it."
license: MIT
compatibility: Python 3.9+ standard library. Works offline; no account, no upload, no API key.
metadata:
  author: Lorch Labs LLC
  version: "1.1.0"
---

# Google Timeline Exporter

Turn a Google Maps Timeline export into GPX, KML, GeoJSON, CSV, Excel and mileage logs with deterministic scripts. Timeline files hold years of visits, trips and GPS points in nested JSON with four different layouts: **never read the JSON into the chat or hand-write a GPX, KML or spreadsheet from it.** Run the scripts and report what they print.

## Ground rules (always)

- **Inspect first.** Run `info.py` on the input. It says which export format it is, the dates covered, distance by travel mode, the most visited places, gaps with no data, and which export to run next.
- **Location history is very private.** Work on the file locally. Don't paste coordinates, home or work locations, or lists of places into the chat unless the user asked for them. Outputs stay on the user's machine.
- **Never change the input.** Scripts only read it. They refuse to overwrite an existing output unless `--overwrite`.
- **Report every count and warning** the scripts print (duplicates removed, entries skipped, trips with estimated distance, files too big for My Maps). Never summarize a warning away.
- **Mileage logs are a record-keeping aid, not tax advice.** Purpose and Business columns are left for the user to fill in. Say that commutes from home to a regular workplace are usually not deductible, and that the IRS expects a log kept at or near the time of each trip.

## Getting the file

Since 2024 Timeline lives on the phone, so Google Takeout and the desktop site no longer have it. If the user has no file yet, give the steps from `references/getting-your-timeline.md`:
- **Android:** Settings > Location > Location services > Timeline > Export Timeline data. Saves `Timeline.json`.
- **iPhone:** Google Maps > profile picture > Your Timeline > ⋯ > Location and privacy settings > Export Timeline data. Saves `location-history.json`.
- **Old Takeout download** (before 2024): `Records.json` and `Semantic Location History/YEAR/YEAR_MONTH.json` inside the zip. Pass the zip as is.

## Running the scripts

Scripts are in `scripts/` next to this file and need only Python 3.9+. Every script has `--help`, prints a markdown report by default and JSON with `--json`. Exit code 0 is success; 1 is bad input (the message says why); 2 is a mistyped option. On Windows, use `py` (or `python`) if `python3` isn't found.

**The user didn't say where the file is?** Don't ask for a path. Run `info.py` with no file (or `find_files.py`, with a folder to look in another place): it lists the likely files in Downloads, Desktop and Documents, newest first, with the next command. Name the one you are about to use, so the user can say if it's the wrong one. It reads only file names and the names inside zips.

Inputs: any of the four formats, a Takeout `.zip`, a folder, or several files at once (they are merged and duplicates removed). Common options: `--from YYYY-MM-DD`, `--until YYYY-MM-DD`, `--unit mi|km`, `--tz America/Chicago` (new phone exports carry the local offset Google recorded; old Takeout Records and Semantic files are UTC, so always pass `--tz` for those, and info.py warns when it is needed), `--names places.csv` (the user's own names for places: columns `name` plus `place_id`, or `name`, `lat`, `lon`).

| The user says | Run |
|---|---|
| "What's in my Timeline export?", "open this Timeline.json", "how many miles did I drive in 2025?" | `info.py FILE` (add `--from/--until`, `--unit mi`) |
| "Google Timeline to GPX", "import into Strava/Garmin/Gaia" | `export.py FILE --to gpx` (`--split day` for one file per day; `--day 2025-07-04` for one day) |
| "Open it in Google Earth", "put it in Google My Maps", "timeline to KML" | `export.py FILE --to kml` (My Maps takes 2,000 places per layer: add `--split month`) |
| "Timeline to Excel/CSV", "list every place I visited" | `export.py FILE --to xlsx` (Visits and Trips sheets) or `--to csv` (`--what visits` or `--what trips`) |
| "Only my drives / walks / flights" | add `--mode driving` (or walking, cycling, flying, train, bus...) |
| "Where was I on March 3?" | `export.py FILE --to csv --day 2025-03-03 --what visits,trips` and read the rows back |
| "Raw GPS points" (old Records.json) | `export.py FILE --to gpx --what points` (one track per day) |
| "Mileage log", "mileage for taxes", "IRS mileage", "reimbursement" | `mileage.py FILE --year 2026` (`--weekdays`, `--min-miles 1`, `--join-stops 5`, `--rate 0.50` for an employer's rate, `--rate-type medical|charity`) |

## Workflow

1. **Inspect**: `python3 scripts/info.py INPUT`. Read "Issues found" and "Suggested next steps".
2. **Ask only what changes the result**: which dates? miles or km? which app the file is for (GPX vs KML)? For a mileage log: which year, weekdays only, their own rate or the IRS rate, and names for client or office places (offer a `places.csv` with name + lat + lon; the top-places list in `info.py` shows coordinates and Google Maps links to identify each one).
3. **Run** `export.py` or `mileage.py`.
4. **Report** in this shape:

```markdown
**Done:** <what was made, where>

| | Count |
|---|---|
| Visits | ... |
| Trips | ... |
| Distance | ... |

- <each file made, one line each>
- <each warning, in plain words>

Next: <one line: how to open it in the app they named, or fill in the mileage log>
```

5. Tell the user how to use what was made: Google Earth (File > Open the .kml), Google My Maps (Create a new map > Import), Strava/Garmin Connect (upload the .gpx as an activity; one day per file works best), Excel (open the .xlsx; the mileage log has Mileage log, By month, Frequent routes and About sheets).

## Facts the scripts rely on

- New exports (Android `Timeline.json`, iPhone `location-history.json`) have **no place names**, only coordinates, Google place IDs and Home/Work labels. Old Takeout files have names and addresses. `--names` adds the user's own.
- Trip distances are Google's own route distances. When Google gave none, the script measures the recorded path, or the straight line if there is no path, and says so in the Distance from / Notes column.
- IRS standard business mileage rates per mile: 2024 67¢, 2025 70¢, 2026 72.5¢ (Jan 1 to Jun 30) and 76¢ (from Jul 1). Medical/moving 2026: 20.5¢ then 23.5¢. Charity 14¢. Full table and sources: `references/mileage-log.md`.

No code execution available? Explain what the scripts would do and point the user to the repository; don't try to convert a Timeline file by hand in the chat.

## References

- `references/getting-your-timeline.md`: exporting Timeline on Android and iPhone, backups, old Takeout files, what each format holds.
- `references/outputs.md`: every output, columns, which apps open which format, limits (My Maps, Strava, Excel).
- `references/mileage-log.md`: what an IRS-ready mileage log needs, rates by year with sources, commute rules, employer reimbursement.
