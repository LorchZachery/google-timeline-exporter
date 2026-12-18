# Google Timeline Exporter: Google Maps Timeline to GPX, KML and Excel, Places Visited and Mileage Logs

An open-source **AI agent skill for Claude, ChatGPT and Codex** that opens your Google Maps Timeline export and turns it into files you can use. Give your AI assistant `Timeline.json` (Android), `location-history.json` (iPhone) or an old Google Takeout Location History zip and ask in plain words: convert my Google Timeline to GPX, show my 2025 trips in Google Earth, list every place I visited in Italy, how many miles did I drive last year, make a mileage log for my taxes.

Timeline exports are nested JSON in four different layouts, with no place names in the new ones, duplicate entries and coordinates written as text like `"39.7392°, -104.9903°"`. A chat assistant that converts one by hand drops trips, mixes up time zones and invents distances. This skill gives it **tested Python scripts** that read every format, report exactly what they found, and write real GPX, KML, GeoJSON, CSV and Excel files.

[Guide and FAQ on lorchlabs.com](https://lorchlabs.com/skills/google-timeline-exporter)

Works with **Claude Code, Claude.ai, ChatGPT, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI** and any agent that supports the open [Agent Skills](https://agentskills.io) format. The scripts are plain Python 3.9+ with no dependencies, and work offline. Not affiliated with Google.

## Questions it answers

### How do I export my Google Maps Timeline?
Since 2024 Timeline is stored on your phone, so Google Takeout no longer has it. **Android:** Settings > Location > Timeline > Export Timeline data (saves `Timeline.json`). **iPhone:** Google Maps > your profile picture > Your Timeline > ⋯ > Location and privacy settings > Export Timeline data (saves `location-history.json`). Full steps: [getting-your-timeline.md](skills/google-timeline-exporter/references/getting-your-timeline.md).

### How do I open or view a Timeline.json file?
`info.py Timeline.json` shows the dates covered, visits and trips, distance by travel mode (driving, walking, cycling, flying, train...), your most visited places with Google Maps links, and gaps with no data.

### How do I convert Google Timeline to GPX or KML (a Google Timeline to GPX converter)?
`export.py Timeline.json --to gpx` writes visits as waypoints and trips as tracks that follow the recorded route. `--to kml` opens in Google Earth (with the time slider) and Google My Maps (`--split month` keeps each file under My Maps' 2,000-place limit). `--split day` makes one GPX per day for Strava, Garmin Connect or Gaia GPS.

### How do I export Google Timeline to Excel for free?
`export.py Timeline.json --to xlsx` writes a workbook with a Visits sheet (date, arrive, leave, minutes, place, coordinates, Google Maps link) and a Trips sheet (date, times, mode, distance, start and end). `--to csv` for CSV.

### Can I make a mileage log from Google Timeline?
`mileage.py Timeline.json --year 2026` lists every drive with date, start and end time, from, to and miles, plus blank Purpose and Business columns to fill in, totals by month and your most frequent routes. It fills in the IRS standard mileage rate for each drive's date (2026: 72.5 cents per mile to June 30, 76 cents from July 1), marks home-to-work commutes, joins drives split by a quick gas stop (`--join-stops 5`) and takes your employer's rate (`--rate 0.50`). Name your clients and offices with `--names places.csv`.

### Does it read old Google Takeout Location History?
Yes: `Records.json` (raw GPS points) and `Semantic Location History` month files (visits with place names and addresses), straight from the Takeout zip.

A **Google Timeline exporter**, **Timeline JSON to GPX converter**, **location history viewer** and **Google Timeline mileage tracker** your AI assistant runs on your own file, with nothing uploaded to a website.

## Example output

`mileage.py Timeline.json --year 2026 --names places.csv --join-stops 10`:

```text
**Done:** mileage log with 10 drives written to `mileage-2026.xlsx`

| | |
|---|---|
| Dates | 2026-03-06 to 2026-07-15 |
| Drives | 10 |
| Total distance | 51.8 mi |
| Value if every drive were business | $37.99 (IRS standard business rates: 0.725, 0.76 per mile) |
| Home-to-work commutes (marked in Notes) | 2 |
| Short stops joined into one drive | 1 |

Most frequent routes:
- Home → Acme client office: 3 drives
- Acme client office → Home: 3 drives
```

## Install

### Claude Code

```text
/plugin marketplace add LorchZachery/google-timeline-exporter
/plugin install google-timeline-exporter@google-timeline-exporter
```

### Codex, Cursor, GitHub Copilot, Gemini CLI and other agents

```bash
npx skills add LorchZachery/google-timeline-exporter
```

This uses the open-source [`skills`](https://github.com/vercel-labs/skills) installer (needs Node.js) and asks which agents to install for.

### Claude.ai and the Claude desktop app

1. Download `google-timeline-exporter.zip` from this repo's [Releases](https://github.com/LorchZachery/google-timeline-exporter/releases) page.
2. In Claude, open **Customize > Skills** (on some plans and versions this is under **Settings**), choose **Add**, then **Upload skill**, and select the zip.
3. Turn the skill on. Skills need code execution enabled; on Team and Enterprise plans an admin may need to allow uploads.

### ChatGPT

1. Download `google-timeline-exporter.zip` from [Releases](https://github.com/LorchZachery/google-timeline-exporter/releases).
2. In ChatGPT, open **Skills** (at the time of writing: **Plugins** in the sidebar, then the **Skills** tab), choose **Add**, then **Upload from your computer**.
3. Skills in ChatGPT are currently available on Business, Enterprise, Healthcare and Edu workspaces, and a workspace admin may need to enable skill uploads. Menu names change; check OpenAI's help center if yours differ.

### Remote MCP server: ChatGPT, Claude and other apps, nothing to install

The same scripts also run as a free remote MCP server. No account, no sign-in:

```text
https://timeline-mcp.lorchlabs.com/mcp
```

- **ChatGPT**: open **Plugins**, choose **+**, then **Add custom MCP server**, paste the URL and pick **No authentication**.
- **Claude**: **Customize > Connectors > Add custom connector**, paste the URL, choose **No sign-in**.
- **Claude Code**: `claude mcp add --transport http google-timeline-exporter https://timeline-mcp.lorchlabs.com/mcp`
- **Codex**: `codex mcp add google-timeline-exporter --url https://timeline-mcp.lorchlabs.com/mcp`

Files are processed in memory and deleted when the tool finishes. Setup for VS Code, Cursor and other clients: [lorchlabs.com/mcp](https://lorchlabs.com/mcp).

### Manual install

Copy the `skills/google-timeline-exporter` folder into your agent's skills folder (for example `~/.claude/skills/` for Claude Code).

## How to use it

Attach or point to your export and just ask, for example:

- "Convert my Google Timeline to GPX, one file per day."
- "Show my 2025 road trip in Google Earth."
- "Make a spreadsheet of every place I visited last year."
- "How many miles did I drive in 2026, and how many did I walk?"
- "Make a mileage log for my business drives this year, weekdays only."
- "Where was I on March 3?"

## The scripts

All in `skills/google-timeline-exporter/scripts/`, Python 3.9+ standard library only, each with `--help`, a markdown report by default and `--json`:

| Script | What it does |
|---|---|
| `info.py` | Format, dates, visits, trips, distance by mode and year, top places, gaps, warnings, next steps |
| `export.py` | GPX, KML, GeoJSON, CSV or Excel; filter by dates, day or travel mode; one file per day, month or year |
| `mileage.py` | Mileage log (Excel or CSV) with IRS rates by date, commute marks, joined stops, routes and monthly totals |

Every script writes new files and never changes its input. Run the tests with `python3 -m unittest discover -s tests` (or `python3 -m pytest -q`); `tests/make_fixtures.py` builds synthetic exports in all four formats.

## FAQ

**Does it upload my location history anywhere?**
No. The scripts run on your computer (or in your AI tool's sandbox) and make no network requests. Online Timeline converters ask you to upload years of your locations; this doesn't.

**Why are my places shown as coordinates?**
Google's new Timeline exports don't include place names, only coordinates, place IDs and Home/Work labels. Each place has a Google Maps link; give your own names with a `places.csv` (name plus place_id, or name plus lat and lon).

**My Takeout download has no Timeline. Why?**
Google moved Timeline onto phones in 2024. Export it from the phone (steps above). Old Takeout zips from before the move still work.

**Is the mileage log good enough for the IRS?**
It records date, start and destination and miles from Timeline; you add the business purpose. The IRS expects a log kept at or near the time of the trip, so fill it in regularly. This is a record-keeping aid, not tax advice.

**Are the distances accurate?**
They are Google's own route distances. When Google gave none, the script measures the recorded path (or the straight line) and says so.

## License

[MIT](LICENSE)

More free skills from Lorch Labs: [GPX file fixer](https://github.com/LorchZachery/gpx-file-fixer) · [Printable topo map](https://github.com/LorchZachery/printable-topo-map) · [Photo date fixer (Google Takeout dates, sort by date taken)](https://github.com/LorchZachery/photo-date-fixer) · [Wrapped for any app](https://github.com/LorchZachery/wrapped-anything) · [CSV to ICS converter](https://github.com/LorchZachery/csv-to-ics-converter) · [MBOX viewer](https://github.com/LorchZachery/mbox-viewer) · [VCF contacts converter](https://github.com/LorchZachery/vcf-contacts-converter) · [Backcountry trip planner](https://github.com/LorchZachery/backcountry-trip-planner)

<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · [admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>
