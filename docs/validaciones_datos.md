# Validaciones TuLlave: qué traen los archivos reales

Inspección del 18-dic-2026 sobre **un día de troncal y uno de zonal** (jueves 17-dic-2026, día hábil),
bajados con `python -m salgo.ingesta.descargar --solo validaciones_troncal_20261217 --solo
validaciones_zonal_20261217` (huellas en `data/manifest.json`). Los zips se borraron el mismo día al
terminar (traen `Numero_Tarjeta`; D-023 y D-024). Se leyeron **en streaming por bloques
de 16 MiB** con pyarrow, cargando solo columnas permitidas. Aquí no hay ninguna fila cruda ni ningún
hash de tarjeta: solo nombres de columna, formatos, conteos y valores de categorías.

Fuente: TRANSMILENIO S.A., Validaciones Diarias SITP, CC-BY 4.0
(https://validaciones.datosabiertos.transmilenio.gov.co/validaciones_diarias.html).

## 1. Archivo

| | Troncal | Zonal |
|---|---|---|
| Zip | `validacionTroncal20261217.zip`, 75,1 MB | `validacionZonal20261217.zip`, 94,2 MB |
| Dentro | un solo `20261217.csv` (373 MB sin comprimir) | un solo `20261217.csv` (444 MB) |
| Codificación | UTF-8 sin BOM | UTF-8 sin BOM |
| Fin de línea | `\n` | `\n` |
| Separador | `,`, con comillas cuando el valor trae coma (`"1,0"`) | `,` |
| Filas | 1.141.093 | 1.344.826 |
| Filas mal formadas | 0 | 0 |

## 2. Columnas reales (no son las del diccionario)

**Troncal (22 columnas):** `Acceso_Estacion, Day_Group_Type, Dispositivo, Emisor, Estacion_Parada, Fase,
Fecha_Clearing, Fecha_Transaccion, Hora_Pico_SN, ID_Vehiculo, Linea, Nombre_Perfil, Numero_Tarjeta,
Operador, Ruta, Saldo_Despues_Transaccion, Saldo_Previo_a_Transaccion, Sistema, Tipo_Tarifa,
Tipo_Tarjeta, Tipo_Vehiculo, Valor`.

**Zonal (20 columnas):** las mismas **sin** `Acceso_Estacion` ni `Day_Group_Type`.

Diferencias con el diccionario de la página:
- El diccionario dice `Saldo Despues Transaccion` (con espacios); el archivo trae
  **`Saldo_Despues_Transaccion`** (con guiones bajos). El código normaliza espacios a `_` al leer la
  cabecera, así que acepta las dos formas.
- El archivo trae una columna **`Sistema`** que no está en el diccionario (`TRONCAL` / `ZONAL`).
- El diccionario no dice que zonal no trae `Acceso_Estacion` ni `Day_Group_Type`.

Columnas que **no se cargan nunca** (D-023): `Numero_Tarjeta`, `Dispositivo`, `ID_Vehiculo`,
`Saldo_Despues_Transaccion`, `Saldo_Previo_a_Transaccion`, `Fecha_Clearing`. Para esta inspección
tampoco se cargaron: sus nulos no se midieron.

## 3. Fecha y hora

- `Fecha_Transaccion`: texto `AAAA-MM-DD HH:MM:SS`, sin zona ni fracciones de segundo, en todas las
  filas de las dos muestras.
- Es **hora local de Bogotá**: el perfil por hora tiene picos a las 06:00 y a las 17:00 y casi nada de
  00:00 a 03:00 (si fuera UTC, los picos caerían a las 11:00 y a las 22:00). Troncal, validaciones por
  hora del 17-dic: 05 h 54 mil · 06 h 87 mil · 07 h 83 mil · 12 h 48 mil · 17 h 131 mil · 22 h 7 mil.
- En 2020 hay otro formato (§3.1).
- **Un archivo no es exactamente un día.** El archivo del 17 trae filas de los días vecinos:

| Fecha de la transacción | Troncal | Zonal |
|---|---:|---:|
| 2026-12-16 | 11.674 (desde las 21:58) | 19.831 (desde las 04:10) |
| 2026-12-17 | 1.129.404 (99,0 %) | 1.323.342 (98,4 %) |
| 2026-12-18 | 15 (hasta las 00:26) | 1.653 (hasta las 03:56) |

  **[SIN CONFIRMAR]** Puede que el archivo se arme por llegada del registro al sistema central y no
  por la hora del viaje. `salgo.validaciones` **no descarta** esas filas: las cuenta con su fecha real (columna
  `fecha`) y anota en el manifiesto `fecha_archivo` y `filas_por_fecha`. Para el total de un día hay
  que sumar las celdas con esa `fecha` en todos los archivos. Se exige que la fecha mayoritaria
  coincida con la del nombre del archivo.

### 3.1 Archivos de 2020: hora con « UTC» y días repetidos (revisado el 19-dic-2026)

- Enero y febrero de 2020, y días sueltos de marzo a noviembre, escriben `2020-01-15 06:41:15 UTC`.
  **La etiqueta es falsa: es hora de Bogotá.** En una muestra de 6.801 filas del troncal del 15-ene-2020 los
  picos caen a las 06–07 y a las 17, y hay 1 fila a las 03. Si fuera UTC, el servicio cerraría de 23 a 04 UTC,
  es decir, de 18 a 23 en Bogotá.
- **Algunos archivos traen el mismo día dos veces**, primero en un formato y luego en el otro. Comparando
  segundo, parada y perfil:

| Archivo | Filas sin sufijo | Filas « UTC» | « UTC» que también están sin sufijo |
|---|---:|---:|---:|
| Dual 2020-03-11 | 84.102 | 84.102 | 84.102 |
| Dual 2020-04-16 | 8.037 | 5.744 | 5.744 |
| Dual 2020-04-23 | 7.934 | 7.934 | 7.934 |
| Dual 2020-11-01 | 8.395 | 8.395 | 8.395 |
| Zonal 2020-03-20 | 241.723 | 195.845 | 195.770 |
| Troncal 2020-04-30 | 1 | 367.171 | 1 |

- Cómo se tratan: D-028. Los archivos de 2022 a feb-2024, salvo mar-2023, siguen sin revisar; si alguno
  mezcla formatos de otra manera, falla con `error_calidad`.

## 4. Nulos (columnas cargadas)

- Troncal: `Ruta` y `Tipo_Vehiculo` vienen vacías en el 100 % de las filas. Ninguna otra columna
  cargada tiene vacíos.
- Zonal: ninguna columna cargada tiene vacíos.

## 5. Categorías

| Campo | Troncal | Zonal |
|---|---|---|
| `Day_Group_Type` | un solo valor: `Dia 1` (no dice hábil/sábado/festivo, como promete el diccionario) | no viene |
| `Hora_Pico_SN` | un solo valor: `Peak Time` en todas las filas (no sirve) | igual |
| `Tipo_Tarifa` | `"1,0"` 87,5 % · `"2,0"` 12,1 % · `"3,0"` 0,4 % | `1` 73,5 % · `2` 23,1 % · `3` 3,4 % |
| `Valor` | `3550.0` 86,5 % · `0.0` 13,5 % | `3550.0` 73,5 % · `0.0` 26,5 % |
| `Sistema` | `TRONCAL` | `ZONAL` |
| `Fase` | `Fase 3` | `Fase 3` |
| `Tipo_Tarjeta` | `tullave Plus` 70,8 % · `tullave Básica` 29,2 % | 89,2 % · 10,8 % |
| `Emisor` | 9 valores; `(3101000) Bogota Card(Citizen)` 95,2 % | 9 valores; 96,6 % |
| `Operador` | un valor: `(201) Trunk agency` | 20 concesionarios |
| `Linea` | 15 zonas troncales, p. ej. `(33) Zona B AutoNorte` | 409 valores |
| `Estacion_Parada` | 154 estaciones, p. ej. `(02000) Portal Norte - Unicervantes` | 6.695 paradas, p. ej. `(54870) 663A08_TM\|663A08_Portal Américas` |
| `Acceso_Estacion` | 400 accesos, p. ej. `(01) Acceso Norte` | no viene |
| `Ruta` | vacía | 602 rutas |

`Nombre_Perfil` (troncal / zonal):

| Perfil | Troncal | Zonal |
|---|---:|---:|
| `(001) Adulto` | 583.635 | 810.627 |
| `(001) Anonymous` | 333.632 | 145.664 |
| `(002) Adulto Mayor` | 100.129 | 186.265 |
| `(006) Apoyo Ciudadano` | 40.347 | 66.763 |
| `(101) Adulto PV` | 33.453 | 40.557 |
| `(009) Apoyo Ciudadano Reexpedición` | 31.920 | 61.200 |
| `(005) Discapacidad` | 17.977 | 33.750 |

Notas:
- `Tipo_Tarifa` viene como `"1,0"` en troncal y `1` en zonal: el código lo normaliza a `1`, `2`, `3`.
  El significado de 1/2/3 no está en el diccionario. **[SIN CONFIRMAR]** que 2 y 3 sean trasbordos
  (cuadra con `Valor` = 0: troncal 13,5 % con valor 0 frente a 12,5 % con tarifa 2 o 3).
- `(001) Anonymous` tiene el mismo conteo que `tullave Básica` en las dos muestras (333.632 y 145.664):
  **[SIN CONFIRMAR]** que sean siempre las mismas filas (tarjeta sin personalizar).
- El código de parada entre paréntesis (`02000`, `54870`) se publica aparte como `codigo_parada`
  para cruzar con el GTFS (en salidas, `(04000)` era el `stop_id` `4000`; fase0_datos §4).

## 6. Lo que sale publicado (con `salgo.validaciones`)

Medido sobre las mismas dos muestras, en el PC del autor (solo esta vez, para medir; D-023 dice que el
proceso normal no corre ahí):

| | Troncal | Zonal |
|---|---:|---:|
| Tiempo de proceso | 7–8 s | 14–15 s |
| Memoria pico del proceso | ~370 MiB | ~0,8–1 GiB |
| Celdas publicadas (filas del parquet) | 74.933 | 335.724 |
| Celdas suprimidas | 31.085 (41 %) | 279.939 (83 %) |
| Validaciones del 17-dic visibles en celdas no suprimidas (total por franja) | 97,9 % | 51,0 % |
| Parquet | 118 KB | 493 KB |

El zonal pierde la mitad del conteo por supresión: 6.695 paradas × 15 min dejan muchas celdas con
menos de 10. Si se quiere más señal en zonal habría que agregar más grueso (por hora, o por ruta en vez
de parada); queda como decisión del autor.

## 7. Dual y Cable (solo con el proceso, 16 y 17-dic-2026)

No se perfilaron como troncal y zonal; se pasaron por `python -m salgo.validaciones diario` (que baja,
procesa y borra el crudo) para probar el flujo de punta a punta. Del manifiesto:

| | Dual | Cable |
|---|---|---|
| Columnas | 20, las mismas que zonal (sin acceso) | 22, las mismas que troncal (con `Acceso_Estacion`) |
| Zip | 2,4 MB (17-dic) | 0,9 MB (17-dic) |
| Validaciones | 41.324 (17-dic) · 64.396 (16-dic) | 16.963 (17-dic) · 24.603 (16-dic) |
| Celdas / suprimidas (17-dic) | 7.407 / 5.235 | 1.154 / 420 |

Los cuatro componentes del 17-dic traen bastante menos que los del 16 (troncal 1,13 M frente a 1,86 M,
la mitad en cada hora). **Parece que el 17 se publicó a medias** [SIN CONFIRMAR]: el flujo diario
vuelve a bajar los últimos 7 días y reprocesa si el archivo cambia (`--revisar`), y avisa cuando el
total se sale de 0,7–1,3 veces el mismo día de las semanas anteriores.

Los `.csv` de 2020 sí traen otro formato de fecha (§3.1). El código prueba UTF-8 y si no, Windows-1252, y varios formatos
de fecha. Si falta una columna obligatoria (`Estacion_Parada`, `Fecha_Transaccion`, `Tipo_Tarifa`,
`Nombre_Perfil`), falla en voz alta.

## 8. Días con operadores ausentes (revisado el 21-dic-2026)

**Pregunta:** ¿los días muy bajos son un error de `salgo.validaciones` o vienen así? **Vienen así.** Se volvieron a leer
75 archivos originales en memoria (los 40 días marcados y otros de comparación), sin guardar el crudo y sin cargar
columnas personales. Se repite con `python scripts/auditar_crudo.py --reglas`:

- En los 67 que tienen manifiesto, el SHA-256 es el mismo que procesó Kaggle, y el número de filas coincide donde
  el manifiesto lo publica. No hubo descargas cortadas ni filas mal formadas. Los otros 8 solo traen la cabecera.
- En 13 días de zonal y 8 de dual faltan **operadores completos**, y los demás operadores están en su nivel normal.
  Ejemplo, zonal del 29-abr-2023: 16 de 20 operadores en cero y los otros 4 entre 97 y 102 % del sábado anterior.
- Esas filas no aparecen en los archivos de otros días. Por qué faltan no se sabe [SIN CONFIRMAR].
- La lista, con los códigos de operador, está en `config/reglas/calidad_historico.yaml`.

**El total de un día se suma sobre todos los archivos.** El 17-dic-2026, el 20 % del zonal y el 35 % del dual llegaron en
archivos posteriores; mirando solo el archivo del día parecían incompletos.
