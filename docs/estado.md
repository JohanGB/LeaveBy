# Estado (19-dic-2026)

- **Fase 0 cerrada.** Entregable: `docs/fase0_datos.md`.
- **Nombre público:** LeaveBy (D-015). Paquete: `salgo`.
- **Pruebas:** 122 pasan (`python -m pytest -q`, 19-dic-2026).
- **Licencia del código:** MIT (D-024).
- **Sin push.** Rama `main`. El repositorio público lo crea el autor: `docs/publicar.md`.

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
- Falta:
  - Perfil de demanda por estación y cuarto de hora: espera los datos del flujo diario.
  - Primera respuesta con margen.
  - Página estática (`#salir`, `#estacion`, `#rutas`).
  - Comando único `python -m salgo`.
- Vacaciones escolares y días sin carro: sin fechas con fuente oficial todavía.

## Validaciones TuLlave (desbloqueadas el 18-dic-2026)

- TRANSMILENIO respondió la petición 2026-ER-71616 con el oficio 2026-EE-44599: los datos siguen
  publicados en https://validaciones.datosabiertos.transmilenio.gov.co (P-2 cerrada; D-023).
- Esquema real revisado con un día de troncal y uno de zonal: `docs/validaciones_datos.md`.
- `salgo.validaciones`: lectura por bloques sin cargar las columnas prohibidas, agregados por franja
  de 15 min, supresión de celdas con menos de 10, parquet + manifiesto con SHA-256 del crudo.
- **Diario:** `.github/workflows/validaciones_diarias.yml` (14:17 UTC). Empieza a correr cuando el
  autor publique el repositorio y active Actions.
- **Histórico:** `cuadernos/historico_validaciones.ipynb` en Kaggle (`docs/historico_kaggle.md`). No se
  ha corrido. Se publicará como dataset de Kaggle, fuera de git (D-024).
- Los totales del manifiesto que permitirían acotar celdas suprimidas quedan ocultos (D-024).
- El archivo del 17-dic-2026 parece publicado a medias (la mitad de validaciones en cada hora frente al
  16). El flujo diario lo reprocesa solo si TRANSMILENIO lo reemplaza.
- Con validaciones ya se pueden retomar la fase 2-A (demanda) y la 2-D (destino inferido), que estaban
  en pausa (D-017).

## Grabador del GTFS Realtime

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
- **Puente en el PC:** la tarea programada `salgo-grabador` sigue habilitada y grabando (estado
  "Running" el 18-dic). Hay 20 días sellados entre el 23-nov y el 17-dic (faltan 28-nov, 4, 5, 6 y
  10-dic) con 9–56 % de minutos con dato en 24 h, porque el equipo no está encendido todo el día.
  D-021 dice deshabilitarla (no borrarla) al terminar la etapa 3, que no ha ocurrido porque no hay
  máquina: `Disable-ScheduledTask -TaskName salgo-grabador`. Si se deshabilita antes, no se graba nada
  hasta que exista la máquina (el feed no tiene historia). **Decisión (19-dic-2026, delegada por el
  autor): se deja encendida** hasta que la máquina de Oracle grabe. Graba ~6 MB por día (dic-2026) y
  quedan ~10 GB libres; lo que no se graba no se recupera. Lo grabado está en `data/rt/`, fuera de git.
- `data/manifest_rt.json` entra a git desde el 18-dic-2026 (D-005, D-024).

## Siguiente

1. El autor publica el repositorio (`docs/publicar.md`) y revisa la primera corrida de Actions.
2. Un mes viejo del histórico en Kaggle, para medir tiempo y ver el formato de los `.csv`.
3. Reintentar la máquina A1 en Oracle; al tenerla, etapa 3.
4. Terminar la fase 1: perfiles de demanda, margen, página y `python -m salgo`.
