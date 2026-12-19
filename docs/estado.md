# Estado (19-dic-2026)

- **Fase 0 cerrada.** Entregable: `docs/fase0_datos.md`.
- **Nombre público:** LeaveBy (D-015). Paquete: `salgo`.
- **Pruebas:** 150 pasan (`python -m pytest -q`, 19-dic-2026).
- **Licencia del código:** MIT (D-024).

## Publicación (19-dic-2026)

- Repositorio público: https://github.com/JohanGB/LeaveBy (rama `main`).
- Actions: solo acciones de GitHub, fijadas por SHA; permiso predeterminado de solo lectura (el job
  pide `contents: write`).
- Primera corrida manual: procesó el 16 y el 17-dic-2026 (4 componentes); el 18 aún no estaba
  publicado. Prueba de privacidad: 0 problemas. El troncal del 17 tiene ~22 % menos celdas que el del 16
  (posible archivo a medias, [SIN CONFIRMAR]); con `--revisar`, la corrida diaria lo reprocesa si
  TRANSMILENIO reemplaza el archivo. El aviso de rango aún no tiene días de referencia.

## Fase 1 (empezada el 19-dic-2026)

- Hecho:
  - Festivos y tipo de día como regla versionada (`config/reglas/calendario.yaml`,
    `salgo.calendario`). Coinciden con el GTFS de 2026 salvo el 13-jul-2026 (anotado).
  - Enrutador RAPTOR propio (`salgo.enrutador`, `docs/enrutador.md`): llegada más temprana y salida
    más tardía, pruebas por propiedades y pares de prueba verificados contra `stop_times`.
  - **Error del enrutador corregido** (perdía rutas con caminatas; `docs/enrutador.md`).
  - Margen empírico con 21 días grabados (`salgo.margen`, D-025), primera respuesta
    (`salgo.respuesta`), página (`salgo.pagina`) y comando único `python -m salgo`.
  - Perfil de demanda (`salgo.demanda`, D-026): el código está; hay 2 de los 5 días hábiles mínimos.
- Falta:
  - Días de demanda: llegan solos con el flujo diario o con el histórico de Kaggle.
  - Trasbordo troncal ↔ zonal en los pares y margen medido fuera de la troncal.
  - Escoger cualquier par en la página (D-018): hoy son los 6 trayectos de prueba, en dos horarios.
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
- **Histórico:** en Kaggle por semestres (`docs/historico_kaggle.md`, `scripts/kaggle_lotes.py`). Listo:
  mar-2023. 2020 y 2021 terminaron el 19-dic-2026 con huecos: 364 archivos por repetir (429, y un formato de
  2020 que el lector no entendía: D-028, ya corregido). Corriendo: 2026a y 2026b. En cola: la reparación y
  2022 a 2025, de 2 en 2 porque el servidor responde 429. Se publicará como dataset de Kaggle, fuera de git
  (D-024).
- Los totales del manifiesto que permitirían acotar celdas suprimidas quedan ocultos (D-024).
- El archivo del 17-dic-2026 parece publicado a medias (la mitad de validaciones en cada hora frente al
  16). El flujo diario lo reprocesa solo si TRANSMILENIO lo reemplaza.
- Con validaciones ya se pueden retomar la fase 2-A (demanda) y la 2-D (destino inferido), que estaban
  en pausa (D-017).

## Grabador del GTFS Realtime

- **Lanzador automático:** `.github/workflows/lanzar_oracle.yml`. Única corrida (manual, 19-dic-2026,
  12:00): `sin_cupo`. El horario de cada 30 min no se había disparado ni una vez a las 13:58
  [SIN CONFIRMAR por qué]; mientras tanto se lanza a mano con `gh workflow run lanzar_oracle.yml`.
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
  git. Para volver a grabar: `Enable-ScheduledTask -TaskName salgo-grabador`.
- `data/manifest_rt.json` entra a git desde el 18-dic-2026 (D-005, D-024).

## Siguiente

1. Lanzar la reparación de 2020a a 2021b (`scripts/kaggle_lotes.py --reparar … --lanzar`).
2. Terminar los lotes 2022 a 2026, revisarlos con `--reparar` y publicar el dataset.
3. Reintentar la máquina A1 en Oracle; al tenerla, etapa 3.
4. Terminar la fase 1: perfiles de demanda, margen, página y `python -m salgo`.
