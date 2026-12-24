# LeaveBy — when should I leave? TransMilenio BRT and SITP buses (Bogotá)

[![The story of the project: what it is, how it works and where it got to](docs/historia.en.png)](https://johangb.github.io/en/projects/leaveby.html)

**"If I need to be at X by a given time, when should I leave and which way should I go?"** The
answer the project aims for is probabilistic: "leave at 6:41; you arrive before 7:30 on 9 out of 10
days like today".

> **Status (22 Dec 2026): first answer with a margin measured on real buses (phase 1); smart-card
> validations processed daily and the 2020–2026 history published. No on-time probability yet.**
> There is a router and a local page that answers for any pair of stations; the models are missing. Not an official service. Spanish:
> [README.md](README.md).

## What exists today

| Piece | Command |
|---|---|
| All of phase 1: margin, answers and page (`data/procesado/salgo.html`) | `python -m salgo` |
| Realtime recorder (every 30 s) | `python -m salgo.grabador` (`--cobertura`, `--estado`) |
| Source download with SHA-256 manifest | `python -m salgo.ingesta.descargar` |
| GTFS to parquet, one folder per version | `python -m salgo.gtfs <zip>` |
| Data feasibility profile | `python -m salgo.fase0` |
| Daily validations to aggregates (GitHub Actions) | `python -m salgo.validaciones diario` |
| Tests (offline) | `python -m pytest -q` |

## Phase 0 findings

- **Realtime:** about 5,000 vehicles, with a stop id in 98.8% of positions. BRT `trip_id`s do not
  match the static GTFS, so travel times will be rebuilt from route and stop.
- **Smart-card validations:** blocked (HTTP 403) from 19 Nov 2026; after a formal information request,
  TRANSMILENIO confirmed (letter 2026-EE-44599) they are published at
  validaciones.datosabiertos.transmilenio.gov.co (CC-BY 4.0). Only aggregated counts are published
  here, with every cell under 10 validations suppressed; card numbers, device and vehicle ids,
  balances and clearing dates are never loaded or published. The 2020–2026 history is a
  [Kaggle dataset](https://www.kaggle.com/datasets/johanegarciabautista/leaveby-validaciones-historico). Details in the Spanish README.
- **BRT exits:** available from May 2020 to Nov 2024; the parsed data matches the file's own totals
  in 100% of rows.
- **Static GTFS:** 169 archived versions since 2020. Only 27% of `trip_id`s survive between two
  versions.

Details (in Spanish): [`docs/fase0_datos.md`](docs/fase0_datos.md).
Source: TRANSMILENIO S.A: www.transmilenio.gov.co · Weather: Open-Meteo.com (CC BY 4.0).
