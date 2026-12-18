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

## Traer las salidas al repositorio

1. Baje `historico_validaciones.zip` de la pestaña *Output* de la versión del cuaderno.
2. Descomprímalo en la raíz del repositorio: crea o completa `data/publicado/validaciones/AAAA/MM/`.
   Si un día ya existe (lo hizo el flujo diario), conserve el del flujo diario.
3. Verifique antes del commit:
   ```
   python -m salgo.validaciones verificar data/publicado
   python -m pytest -q tests/test_validaciones.py
   ```
4. Commit con un mensaje como `Histórico de validaciones: 2024-07 a 2024-12 (Kaggle)`.

**Ojo con el tamaño:** cada día de los cuatro componentes ocupa ~0,65 MB en parquet (medido con
dic-2026: troncal 120–140 KB, zonal ~490 KB, dual ~20 KB, cable ~7 KB), unos **20 MB por mes y
240 MB por año**. 2020–2026 serían ~1,6 GB en git: es mucho para un repositorio. Antes de traer años
enteros conviene decidir (decisión del autor) si el histórico va en git, en un *release* de GitHub o en
un dataset público de Kaggle/Zenodo con su enlace en el README.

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
lentos y también están **por medir**. Al terminar cada mes, el cuaderno imprime los minutos que tardó:
anótelos aquí después de la primera corrida.
