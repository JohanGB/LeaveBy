# Fase 0: viabilidad de datos

**Proyecto:** ¿A qué hora salgo? (TransMilenio troncal + SITP zonal)
**Fecha:** 23 de noviembre de 2026
**Alcance:** qué datos públicos y gratuitos existen, cómo son por dentro y si alcanzan para las tres
preguntas del proyecto. Sin modelos.

Todas las cifras de este documento salen de `python -m salgo.fase0` (archivo
`data/procesado/fase0/perfil.json`) o del manifiesto de la grabación (`data/manifest_rt.json`). Cada
archivo leído está en `data/manifest.json` con URL, fecha de descarga y SHA-256.

## 0. Etiquetas

| Etiqueta | Significado |
|---|---|
| **[ARCHIVO]** | Comprobado abriendo el archivo descargado. |
| **[PÁGINA]** | Leído en una página oficial en esta sesión (la cita está en `docs/fuentes.md`). |
| **[BLOQUEADO]** | La fuente existe pero no se pudo descargar desde este equipo. |
| **[SIN CONFIRMAR]** | Inferencia o dato de terceros sin comprobar. |

A diferencia de mercado-al-dia, aquí **sí hubo acceso a internet**: casi todo llega a [ARCHIVO].

---

## 1. Resumen ejecutivo

1. **El grabador del GTFS Realtime está encendido desde el 23-nov-2026 a las 13:18** (hora de Bogotá).
   El feed no tiene historia: cada día sin grabar se pierde. Lee cada 30 s; las 8 semanas que piden los
   bloques 2-B y 2-C se cumplen, sin huecos, hacia el **18-ene-2027**.
2. **El Realtime sirve para tiempos de viaje y esperas, con una condición.** Trae ~5.000 vehículos de
   troncal, alimentación, dual y zonal, con `stop_id` y `current_stop_sequence` en el 98,8 % de las
   posiciones. Cada vehículo se actualiza cada 43 s (mediana). Pero **los `trip_id` del Realtime no
   coinciden con los del GTFS estático en la troncal (solo el 22,6 %)**. Por eso los tiempos se
   reconstruyen por ruta + parada + hora, no por viaje.
3. **Las validaciones (TuLlave) están BLOQUEADAS.** El bucket `validaciones_tmsa` responde 403 a todo
   acceso anónimo: página, listado y cada zip diario. Así ocurre al menos desde el 19-nov-2026 (un
   proyecto de terceros falla en todas sus corridas desde ese día). Esto frena la pregunta "¿qué tan
   llena estará mi estación?" y la minería 2-D **hasta que el autor consiga los archivos** (sección 9).
4. **El consolidado de salidas troncales sí está, pero solo de may-2020 a nov-2024.** Su lectura cuadra
   con el "Total general" del archivo en el 100 % de las filas. Los códigos de estación cruzan con el
   GTFS en 142 de 151–152.
5. **El GTFS estático tiene archivo histórico:** el portal ArcGIS enlaza 169 versiones, del 24-ene-2020
   al 27-oct-2026, en un bucket público. Eso permite saber qué red existía en cada fecha.
6. **Lluvia:** Open-Meteo guarda los pronósticos tal como se emitieron 1, 2 y 7 días antes. Es justo lo
   que exige la regla de exógenas. Ojo: su serie "archivo" por defecto es idéntica al pronóstico del día
   0; para el oráculo hay que pedir ERA5 de forma explícita.

**Veredicto por pregunta** (detalle en la sección 8):

| Pregunta | Veredicto |
|---|---|
| ¿A qué hora salgo y por dónde? | **Viable con condiciones**: horario ya; probabilidad calibrada cuando haya ≥ 8 semanas grabadas |
| ¿Qué tan llena estará mi estación? | **Viable con condiciones, hoy bloqueada**: depende de recuperar el acceso a las validaciones |
| ¿Cuál ruta es más confiable? | **Viable con condiciones**: sale de la grabación; necesita semanas de datos |

---

## 2. GTFS Realtime

### 2.1 Qué hay [ARCHIVO]

| Archivo | URL | Tamaño por lectura | ¿Se graba? |
|---|---|---|---|
| Posiciones | https://gtfs.transmilenio.gov.co/positions.pb | ~590 KB, ~5.050 entidades | **Sí**, cada 30 s |
| Alertas | https://gtfs.transmilenio.gov.co/alerts.pb | ~79 KB, ~325 alertas | **Sí**, cada 5 min, solo si cambian |
| Actualizaciones de viaje | https://gtfs.transmilenio.gov.co/tripupdates.pb | **~8 MB**, ~78.700 entidades | **No** (ver abajo) |

- Formato: protobuf GTFS-Realtime 2.0, `incrementality = FULL_DATASET`.
- La página https://gtfs.transmilenio.gov.co/ publica un `manifest.json` que dice "Cada 26 segundos".
  En la práctica el contenido cambió cada 30 a 90 s: varias lecturas seguidas trajeron el mismo archivo.
- El `manifest.json` no es fiable para saber si el feed está vivo: estaba fechado a las 04:19 mientras
  el feed respondía al día con su encabezado. El grabador mide la frescura con el `timestamp` del
  encabezado de cada lectura.
- La página trae un aviso de "mantenimiento" que se muestra por JavaScript. Al cargarla sin ejecutar el
  script aparece en el HTML aunque el feed esté funcionando: no indica una caída.
- Cabeceras del servidor: no hay `Last-Modified` ni CORS (`Cross-Origin-Resource-Policy: same-origin`).
  Esto confirma que el modo en vivo del navegador necesita un proxy local (fase 3).

### 2.2 Campos de una posición [ARCHIVO]

En una lectura de 5.084 posiciones (23-nov-2026, 13:00):
- Presentes en el 100 %: `trip.trip_id`, `trip.route_id`, `trip.start_date`, `trip.schedule_relationship`,
  `position.latitude/longitude`, `timestamp`, `stop_id`, `vehicle.id`, `vehicle.label` y
  `vehicle.license_plate`.
- `trip.start_time` en 5.072 posiciones y `current_stop_sequence` en 5.025.
- **No vienen** `bearing`, `speed`, `current_status`, `occupancy_status` ni `congestion_level`. Así lo
  anunciaba el prompt.
- Coordenadas en `float` de 32 bits: se guardan en float32 sin perder precisión.

**Atraso de las posiciones:** el reloj del vehículo va 54 s detrás del encabezado (mediana); p90 68 s.
De 5.084 posiciones, 47 tenían más de 5 min de atraso y 12 más de un día (la peor, 81 días): son las
"fantasmas" que anunciaba el prompt. El grabador las descarta y cuenta cuántas descartó en cada lectura.

**tripupdates.pb no se graba.** Pesa unos 8 MB (≈23 GB/día a 30 s) y solo trae un `delay` por viaje,
sin `stop_time_update`. El primer viaje leído traía un `delay` de 13.634 s (3,8 h), un valor poco
creíble. Si hace falta, se puede tomar una muestra horaria más adelante (decisión D-006).

### 2.3 Cruce con el GTFS estático [ARCHIVO]

Con 70.000 posiciones de 5.594 vehículos (23-nov, 13:19–13:29) contra el GTFS vigente `42bb5cbc8efb`:

| Cruce | % de posiciones |
|---|---|
| `route_id` existe en `routes.txt` | **100 %** |
| `stop_id` existe en `stops.txt` | **98,8 %** |
| Trae `current_stop_sequence` | 98,8 % |
| `trip_id` existe en `trips.txt` | **59,3 %** |

`trip_id` por componente:

| Componente (agency_id) | Posiciones | Vehículos | `trip_id` en el GTFS |
|---|---|---|---|
| Troncal (1) | 9.310 | 741 | **22,6 %** |
| Alimentadores (2) | 3.330 | 307 | 98,8 % |
| Zonal urbano (3) | 55.845 | 4.405 | 62,7 % |
| Zonal complementario (4) | 100 | 8 | 56,0 % |
| Zonal especial (5) | 32 | 4 | 100 % |
| Dual (6) | 1.383 | 129 | 75,2 % |

Contra la versión del 27-oct-2026, el cruce de `trip_id` cae a casi 0 en la troncal y en el dual.

**Lectura:** el Realtime numera los viajes con la programación del día (p. ej. `TC6390012.5.12957`). El
GTFS publica una plantilla (`TC5340001.2.12957`, misma ruta). **Ruta y parada sí son estables**, y la
parada actual viene en el 98,8 % de las posiciones. Basta para la fase 2-B: se reconstruyen tiempos por
tramo entre paradas consecutivas de una misma ruta y vehículo, y la frecuencia real por ruta y franja.
No se puede leer el retraso frente al horario viaje por viaje. Se compara contra el horario de la ruta
(cuántas salidas por hora debía haber y cuántas hubo).

**Cadencia por vehículo:** 30 s (p10), 43 s (p50) y 60 s (p90) entre posiciones nuevas del mismo
vehículo.

### 2.4 Grabador (en marcha)

- Comando: `python -m salgo.grabador` (`src/salgo/grabador.py`, configuración `config/realtime.yaml`).
  Corre como proceso aparte (`pythonw`), fuera de la sesión de IA.
- Guarda: hora de lectura, hora del vehículo, vehículo, etiqueta, ruta, viaje, inicio y fecha del viaje,
  relación con el horario, lat/lon, parada y secuencia. No guarda la placa: no hace falta.
- Descarta las posiciones con más de 5 min de atraso, las del futuro y las que repiten la hora de un
  vehículo ya guardado.
- **Registro de lecturas:** guarda cada intento, también los fallidos, con estado `ok`, `congelado`,
  `error_http`, `error_red` o `error_formato`. Una caída queda como "sin dato" (conteos nulos), nunca
  como cero buses.
- **Cobertura por minuto,** en tres clases: `con_dato`, `feed_caido` (hubo lecturas pero ninguna buena)
  y `sin_lectura` (equipo apagado o grabador detenido). Se reporta para 24 h y para la franja de
  servicio 04–24, además de hora por hora. Ver `python -m salgo.grabador --cobertura` y `--estado`.
- **Sellado diario:** al cambiar el día, las partes de 5 min se consolidan en
  `data/rt/posiciones/AAAA-MM-DD.parquet` (zstd 9, ordenado por ruta y vehículo). El SHA-256, las filas
  y la cobertura quedan en `data/manifest_rt.json`, que sí se versiona. Un día sellado no se reescribe.
- **Un solo grabador a la vez** (candado de archivo): la tarea programada puede relanzarlo sin duplicar.
- 25 pruebas automáticas en total; las del grabador cubren atraso, fantasmas, repetidas, HTML en lugar
  de protobuf, HTTP 500, feed congelado, cruce de medianoche, sellado, recuperación tras caída,
  cobertura y candado.

**Volumen medido (primeros 10 min):** 70.000 filas, 15,6 B/fila en las partes (zstd 3). Son unas
400.000 filas por hora en hora pico de un día hábil. Con 18–20 h de servicio se estiman **5 a 7
millones de filas y unos 60–110 MB por día**: entre 3,5 y 6 GB en 8 semanas. El primer día sellado (24-nov) dará la
cifra real. **Riesgo:** el disco C: tiene unos 22 GB libres.

**Muestra de 48 h:** se completa el 25-nov-2026 a las 13:18 si el equipo sigue encendido. Su cobertura
real queda en `python -m salgo.grabador --estado`. Hoy solo hay minutos de muestra.

---

## 3. GTFS estático

### 3.1 Versión vigente [ARCHIVO]

`data/raw/gtfs/gtfs_actual.zip`: 117,9 MB, descargado el 23-nov-2026. SHA-256 `42bb5cbc8efb…`, que
es la "versión" `42bb5cbc8efb` del proyecto.

| Tabla | Filas |
|---|---|
| agency | 7 |
| routes | 1.063 |
| trips | 177.662 |
| stop_times | 9.137.123 (559 MB sin comprimir) |
| stops | 8.334 (160 estaciones `location_type=1` y 8.174 paradas; 754 tienen estación padre) |
| shapes | 958.517 |
| calendar / calendar_dates | 7 / 133 |
| frequencies | 14 (solo TransMiCable) |
| fare_attributes | 1 |
| transfers.txt | **no existe** |

- **`feed_version` vale "1"** y `feed_start_date`–`feed_end_date` van de 20260101 a 20261231. No sirven
  para distinguir versiones: el proyecto usa el SHA-256 del zip.
- Agencias: Troncal (114 rutas), Alimentadores (152), Dual (31), Zonal urbano (754), Zonal
  complementario (7), Zonal especial (4) y TransMiCable (1).
- Viajes programados el martes 24-nov-2026 (servicios 1, 3, 5 y 7): 17.895 troncales, 11.956
  alimentadores, 44.699 zonales urbanos y 2.029 duales.
- `stop_times`: ninguna hora vacía; hay horas de más de 24 h (p. ej. 25:02), según la norma GTFS.
- **Tarifa:** `price=3550 COP`, `transfer_duration=7500 s` (125 min). Coincide con la página oficial
  (`config/reglas/tarifa.yaml`).
- Los festivos están en `calendar_dates` (p. ej. el 12-ene y el 23-mar de 2026 con servicio de domingo).
- Sin `transfers.txt`: los trasbordos a pie se construyen en la fase 1 (paradas a menos de 300 m).

### 3.2 Estaciones de prueba [ARCHIVO]

Día de referencia: martes 24-nov-2026.

| Estación | stop_id | Andenes hijos | Salidas programadas | Rutas | Primera / última |
|---|---|---|---|---|---|
| Portal 80 | 4000 | 10 | 7.626 | 23 (troncales, alimentadores y duales) | 03:58 / 25:02 |
| Las Aguas – Centro Colombo Americano | 14005 | 2 | 620 | B70, F23, J23, J70 | 04:45 / 23:40 |
| Pradera – Plaza Central | 5105 | 4 | 2.087 | 5, F23, F51, F63, FZ63, J23, M51, Z63 | 04:08 / 24:20 |

- Pradera tiene en el GTFS los dos sentidos y las rutas del vagón 1 (F23, F51, M51 y J23). Coincide con
  la reapertura completa del 10-ene-2026 (`config/reglas/cierres.yaml`).
- **Trasbordo troncal ↔ zonal:** junto a Pradera hay paraderos zonales "Estación Pradera" (56144 y
  56145) que no tienen estación padre. El enlace se construirá por distancia en la fase 1.
- Av. 39 aparece como estación temporal: sus andenes llevan el sufijo "-T" (obras del metro).

### 3.3 Las versiones cambian [ARCHIVO]

Versión del 27-oct-2026 frente a la vigente:

| Identificador | Comunes | Jaccard |
|---|---|---|
| `stop_id` | 8.278 de 8.308 / 8.334 | **0,99** |
| `route_id` (y `shape_id`) | 902 de 1.060 / 1.063 | 0,74 |
| `trip_id` | 75.187 de ~177.700 | **0,27** |

Además, 3 paradas comunes cambiaron de coordenada y 8 de nombre.

**Consecuencia:** la historia se ancla en las paradas (estables) y las rutas (se renuevan una de cada
cuatro en un mes). Nunca se ancla en los viajes. Cada modelo guarda la versión del GTFS con que se
entrenó.

### 3.4 Archivo histórico [PÁGINA + ARCHIVO]

El portal ArcGIS (https://datosabiertos-transmilenio.hub.arcgis.com, API de búsqueda) lista **169
versiones** "GTFS Estáticos AAAA-MM-DD", del 24-ene-2020 al 27-oct-2026. Por año: 15 en 2020, 17 en
2021, 22 en 2022, 45 en 2023, 31 en 2024, 24 en 2025 y 15 en 2026. Están en el bucket público
`storage.googleapis.com/gtfs-estaticos/`.

- Las 14 primeras de 2020 están enlazadas como `storage.cloud.google.com`, que pide sesión (302). La
  misma ruta en `storage.googleapis.com` responde 200.
- Se probaron tres: `GTFS_20261027.zip` (119 MB), `GTFS-2025-01-08.zip` (64 MB) y `GTFS-2020-01-24.zip`
  (0,5 MB; probablemente sin el zonal, **[SIN CONFIRMAR]**).
- El nombre cambia de `GTFS-AAAA-MM-DD.zip` a `GTFS_AAAAMMDD.zip` en 2026.
- Hay huecos: por ejemplo, ninguna versión entre el 5-dic-2025 y el 18-mar-2026.
- En esta fase solo se descargó la del 27-oct-2026.

---

## 4. Salidas troncales por franja [ARCHIVO]

- Conjunto: "Consolidado de salidas sistema troncal por franja horaria". Hay 56 recursos CSV mensuales
  en Datos Abiertos Bogotá; el último es nov-2024. El recurso "Noviembre 2023" apunta al bucket
  bloqueado. **Licencia: CC BY 4.0** (`license_id` de la API CKAN).
- Muestras: oct-2024 y nov-2024, de unos 11 MB cada una.
- Formato: Windows-1252, separador `;`, **ancho**. Cada fila es línea (zona) × estación × acceso × mes ×
  franja, con una columna por día ("DÍA 01"…"DÍA 31") y un "Total general".
  - Los miles vienen con punto ("1.055" = 1055).
  - "X" marca los días que no existen (31-nov).
  - Al final hay filas vacías.
  - Franjas de 15 min, salvo de 01:00 a 03:00, que son horarias.
- **Comprobación de la lectura:** la suma de los días de cada fila coincide con su "Total general" en
  las 50.322 filas de octubre y las 50.501 de noviembre (0 diferencias).
- Volumen: 60,8 millones de salidas en oct-2024 y 58,1 millones en nov-2024. En la mediana de los días,
  2,23 y 2,28 millones diarios. 151–152 estaciones y 422 accesos.
- **Códigos:** "(04000)" corresponde al `stop_id` "4000" del GTFS. Cruzan 142 estaciones. No cruzan
  40000–40004, 50003, 50008, 57503, 9000 y 9005 (probablemente TransMiCable y estaciones de cabecera o
  de otra numeración; se revisa en la fase 2-D).
- Estaciones de prueba (nov-2024):

| Estación | Nombre en salidas | Accesos | Salidas en el mes |
|---|---|---|---|
| Portal 80 | "Cabecera Calle 80" | 17 | 1.696.856 |
| Las Aguas | "Las Aguas – Centro Colombo Americano" | 3 | 378.208 |
| Pradera | "Pradera – Plaza Central" | 2 | 458.808 |

- **Límite:** termina en nov-2024. Sirve para validar el destino inferido en las ventanas de 2020–2024,
  siempre que existan validaciones del mismo periodo. No informa sobre 2025–2026.

---

## 5. Validaciones TuLlave [DESBLOQUEADO 18-dic-2026; antes BLOQUEADO]

> **Desbloqueado el 18-dic-2026.** TRANSMILENIO S.A. respondió la petición 2026-ER-71616 con el oficio
> 2026-EE-44599: los conjuntos siguen publicados en
> https://validaciones.datosabiertos.transmilenio.gov.co/validaciones_diarias.html. Ese día se
> comprobó el acceso sin usuario ni clave a los cuatro componentes (troncal, zonal, dual y cable), con
> licencia **CC-BY 4.0** indicada en cada página. Enlaces y patrón de archivos en
> `config/fuentes.yaml` (sección `validaciones`); esquema real en `docs/validaciones_datos.md`; proceso
> en D-023. Lo que sigue es el registro de la fase 0, cuando todo respondía 403.

| Prueba (23-nov-2026) | Resultado |
|---|---|
| https://storage.googleapis.com/validaciones_tmsa/validaciones_diarias.html (enlace del portal) | **403** AccessDenied |
| Índices `ValidacionTroncal.html`, `ValidacionZonal.html`, `ValidacionDual.html` | 403 |
| Zips diarios `ValidacionTroncal/validacionTroncalAAAAMMDD.zip` (patrón de un proyecto de terceros), 6 fechas × 3 componentes, de nov-2024 a nov-2026 | 403 en los 18 |
| API de listado del bucket (`storage/v1/b/validaciones_tmsa/o`) | 401 |
| Ítem "Validaciones SITP" del portal ArcGIS | Enlaza `https://console.cloud.google.com/storage/browser/validaciones_tmsa`, que pide iniciar sesión en Google |

- El proyecto de terceros `dashboard-transmilenio`, creado el 19-nov-2026, falla en sus 10 corridas
  automáticas hasta hoy. El bloqueo es al menos de esa fecha. **[SIN CONFIRMAR]** si es definitivo,
  un cambio de permisos o una migración.
- **Licencia:** el portal (API CKAN) dice **CC BY 4.0** para "Validaciones Diarias SITP" y **CC BY-SA
  4.0** para "Validaciones mensuales del SITP por franja horaria" y "Salidas diarias del sistema
  troncal". Lo que cita un tercero (CC BY-SA) puede venir de confundir ambos conjuntos. **No se pudo
  leer el archivo**, así que esquema, nulos, volumen y tarjeta cifrada quedan **[SIN CONFIRMAR]**.
- Lo que se sabe de terceros [SIN CONFIRMAR]: una fila por validación, columnas como `Valor`,
  `Fecha_Clearing` y `Fecha_Transaccion` y número de tarjeta cifrado. La prensa cita unos 4,2 millones
  de validaciones en un día hábil.
- **Volumen estimado** [SIN CONFIRMAR]: 4,2 millones de filas al día a ~100–150 B por fila en CSV dan
  unos 400–600 MB diarios sin comprimir. 18 meses comprimidos podrían ocupar 20–50 GB y **no caben** en
  los 22 GB libres. Plan: procesar cada zip en streaming (duckdb/polars) a agregados en parquet y
  conservar el zip crudo solo de una muestra (decisión D-009, para confirmar con los datos reales).

---

## 6. Capas del portal ArcGIS [ARCHIVO]

- Estaciones troncales (FeatureServer/2): 152 estaciones con código (`num_est`, p. ej. "04108"), número
  de vagones, accesos, capacidad y coordenadas.
- **Cruce con el GTFS por código:** 147 de 152. La distancia ArcGIS–GTFS es de 17 m en la mediana, 62 m
  en el p90 y 423 m como máximo. No cruzan Portal Usme (09000), Danubio (9005), Tibanica, Los Laureles
  e Islandia, que en el GTFS tienen otra numeración.
- Licencia (texto del ítem): "Se autoriza el uso, aprovechamiento y construcción de análisis con la
  información contenida, siempre y cuando se haga la siguiente cita textual: 'Fuente: TRANSMILENIO S.A:
  www.transmilenio.gov.co'".
- También hay rutas troncales y zonales, paraderos zonales, trazados y zonas ZAT/SITP (no descargados).
  El GTFS ya trae paraderos y trazados.

---

## 7. Lluvia [ARCHIVO]

Muestras de nov-2024 en un punto (4,61; −74,08; Open-Meteo lo ajusta a 4,605; −74,053; 2.586 m):

| Serie | Total del mes | Horas con > 0,1 mm |
|---|---|---|
| Archivo, `best_match` (por defecto) | 148,6 mm | 154 |
| Archivo, ERA5 explícito | 258,4 mm | 288 |
| Pronóstico del día 0 (previous runs) | 148,6 mm | 154 |
| Pronóstico emitido 1 día antes | 244,2 mm | 170 |
| Pronóstico emitido 2 días antes | 277,9 mm | 189 |
| Pronóstico emitido 7 días antes | 94,6 mm | 235 |

- **El `best_match` del archivo es idéntico, hora por hora (720 de 720), al pronóstico del día 0.** No
  es una observación independiente. Para el "oráculo" se usa ERA5 explícito (0,25°, grueso para
  Bogotá) o, mejor, una estación del IDEAM (fase 2; no buscada aún).
- La API "Previous Runs" da la lluvia **como se pronosticaba 1, 2… 7 días antes**. Es la versión que
  exige la regla de exógenas. En mayo de 2024 el pronóstico a 1 día sumó 14 mm frente a 120 mm del día
  0: hay mucha diferencia entre horizontes, y se medirá en la fase 2-A.
- Licencia: Open-Meteo, CC BY 4.0; gratis para uso no comercial.

---

## 8. Viabilidad por pregunta

### 8.1 "¿A qué hora salgo y por dónde me voy?" — VIABLE CON CONDICIONES

| Pieza | Estado |
|---|---|
| Enrutador sobre el horario (fase 1) | Viable ya: GTFS completo, horas sin huecos, estaciones de prueba con servicio |
| Trasbordo troncal ↔ zonal | Viable: paraderos zonales cerca de las estaciones; enlace por distancia (no hay transfers.txt) |
| Tiempos reales y espera (2-B) | Viable con condiciones: ruta + parada + secuencia en el 98,8 %; cadencia de 43 s; **sin `trip_id` utilizable en la troncal** |
| Probabilidad calibrada (2-C) | Necesita **≥ 8 semanas grabadas**: no antes del ~18-ene-2027. La "repetición" (tomar el primer bus real) es posible con las posiciones |
| Red que cambia | Viable: versiones del GTFS archivadas; los modelos guardan la versión |

**Condiciones:** (1) el grabador corre con buena cobertura. Con la tarea programada en un PC portátil
habrá huecos de noche o con el equipo apagado; la cobertura se mide y se publica. (2) La verdad de
terreno sale de posiciones cada 30–60 s: la hora de llegada a una parada tiene ±30 s de resolución.

### 8.2 "¿Qué tan llena estará mi estación?" — VIABLE CON CONDICIONES, HOY BLOQUEADA

- Las **entradas** por estación y cuarto de hora salen de las validaciones, hoy inaccesibles.
- Sin validaciones solo quedan las **salidas** troncales hasta nov-2024, que sirven para un perfil
  histórico de salidas, no de entradas. Ni la demanda pronosticada (2-A) ni el destino inferido (2-D)
  son posibles.
- Si el autor consigue el acceso (sección 9), se reevalúa con 3 días por componente: esquema, nulos,
  cobertura de las estaciones de prueba, volumen y licencia.
- Las validaciones miden entradas pagadas: la evasión fue del 15,32 % en ene–sep 2023
  (`docs/fuentes.md`) y no es pareja entre estaciones.

### 8.3 "¿Cuál ruta es más confiable?" — VIABLE CON CONDICIONES

- Sale de la grabación: dispersión de tiempos por tramo y regularidad de la frecuencia real frente a la
  programada, por ruta, franja y tipo de día. Necesita semanas de datos (al menos 4 para cada tipo de
  día).
- Aplica a troncal y zonal: el Realtime trae los dos (741 y 4.405 vehículos en la muestra).
- No se observa la ocupación: "no me pude subir" no se ve en los datos.

---

## 9. Qué necesita el autor

> **Actualización (23-nov-2026, respuestas del autor):**
> - El grabador corre con tarea programada en su PC (D-016).
> - La consola de Google tampoco le deja listar el bucket ("Se requieren permisos adicionales…
>   storage.objects.list"), así que queda el derecho de petición (`docs/peticion_validaciones.md`,
>   D-017).
> - El nombre del repositorio es LeaveBy (D-015) y no hay pares favoritos fijos (D-018).
> - La licencia del GTFS es CC BY-SA 4.0 según Datos Abiertos Bogotá (R8 resuelto en parte; D-007).

1. **Validaciones:** entre en https://console.cloud.google.com/storage/browser/validaciones_tmsa con su
   cuenta de Google y diga si puede ver los archivos.
   - Si puede, baje 3 días por componente: un martes hábil, un sábado y un domingo o festivo, por
     ejemplo el 17, 21 y 22 de nov-2026.
   - Guárdelos en `data/raw/validaciones/{troncal,zonal,dual}/` con su nombre original y corra
     `python -m salgo.ingesta.descargar`, que los registra como "manual".
   - Si no puede, la alternativa es pedirlos a radicacion@transmilenio.gov.co (derecho de petición,
     Ley 1712 de 2014).
2. **Dónde corre el grabador** (decisión 9.1). Hoy corre en su PC como proceso suelto, iniciado en esta
   sesión; se detiene si reinicia el equipo. Para dejarlo fijo con la opción (a), corra en PowerShell:
   `powershell -ExecutionPolicy Bypass -File scripts\registrar_tarea.ps1`.
3. Pares favoritos y horas de llegada (decisión 9.3), en `config/pares.yaml`.

---

## 10. Riesgos de datos

| # | Riesgo | Evidencia | Mitigación |
|---|---|---|---|
| R1 | Validaciones inaccesibles de forma permanente | 403 desde ≥ 19-nov-2026 | Petición formal; mientras tanto, A y D en pausa y B y C avanzan con la grabación |
| R2 | Huecos de grabación | Equipo personal | Cobertura medida por minuto y publicada; tarea programada; opción (b) en la nube |
| R3 | Disco lleno | 22 GB libres; 60–110 MB/día estimados de grabación | Medir el primer día sellado; aviso de espacio (fase 1); validaciones solo como agregados |
| R4 | `trip_id` del Realtime ≠ GTFS | 22,6 % de cruce en la troncal | Reconstrucción por ruta + parada + hora |
| R5 | La red cambia cada ~2 semanas | Jaccard de rutas 0,74 en un mes | Versión del GTFS en cada modelo; archivo histórico |
| R6 | Feed "congelado" o con fantasmas | 47 posiciones de 5.084 con > 5 min; 12 con > 1 día | Filtro de atraso y estado `congelado` por lectura |
| R7 | Lluvia "observada" que no es observación | `best_match` = pronóstico del día 0 | ERA5 explícito o IDEAM para el oráculo |
| R8 | Licencia del GTFS y del Realtime no declarada | Sin licencia en gtfs.transmilenio.gov.co; el sitio de TRANSMILENIO dice "Todos los derechos reservados" | No se redistribuyen crudos; se publican derivados con cita (D-007); preguntar a TRANSMILENIO antes de publicar |
| R9 | Textos de alertas con caracteres dañados | "Caba�a" en `alerts.pb` | Se guardan tal cual; se limpian al mostrarlos |
