# LeaveBy — when should I leave? TransMilenio BRT and SITP buses (Bogotá)

**"If I need to be at X by a given time, when should I leave and which way should I go?"** The
answer the project aims for is probabilistic: "leave at 6:41; you arrive before 7:30 on 9 out of 10
days like today".

> **Status: phase 0 (23 Nov 2026).** The data sources have been reviewed and the GTFS Realtime
> recorder is running. There is no router, model or web page yet. Not an official service. Spanish:
> [README.md](README.md).

## What exists today

| Piece | Command |
|---|---|
| Realtime recorder (every 30 s) | `python -m salgo.grabador` (`--cobertura`, `--estado`) |
| Source download with SHA-256 manifest | `python -m salgo.ingesta.descargar` |
| GTFS to parquet, one folder per version | `python -m salgo.gtfs <zip>` |
| Data feasibility profile | `python -m salgo.fase0` |
| Tests (offline) | `python -m pytest -q` (25 tests) |

## Phase 0 findings

- **Realtime:** about 5,000 vehicles, with a stop id in 98.8% of positions. BRT `trip_id`s do not
  match the static GTFS, so travel times will be rebuilt from route and stop.
- **Smart-card validations:** blocked to anonymous download (HTTP 403) since at least 19 Nov 2026.
- **BRT exits:** available from May 2020 to Nov 2024; the parsed data matches the file's own totals
  in 100% of rows.
- **Static GTFS:** 169 archived versions since 2020. Only 27% of `trip_id`s survive between two
  versions.

Details (in Spanish): [`docs/fase0_datos.md`](docs/fase0_datos.md).
Source: TRANSMILENIO S.A: www.transmilenio.gov.co · Weather: Open-Meteo.com (CC BY 4.0).
