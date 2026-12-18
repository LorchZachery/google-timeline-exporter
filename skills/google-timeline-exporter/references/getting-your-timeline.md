# Getting your Google Maps Timeline

Since 2024 Google keeps Timeline (formerly Location History) on your phone instead of in your Google account. Google Takeout and timeline.google.com on a computer no longer have it, so export it from the phone.

## Android

1. Open **Settings** > **Location** (or **Location services**) > **Timeline**.
2. Tap **Export Timeline data** > **Continue**, then pick a folder and **Save**.
3. You get `Timeline.json`. Move it to your computer (USB, Google Drive, email to yourself).

On some phones the same option is in Google Maps: profile picture > **Your Timeline** > ⋯ > **Location and privacy settings** > **Export Timeline data**.

## iPhone and iPad

1. Open **Google Maps** > tap your profile picture > **Your Timeline**.
2. Tap ⋯ (top right) > **Location and privacy settings** > **Export Timeline data**.
3. Save the file (`location-history.json`) to Files, then AirDrop or upload it to your computer.

## Backups and a new phone

Google Maps > **Your Timeline** > the cloud icon turns on encrypted backups. On a new phone, sign in to the same account and import the backup from that screen. A backup is not a file you can open; export to get one.

## Old Google Takeout downloads (before 2024)

If you downloaded Location History from takeout.google.com before the move, the zip holds:
- `Location History (Timeline)/Records.json` (or `Location History/Location History.json`): every raw GPS point.
- `Semantic Location History/2019/2019_MARCH.json` and so on: visits with place names and addresses, and trips.

Pass the whole zip; the scripts read it without unpacking. Keep the zip: it's the only copy with place names.

## What each format holds

| | Android Timeline.json | iPhone location-history.json | Takeout Semantic | Takeout Records.json |
|---|---|---|---|---|
| Visits (place stays) | yes | yes | yes | no |
| Place names, addresses | no (IDs and Home/Work) | no | yes | no |
| Trips with mode and distance | yes | yes | yes | no |
| Route path points | yes (timelinePath) | yes (minutes after start) | yes | no |
| Raw GPS points | some (rawSignals) | no | no | yes |
| Time zone | offset per entry | offset per entry | UTC (use --tz) | UTC (use --tz) |

## Common problems

- **Export option missing**: update Google Maps; Timeline must have been on (Settings > Location > Timeline).
- **Only the last few months**: Timeline's auto-delete setting (3, 18 or 36 months) removed older data. Nothing can bring it back.
- **The file is huge**: files up to 300 MB work (reading one takes about 8 times its size in memory). Use `--from/--until` or `--split month` for the outputs. Over 300 MB the scripts stop with a message: for old Takeout, pass the `Semantic Location History` folder instead of `Records.json`.
- **"Not valid JSON"**: the copy was cut off. Export again and copy the file whole.
