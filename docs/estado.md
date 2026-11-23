# Estado (23-nov-2026)

- **Fase 0 cerrada en lo que depende del proyecto.** Entregable: `docs/fase0_datos.md`.
- **Grabador encendido** desde el 23-nov-2026 a las 13:18, como proceso suelto (`pythonw -m
  salgo.grabador`). **Se detiene si se reinicia el equipo** mientras no se registre la tarea programada
  (`scripts/registrar_tarea.ps1`).
- **Pruebas:** 25 pasan (`python -m pytest -q`).
- **Bloqueado:** validaciones TuLlave (403). Sin ellas no se pueden hacer la fase 2-A (demanda) ni la
  2-D (minería).
- **Pendiente de la fase 0:**
  - Muestra de 48 h del Realtime: se completa el 25-nov a las 13:18. Revisar con
    `python -m salgo.grabador --estado`.
  - Tamaño real de un día sellado (24-nov).
  - Esquema de las validaciones, si el autor consigue acceso.
- **Siguiente sesión:** fase 1 (enrutador RAPTOR, perfiles de demanda con salidas y página). Puede
  empezar ya: no depende de las validaciones.
- **Sin push.** Rama `main`.
