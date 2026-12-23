# Estado (22-dic-2026)

- **Fase 0 cerrada.** Entregable: `docs/fase0_datos.md`.
- **Nombre público:** LeaveBy (D-015). Paquete: `salgo`.
- **Pruebas:** 164 pasan (`python -m pytest -q`, 22-dic-2026); en cada PR corren en GitHub las que no piden datos locales.
- **Licencia del código:** MIT (D-024).

## Publicación (19-dic-2026)

- Repositorio público: https://github.com/JohanGB/LeaveBy (rama `main`).
- Actions: solo acciones de GitHub, fijadas por SHA; permiso predeterminado de solo lectura (el job
  pide `contents: write`).
- Primera corrida manual: procesó el 16 y el 17-dic-2026 (4 componentes); el 18 aún no estaba
  publicado. Prueba de privacidad: 0 problemas. El troncal del 17 viene bajo (ver «Histórico»).
  La corrida diaria vuelve a bajar los últimos 7 días (antes 3) y reprocesa los archivos que cambien. El aviso de rango aún no tiene días de referencia.
- La corrida del 20-dic falló por un 429 del servidor en un solo archivo. Ahora lo repite con pausas (1, 3 y 5 min) y
  solo falla si el error es de calidad, si no bajó nada o si el día ya sale de la ventana.

## Fase 1 (19-dic a 22-dic-2026)

- Hecho:
  - Festivos y tipo de día como regla versionada (`config/reglas/calendario.yaml`,
    `salgo.calendario`). Coinciden con el GTFS de 2026 salvo el 13-jul-2026 (anotado).
  - Enrutador RAPTOR propio (`salgo.enrutador`, `docs/enrutador.md`): llegada más temprana y salida
    más tardía, pruebas por propiedades y pares de prueba verificados contra `stop_times`.
  - **Error del enrutador corregido** (perdía rutas con caminatas; `docs/enrutador.md`).
  - Margen empírico con 21 días grabados (`salgo.margen`, D-025), primera respuesta
    (`salgo.respuesta`), página (`salgo.pagina`) y comando único `python -m salgo`.
  - Perfil de demanda (`salgo.demanda`, D-026 y D-029): une lo diario con el histórico; 122 días hábiles por
    estación en los últimos 182 días, con mediana y p90.
  - **Cualquier par de estaciones a cualquier hora en la página** (D-031): 143 estaciones, buses troncales y
    duales, calculado en el navegador sin internet. JavaScript y Python dan lo mismo valor por valor
    (`tests/test_red_web.py`).
  - **Margen por servicio** (D-032): troncal, dual, alimentador y zonal. Los trasbordos entre ellos se
    responden con `python -m salgo.respuesta`.
  - **Error de la primera respuesta corregido** (D-033): en 1 de cada 5 consultas mandaba a salir antes de lo
    necesario, hasta 31 minutos.
- Falta, y no depende del código:
  - Sábados: 1 día grabado, no alcanza para el margen.
- Vacaciones escolares y días sin carro: sin fechas con fuente oficial todavía.

## Validaciones TuLlave (desbloqueadas el 18-dic-2026)

- TRANSMILENIO respondió la petición 2026-ER-71616 con el oficio 2026-EE-44599: los datos siguen
  publicados en https://validaciones.datosabiertos.transmilenio.gov.co (P-2 cerrada; D-023).
- Esquema real revisado con un día de troncal y uno de zonal: `docs/validaciones_datos.md`.
- `salgo.validaciones`: lectura por bloques sin cargar las columnas prohibidas, agregados por franja
  de 15 min, supresión de celdas con menos de 10, parquet + manifiesto con SHA-256 del crudo.
- **Diario:** `.github/workflows/validaciones_diarias.yml` (14:17 UTC). Empieza a correr cuando el
  autor publique el repositorio y active Actions.
- **Histórico:** en Kaggle por semestres (`docs/historico_kaggle.md`, `scripts/kaggle_lotes.py`), fuera de git
  (D-024). Resultado: sección siguiente.
- Los totales del manifiesto que permitirían acotar celdas suprimidas quedan ocultos (D-024).
- Con validaciones ya se pueden retomar la fase 2-A (demanda) y la 2-D (destino inferido), que estaban
  en pausa (D-017).

## Histórico 2020–2026: completo y revisado (21-dic-2026)

Los 14 semestres y la reparación terminaron. Unido con `scripts/armar_historico.py` en
`data/procesado/historico/` (fuera de git) y **publicado el 21-dic-2026** (CC BY 4.0):
https://www.kaggle.com/datasets/johanegarciabautista/leaveby-validaciones-historico

| | Fecha × componente |
|---|---:|
| Esperados (1-ene-2020 a 18-dic-2026) | 8.655 |
| Con parquet | 8.495 (0 problemas de privacidad, SHA-256 comprobado) |
| Sin archivo en la fuente | 152 (ninguno está en los índices oficiales) |
| Archivo con solo la cabecera | 8 |

`calidad_dias.csv` trae una fila por fecha y componente con su estado:

| Estado | Filas | Qué es |
|---|---:|---|
| `ok` | 8.197 | |
| `atipico` | 266 | fuera de 0,7–1,5 veces lo normal: festivos, cuarentenas, paros; no prueba que falten datos |
| `sin_archivo` | 152 | TRANSMILENIO no lo publicó |
| `parcial` | 21 | faltan operadores completos en el archivo original |
| `sin_dato_util` | 11 | cable, oct-2025 y 3 y 4-jul-2026: 1 o 2 validaciones sueltas |
| `archivo_vacio` | 8 | |

- **Los 40 días `parcial`, `archivo_vacio` y `sin_dato_util` vienen así de la fuente**: se releyeron todos
  (`scripts/auditar_crudo.py --reglas`; evidencia en `docs/validaciones_datos.md` §8). No se reportarán a
  TRANSMILENIO, por decisión del autor (21-dic-2026).
- **17-dic-2026:** sumando las filas que llegaron en archivos posteriores, zonal y dual quedan en 92 y 93 % de lo
  normal. Troncal (63 %) y cable (71 %) siguen bajos: archivo incompleto o caída real [SIN CONFIRMAR]. El
  21-dic la fuente tenía el mismo archivo.
- **13-jul-2026:** demanda de festivo en los cuatro componentes. Apoya el horario de domingo que pone el GTFS
  (`config/reglas/calendario.yaml`, discrepancias); la causa sigue sin confirmar.
- **Límite:** un operador pequeño ausente (menos de ~5 % del zonal) puede no verse, porque el parquet no guarda el
  operador. En 2020 y 2021 la pandemia y los paros tapan esa señal.
- `leaveby-hist-2018-2019` no sirve (0 parquet): no entra al dataset.

## Grabador del GTFS Realtime

- **Lanzador automático:** `.github/workflows/lanzar_oracle.yml`, en GitHub. Está programado cada 30 min, pero
  GitHub lo dispara cada varias horas. Último intento revisado (21-dic-2026): `sin_cupo`.
- **Sigue sin máquina en la nube.** Oracle no ha tenido cupo de Ampere A1 en `sa-bogota-1`; la cuenta, el compartimento, el bucket y la política ya existen (D-021).
- Lo hecho para la nube (24-nov-2026), listo para cuando haya máquina:
  - Etapa 1 (código): grabador para Linux 24/7, vigilante con avisos, respaldo a Object Storage,
    sincronización y fusión PC + nube, instalador idempotente con systemd, firewall y lock con hashes.
  - Etapa 2 (guía): `docs/nube_oracle.md` y `nube/oracle_formulario.md`.
  - Etapa 3 (desplegar y pruebas de falla en la máquina): **pendiente**, necesita la máquina.
  - Etapa 4 (doble grabación de 48 h): **anulada** por D-021; la reemplaza el testigo independiente
    `salgo.testigo` (D-022), ya escrito y probado, que se activa al desplegar.
  - Etapa 5 (documentar): hecha en lo que no depende de la máquina; faltan las cifras reales de la
    etapa 3 (fallas, cobertura y consumo).
- **Puente en el PC: apagado.** El autor deshabilitó la tarea `salgo-grabador` el 19-dic-2026 (última
  lectura: 12:01) y confirmó dejarla así aunque la máquina de Oracle todavía no existe. Reemplaza la
  decisión de ese mismo día de dejarla encendida. **Mientras no haya máquina no se graba nada**, y lo
  no grabado no se recupera: las 8 semanas que piden 2-B y 2-C se corren. Hay 21 días sellados entre el
  23-nov y el 18-dic, con huecos, más las partes del 19-dic sin sellar; todo en `data/rt/`, fuera de
  git. **Decisión del autor (21-dic-2026): ningún proceso del proyecto corre en segundo plano en su PC** (D-030).
- `data/manifest_rt.json` entra a git desde el 18-dic-2026 (D-005, D-024).

## Siguiente

1. Demanda zonal y dual con el histórico, descontando los operadores ausentes de los días `parcial`.
2. Si Oracle da la máquina A1 (lo intenta GitHub, no el PC), etapa 3.
