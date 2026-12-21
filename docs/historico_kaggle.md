# Histórico de validaciones en Kaggle (D-023)

El flujo diario (`.github/workflows/validaciones_diarias.yml`) solo procesa lo nuevo. El histórico
(2020 a hoy) se procesa aparte, por meses, en Kaggle (o Colab) con
`cuadernos/historico_validaciones.ipynb`. **No corre en el PC del autor.** Usa el mismo código que el
flujo diario: `salgo.validaciones.diario` → `procesar_y_guardar` → `procesar_dia`, con las mismas
reglas de privacidad y supresión.

## Qué hay para procesar (índices del 18-dic-2026)

| Componente | Archivos | Desde | Formato |
|---|---:|---|---|
| Troncal | 2.530 | 2018-04-20 (2018 y 2019: solo 3 días sueltos; continuo desde 2020) | `.csv` hasta 2024-06-24; `.zip` desde 2024-03-01 |
| Zonal | 2.536 | 2018-04-20 (igual) | igual |
| Dual | 2.535 | 2019-04-03 (2019: 2 días sueltos; continuo desde 2020) | igual |
| Cable | 910 | 2024-03-01 | solo `.zip` |

- Los `.zip` (desde mar-2024) pesan 40–120 MiB el troncal y ~90 MiB el zonal.
- Los `.csv` viejos van **sin comprimir**: un troncal de mar-2023 pesa **599 MiB**. Bajar un mes de
  2020–2023 es del orden de 30–40 GiB solo de troncal y zonal.
- El archivo `validacionTroncal00000000.csv` se ignora (no tiene fecha).
- **Los `.csv` de 2020–2024 no se han inspeccionado.** Pueden traer otro formato de fecha, otra
  codificación u otros nombres de columna. El código prueba UTF-8 y luego Windows-1252, y varios formatos
  de fecha; si falta una columna obligatoria, el día falla con `error_calidad` y no se publica nada de
  él. **Corra primero un solo mes viejo** (por ejemplo `2023-03`) y revise los errores antes de lanzar
  años enteros.

## Pasos en Kaggle

1. **Cuenta:** Kaggle con el teléfono verificado (sin eso no se puede activar internet en un cuaderno).
2. **Código:** dos opciones.
   - (a) Recomendada: un *Dataset* privado de Kaggle con la carpeta `src/` del repositorio
     (*Datasets → New Dataset → subir `src/`*, por ejemplo con el nombre `leaveby-src`). El cuaderno
     busca `/kaggle/input/*/src/salgo/validaciones.py` solo. Al cambiar el código hay que subir una
     versión nueva del dataset.
   - (b) Cuando el repositorio sea público: poner su URL en `REPO_URL` y el cuaderno lo clona.
3. **Cuaderno:** *Code → New Notebook → File → Import Notebook* y subir
   `cuadernos/historico_validaciones.ipynb`. En el panel derecho: *Add Input* → el dataset del paso 2
   (si se usa la opción a), y *Settings → Internet → On*. CPU basta (no hace falta GPU).
4. **Parámetros** (celda 1): `DESDE_MES`, `HASTA_MES` y `COMPONENTES`. Empiece con un mes.
5. **Correr:** *Save Version → Save & Run All (Commit)*. Así corre en segundo plano (hasta 12 h por
   sesión) aunque se cierre el navegador.
6. **Salidas:** quedan en `/kaggle/working/publicado/validaciones/AAAA/MM/` (un parquet y un JSON por
   día y componente) y en `/kaggle/working/historico_validaciones.zip`. El crudo va a `/tmp` y se borra
   día a día; nunca queda en la salida.
7. **Reanudar:** si una sesión se corta o se quiere seguir con más meses, cree un *Dataset* con la
   salida de la versión anterior (*Output → New Dataset*), agréguelo como *Input* y ponga su ruta en
   `PREVIO` (por ejemplo `/kaggle/input/leaveby-historico/publicado/validaciones`). El cuaderno copia
   esos manifiestos y salta los días ya procesados.

## Lanzar los lotes desde el PC

`scripts/kaggle_lotes.py` lanza un cuaderno privado por semestre (`leaveby-hist-2022a`, …) con el cliente
de Kaggle (`pip install kaggle six`, credencial en `~/.kaggle/`). El PC solo envía; el proceso corre en
Kaggle. No vuelve a lanzar un lote que ya existe.

```powershell
python scripts/kaggle_lotes.py                       # estado
python scripts/kaggle_lotes.py --lanzar --esperar    # lanza los que falten, 2 a la vez
```

- **Máximo 2 lotes a la vez.** Con 5, el servidor de TRANSMILENIO respondió 429 (demasiadas solicitudes).
- El cuaderno repite al final, con pausas de 10, 20 y 40 min, los archivos que fallaron por red. Los
  lotes 2020a a 2021b se lanzaron antes de este cambio: hay que repetir esos días (abajo).
- **2018 y 2019 no se procesan**: son 3 días sueltos (lote del 19-dic-2026: 0 parquet). Fallaban por lo mismo que
  enero de 2020; el lector nuevo quizá los lea [SIN CONFIRMAR], pero no aportan. La historia útil empieza en 2020.

## Reparar lotes terminados

Que un lote diga `COMPLETE` **no** quiere decir que no tenga huecos: solo que el cuaderno llegó al final.
`--reparar` baja el zip de agregados de cada lote, lo compara con el calendario y lista lo que falta y los días
que perdieron más del 2 % de las filas. Con `--lanzar`, los repite en un cuaderno `leaveby-hist-rep-…`, que
clona `main`: el código corregido tiene que estar publicado antes.

```powershell
python scripts/kaggle_lotes.py --reparar 2020a 2020b 2021a 2021b            # lista
python scripts/kaggle_lotes.py --reparar 2020a 2020b 2021a 2021b --lanzar   # repite
```

| Lote (19-dic-2026) | Parquet | 429 (de ellos, cable inexistente) | `error_calidad` | Por repetir |
|---|---:|---:|---:|---:|
| 2020a | 325 | 53 (15) | 177 | 234 |
| 2020b | 516 | 43 (8) | 1 | 42 |
| 2021a | 500 | 50 (9) | 2 | 43 |
| 2021b | 507 | 57 (12) | 0 | 45 |

Los días repetidos **reemplazan** a los del lote original al armar el dataset: 19 de ellos ya tenían parquet,
pero con filas perdidas (D-028). De los 1.848 parquet, 1.829 quedan como buenos.

## Unir los lotes y calificar cada día

Con cada zip en su carpeta (`2022a/historico_validaciones.zip`, …):

```powershell
python scripts/armar_historico.py CARPETA_DE_ZIPS
```

Deja en `data/procesado/historico/` los parquet, sus manifiestos y `calidad_dias.csv`. Lo reparado reemplaza a lo
original y se comprueban el SHA-256 y la privacidad. Los días revisados a mano están en
`config/reglas/calidad_historico.yaml`. Al bajar los zip, Kaggle responde 429 si se piden varios a la vez: de a uno.

**No hace falta volver a correr los lotes ni bajar los zip:** esa carpeta es la copia de trabajo y es igual al
dataset público. Si se pierde: `kaggle datasets download johanegarciabautista/leaveby-validaciones-historico --unzip`.

## Publicar las salidas (fuera de git, D-024)

Cada día de los cuatro componentes ocupa ~0,65 MB en parquet (medido con dic-2026: troncal
120–140 KB, zonal ~490 KB, dual ~20 KB, cable ~7 KB): unos **20 MB por mes y 240 MB por año**,
~1,6 GB para 2020–2026. Por eso el histórico **no entra en git** (D-024): se publica como dataset
público de Kaggle.

1. Revise la última celda del cuaderno: `0 problemas` en la prueba de privacidad.
2. En la versión del cuaderno: *Output → New Dataset*. Nombre sugerido `leaveby-validaciones-historico`,
   visibilidad **Public**, licencia **CC BY 4.0**, y en la descripción la cita:
   *"Fuente: TRANSMILENIO S.A., Validaciones Diarias SITP (datos abiertos, CC-BY 4.0). Agregado y
   suprimido por LeaveBy."*
3. Para agregar meses: corra el cuaderno con ese dataset en `PREVIO` y publique una versión nueva del
   mismo dataset (*New Version*).
4. Ponga el enlace del dataset en la sección «Datos de validaciones» del README.
5. Si algún día quiere comprobar una muestra en el PC: bájela del dataset y corra
   `python -m salgo.validaciones verificar <carpeta>`. No la copie a `data/publicado/`.

## Tiempo estimado

**Medido en el PC del autor el 18-dic-2026, una sola vez, para estimar** (D-023 dice que el proceso no
corre ahí):

| Medición | Resultado |
|---|---|
| Un día completo de 2026 (4 componentes): bajar ~205 MB + procesar + borrar | **73 s** |
| Solo el proceso: troncal / zonal | 7–8 s / 14–15 s |
| Memoria pico: troncal / zonal | ~370 MiB / ~0,8–1 GiB |

Con eso, un mes de 2024-07 en adelante serían **unos 35–40 minutos** en una máquina parecida. En
Kaggle **está por medir**: depende del ancho de banda hacia el servidor de TRANSMILENIO y de la CPU
asignada. Los meses de 2020 a jun-2024 (CSV sin comprimir, ~600 MiB por archivo) serán bastante más
lentos y también están por medir (ver abajo). Al terminar cada mes, el cuaderno imprime los minutos que tardó:
anótelos aquí después de la primera corrida.

**Medido en Kaggle el 19-dic-2026** (CPU, cuaderno privado, internet activado): **marzo de 2023**
(CSV sin comprimir, troncal + zonal + dual) tardó **34,3 min**. Resultado: 93 parquet, 0 días con
error, 0 problemas de privacidad. Hubo 5 avisos de rango con explicación: el festivo del 20-mar y dos
domingos del dual comparados contra días hábiles por falta de domingos previos. Los CSV viejos se leen
sin cambios de código. Con eso, el histórico 2020–2026 son ~48 h de proceso, partidas en semestres
(~3,5 h cada uno, por debajo del límite de 12 h por sesión) y con hasta 5 sesiones a la vez.
