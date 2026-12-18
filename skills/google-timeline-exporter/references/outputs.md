# Outputs

All outputs are written next to where you run the script (or to `-o`). Existing files are never overwritten unless `--overwrite`.

## export.py

| `--to` | What you get | Open with |
|---|---|---|
| `gpx` | Visits as waypoints, trips as tracks (start, recorded path, end), raw points as one track per day | Strava, Garmin Connect, Gaia GPS, OsmAnd, CalTopo, Google Earth |
| `kml` | Folders: Visits (placemarks), Trips (lines colored by mode), Raw points; each with a time span so Google Earth's time slider works | Google Earth, Google My Maps, QGIS |
| `geojson` | Points and lines with properties (kind, name, mode, start, end, distance) | geojson.io, QGIS, Mapbox, Felt |
| `xlsx` | Sheets Visits, Trips, Points with real Excel dates | Excel, Numbers, Google Sheets |
| `csv` | `NAME-visits.csv`, `NAME-trips.csv`, `NAME-points.csv` (UTF-8 with BOM for Excel) | anything |

`--split day|month|year` writes one gpx/kml/geojson file per period into a folder.

### Visits columns
Date, Arrive, Leave date (differs from Date for overnight stays), Leave, Minutes, Place, Type (Home, Work, ...), Address (old Takeout only), Latitude, Longitude, Place ID, Confidence, Google Maps (link that opens the place).

### Trips columns
Date, Start, End, Minutes, Mode, Km or Miles, Distance from (google, path, straight line), From/To lat and lon, Path points, Google activity, Confidence.

## mileage.py

An `.xlsx` with four sheets (or one `.csv` with `-o log.csv`):
- **Mileage log**: Date, Day, Start, End, From, To, Miles, Purpose (blank), Business? (blank), Notes, Rate, Value if business, coordinates, Minutes, and a Total row.
- **By month**: drives, miles and value per month.
- **Frequent routes**: From → To pairs and how often.
- **About**: source file, dates, which rate was used, how to finish the log.

## Limits worth knowing

- Google My Maps: 2,000 features per layer, 5 MB per imported file. Use `--split month`.
- Strava and Garmin Connect take one activity per GPX; upload a day file with `--split day --mode walking` (or cycling).
- Excel: 1,048,576 rows per sheet. Raw points beyond that need `--to csv` or a date range.
- New exports have no place names; Place shows Home/Work or coordinates. Add names with `--names places.csv`.
