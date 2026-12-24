# LeaveBy — ¿A qué hora salgo? (TransMilenio troncal y SITP zonal)

[![La historia del proyecto: qué es, cómo funciona y a qué se llegó](docs/historia.png)](https://johangb.github.io/proyectos/leaveby.html)

**"Si tengo que llegar a X a tal hora, ¿a qué hora salgo y por dónde me voy?"** La respuesta que busca
el proyecto es probabilística: "sal a las 6:41; llegas antes de las 7:30 en 9 de cada 10 días como hoy".

> **Estado (22-dic-2026): primera respuesta con margen medido en buses reales (fase 1); validaciones
> TuLlave con proceso diario e histórico 2020–2026 publicado. Todavía no da una probabilidad de llegar a tiempo.**
> Hay enrutador y una página local que responde entre cualquier par de estaciones; faltan los modelos. El grabador del GTFS Realtime
> está detenido hasta tener máquina en la nube. No es un servicio oficial ni reemplaza a
> TransMiApp ni los avisos de TRANSMILENIO S.A. English: [README.en.md](README.en.md).

## Qué hay hoy

| Pieza | Comando | Detalle |
|---|---|---|
| Todo lo de la fase 1: margen, respuestas y página | `python -m salgo` | Escribe `data/procesado/salgo.html`; necesita el GTFS convertido y días grabados |
| Respuesta entre dos paradas, con alimentadores y zonales | `python -m salgo.respuesta --origen 5105 --destino 56483 --llegar 07:30` | Los códigos son los `stop_id` del GTFS; usa el margen ya medido |
| Grabador del Realtime (cada 30 s) | `python -m salgo.grabador` | Cobertura: `--cobertura`, `--estado`. Tarea programada: `scripts/registrar_tarea.ps1` |
| Descarga de fuentes con SHA-256 | `python -m salgo.ingesta.descargar` | Fuentes en `config/fuentes.yaml`; huellas en `data/manifest.json` |
| GTFS a parquet por versión | `python -m salgo.gtfs data/raw/gtfs/gtfs_actual.zip` | La versión es el SHA-256 del zip |
| Perfil de viabilidad | `python -m salgo.fase0` | Cifras de [`docs/fase0_datos.md`](docs/fase0_datos.md) |
| Validaciones diarias a agregados | `python -m salgo.validaciones diario` | Corre en GitHub Actions ([flujo](.github/workflows/validaciones_diarias.yml)); privacidad: `python -m salgo.validaciones verificar` |
| Histórico de validaciones | [`cuadernos/historico_validaciones.ipynb`](cuadernos/historico_validaciones.ipynb) | [Dataset en Kaggle](https://www.kaggle.com/datasets/johanegarciabautista/leaveby-validaciones-historico), 2020–2026 ([guía](docs/historico_kaggle.md)) |
| Pruebas (sin internet) | `python -m pytest -q` | El número de pruebas está en [`docs/estado.md`](docs/estado.md) |

## Hallazgos de la fase 0

- **Realtime:** unos 5.000 vehículos, con parada en el 98,8 % de las posiciones. Los `trip_id` troncales
  no cruzan con el GTFS: los tiempos se reconstruyen por ruta y parada.
- **Validaciones TuLlave:** estuvieron bloqueadas (403) desde el 19-nov-2026. Tras un derecho de
  petición, TRANSMILENIO respondió (oficio 2026-EE-44599) que siguen publicadas en
  validaciones.datosabiertos.transmilenio.gov.co. Esquema real en
  [`docs/validaciones_datos.md`](docs/validaciones_datos.md).
- **Salidas troncales:** disponibles de may-2020 a nov-2024; su lectura cuadra al 100 % con el total
  del archivo.
- **GTFS:** 169 versiones archivadas desde 2020. Entre dos versiones solo se conserva el 27 % de los
  `trip_id`.

## Datos de validaciones

- **Fuente:** TRANSMILENIO S.A., *Validaciones Diarias SITP*,
  https://validaciones.datosabiertos.transmilenio.gov.co/validaciones_diarias.html (troncal, zonal,
  dual y cable; un archivo por día).
- **Licencia de la fuente:** CC-BY 4.0. Atribución: *"Fuente: TRANSMILENIO S.A., Validaciones Diarias
  SITP (datos abiertos, CC-BY 4.0). Agregado y suprimido por LeaveBy."* Quien reutilice lo publicado
  aquí debe conservar esa cita. TRANSMILENIO S.A. no participa en el proyecto ni lo respalda.
- **Qué se publica** (`data/publicado/validaciones/AAAA/MM/`): solo **conteos agregados** por fecha,
  componente, estación o parada, acceso (troncal) y franja de 15 minutos en hora de Bogotá, con un
  total y desgloses por tipo de tarifa y por perfil de usuario. Cada archivo lleva al lado un
  manifiesto JSON con la URL de origen, el SHA-256 del archivo crudo, las filas leídas y descartadas, y
  las celdas suprimidas.
- **Regla de supresión:** ninguna celda publicada tiene menos de **10 validaciones**. Si tiene menos,
  queda vacía y marcada (`suprimida = true`). Dentro de cada desglose también se suprimen las celdas
  que permitirían despejar una suprimida restando del total, y las categorías suprimidas se juntan en
  una sola fila; si el total de una celda está suprimido, no se publica ningún desglose de ella.
- **Qué no se publica, nunca:** filas individuales, el número de tarjeta (aunque venga como hash
  SHA-256), el identificador del validador (`Dispositivo`), el del vehículo (`ID_Vehiculo`), los
  saldos ni la fecha de liquidación (`Fecha_Clearing`). Esas columnas ni siquiera se cargan al leer.
  El archivo crudo se borra en el mismo trabajo que lo procesa y no se guarda en ningún lado.
- Los manifiestos tampoco publican un total que, restándole las celdas publicadas, permita acotar
  celdas suprimidas (D-024): esos totales quedan en `null`.
- El histórico (1-ene-2020 a 18-dic-2026) se publica aparte, no en este repositorio:
  [dataset en Kaggle](https://www.kaggle.com/datasets/johanegarciabautista/leaveby-validaciones-historico).
  Trae `calidad_dias.csv`, que marca los días sin datos o incompletos en la fuente.
- Una prueba (`tests/test_validaciones.py`) recorre todo lo publicado y falla si aparece una columna
  prohibida o una celda no suprimida con menos de 10. El flujo diario no publica si esa prueba falla.

## Instalación

```
python -m venv .venv
.venv\Scripts\activate          (Windows)  |  source .venv/bin/activate  (macOS/Linux)
pip install -e .[dev]
```

`data/raw/`, `data/rt/` y `data/procesado/` no se versionan; los manifiestos sí. `data/publicado/`
sí se versiona: solo agregados que pasan la prueba de privacidad. El repositorio se
llama **LeaveBy**; el paquete de Python, **`salgo`**.

## Fuentes

Fuente: TRANSMILENIO S.A: www.transmilenio.gov.co · Validaciones Diarias SITP (CC-BY 4.0) · Datos
Abiertos Bogotá · Datos meteorológicos:
Open-Meteo.com (CC BY 4.0). Licencias y citas en [`docs/fuentes.md`](docs/fuentes.md).

Código con licencia MIT ([`LICENSE`](LICENSE)); los datos derivados conservan la licencia de su fuente.

Proyecto personal de Johan García. TRANSMILENIO S.A. no participa ni lo respalda.
