# Mileage logs from Google Timeline

`mileage.py` turns every drive in Timeline into one row of a mileage log. It is a record-keeping aid, not tax advice.

## What a log needs (IRS Publication 463)

For each business trip: the **date**, the **destination**, the **business purpose**, and the **miles**. The IRS wants records made at or near the time of the trip. Timeline supplies date, times, start, destination and miles; the user adds Purpose and marks Business Y/N, ideally as they go (weekly works well with `--from/--until`).

Commuting between home and a regular workplace is personal, not business (usually not deductible). The script marks Home ↔ Work drives in Notes. Drives from home to a temporary work site, a client or a second workplace can be business.

## IRS standard mileage rates (dollars per mile)

| Period | Business | Medical / moving* | Charity |
|---|---|---|---|
| 2026 from Jul 1 | 0.76 | 0.235 | 0.14 |
| 2026 Jan 1 to Jun 30 | 0.725 | 0.205 | 0.14 |
| 2025 | 0.70 | 0.21 | 0.14 |
| 2024 | 0.67 | 0.21 | 0.14 |
| 2023 | 0.655 | 0.22 | 0.14 |
| 2022 Jul 1 to Dec 31 | 0.625 | 0.22 | 0.14 |
| 2022 Jan 1 to Jun 30 | 0.585 | 0.18 | 0.14 |
| 2021 | 0.56 | 0.16 | 0.14 |
| 2020 | 0.575 | 0.17 | 0.14 |
| 2019 | 0.58 | 0.20 | 0.14 |

\* Moving expenses are deductible only for some members of the armed forces and certain other federal personnel.

Sources: IRS IR-2025-128 (2026 rates, 72.5¢), IRS Announcement 2026-11 (72.5¢ → 76¢ for July 1 to December 31, 2026), and the IRS "Standard mileage rates" page for earlier years. Rates for years after 2026 aren't in this version: the script warns and you can pass `--rate`.

## Options

- `--year 2026` or `--from 2026-01-01 --until 2026-03-31`
- `--weekdays`: Monday to Friday only.
- `--min-miles 1`: leave out very short hops (default 0.3).
- `--join-stops 5`: join two drives split by a stop under 5 minutes (gas station, drive-through).
- `--names places.csv`: name clients and offices so From/To read "Acme client office" instead of coordinates.
- `--rate 0.50`: an employer's reimbursement rate instead of the IRS rate. `--rate-type medical` or `charity` for those rates.
- `--unit km`: kilometres (rates are converted per km).

## Accuracy

Distances are Google's own route distances from Timeline. Timeline sometimes misreads a bus or a ride as driving, or splits one drive in two; check the rows and delete what isn't yours. Rows whose distance was estimated say so in Notes.
