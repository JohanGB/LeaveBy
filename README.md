# LeaveBy — ¿A qué hora salgo? (TransMilenio troncal y SITP zonal)

**"Si tengo que llegar a X a tal hora, ¿a qué hora salgo y por dónde me voy?"** La respuesta que busca
el proyecto es probabilística: "sal a las 6:41; llegas antes de las 7:30 en 9 de cada 10 días como hoy".

> **Estado: fase 0 (23-nov-2026).** Se revisaron las fuentes y el grabador del GTFS Realtime está
> encendido. Todavía no hay enrutador, modelos ni página. No es un servicio oficial ni reemplaza a
> TransMiApp ni los avisos de TRANSMILENIO S.A. English: [README.en.md](README.en.md).

## Qué hay hoy

| Pieza | Comando | Detalle |
|---|---|---|
| Grabador del Realtime (cada 30 s) | `python -m salgo.grabador` | Cobertura: `--cobertura`, `--estado`. Tarea programada: `scripts/registrar_tarea.ps1` |
| Descarga de fuentes con SHA-256 | `python -m salgo.ingesta.descargar` | Fuentes en `config/fuentes.yaml`; huellas en `data/manifest.json` |
| GTFS a parquet por versión | `python -m salgo.gtfs data/raw/gtfs/gtfs_actual.zip` | La versión es el SHA-256 del zip |
| Perfil de viabilidad | `python -m salgo.fase0` | Cifras de [`docs/fase0_datos.md`](docs/fase0_datos.md) |
| Pruebas (sin internet) | `python -m pytest -q` | 25 pruebas |

## Hallazgos de la fase 0

- **Realtime:** unos 5.000 vehículos, con parada en el 98,8 % de las posiciones. Los `trip_id` troncales
  no cruzan con el GTFS: los tiempos se reconstruyen por ruta y parada.
- **Validaciones TuLlave:** bloqueadas (403, también con sesión de Google) al menos desde el 19-nov-2026.
  Petición formal a TRANSMILENIO redactada (`docs/peticion_validaciones.md`), pendiente de envío.
- **Salidas troncales:** disponibles de may-2020 a nov-2024; su lectura cuadra al 100 % con el total
  del archivo.
- **GTFS:** 169 versiones archivadas desde 2020. Entre dos versiones solo se conserva el 27 % de los
  `trip_id`.

## Instalación

```
python -m venv .venv
.venv\Scripts\activate          (Windows)  |  source .venv/bin/activate  (macOS/Linux)
pip install -e .[dev]
```

`data/raw/`, `data/rt/` y `data/procesado/` no se versionan; los manifiestos sí. El repositorio se
llama **LeaveBy**; el paquete de Python, **`salgo`**.

## Fuentes

Fuente: TRANSMILENIO S.A: www.transmilenio.gov.co · Datos Abiertos Bogotá · Datos meteorológicos:
Open-Meteo.com (CC BY 4.0). Licencias y citas en [`docs/fuentes.md`](docs/fuentes.md).

Proyecto personal de Johan García. TRANSMILENIO S.A. no participa ni lo respalda.
