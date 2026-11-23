# Registro de decisiones

Formato: ID · fecha · decisión · motivo · estado. Las decisiones pendientes del autor van al final.

## Fase 0 (23-nov-2026)

**D-001 · El grabador empieza en la fase 0 y corre fuera de la sesión de IA.**
Se lanzó como proceso `pythonw` suelto el 23-nov-2026 a las 13:18. La tarea programada
(`scripts/registrar_tarea.ps1`) la registra el autor. Motivo: el feed no tiene historia. Estado:
vigente.

**D-002 · Lectura cada 30 s, alineada al reloj; alertas cada 5 min.**
Motivo: regla del prompt (no más rápido). El feed cambia cada 30–90 s, así que leer más seguido no
aportaría. El código rechaza intervalos menores de 30 s. Estado: vigente.

**D-003 · Qué se descarta.**
- Posiciones con más de 5 min de atraso frente a la hora de lectura (incluye las fantasmas).
- Posiciones con más de 5 min en el futuro y sin hora.
- Repetidas: misma hora de un vehículo ya guardado.

Cada descarte se cuenta en el registro de lecturas. Estado: vigente.

**D-004 · Estados de lectura y cobertura en tres clases.**
- Estados: `ok`, `congelado` (encabezado de más de 5 min o ninguna posición fresca), `error_http`,
  `error_red` y `error_formato`.
- Cobertura por minuto: `con_dato`, `feed_caido` y `sin_lectura`. Distingue "el feed falló" de "el
  equipo estaba apagado".

Una caída nunca se registra como cero buses. Estado: vigente.

**D-005 · Partes cada 5 min y sellado diario con SHA-256 en `data/manifest_rt.json` (versionado).**
`data/rt/` no se versiona: es pesado y es crudo. Un día sellado no se reescribe. Si hubo una caída
entre el sellado y el borrado de las partes, se verifica que las filas coincidan y se borran; si no
coinciden, las partes se apartan en `partes_huerfanas/`. Estado: vigente.

**D-006 · `tripupdates.pb` no se graba.**
Motivo: ~8 MB por lectura (≈23 GB/día) y solo un `delay` por viaje, sin paradas. Se puede revisar si
se quiere una muestra horaria. Estado: vigente.

**D-007 · No se redistribuyen datos crudos; se publican derivados con cita.**
Motivo: el GTFS y el Realtime no declaran licencia; las validaciones traen seudónimos de tarjeta.
`data/raw/`, `data/rt/` y `data/procesado/` están fuera de git; los manifiestos sí se versionan.
Estado: vigente. Antes de publicar se pregunta a TRANSMILENIO por la licencia del GTFS.

**D-008 · La versión de un GTFS es el SHA-256 del zip (12 caracteres).**
Motivo: `feed_version` vale siempre "1". Cada versión se convierte a parquet en
`data/procesado/gtfs/<versión>/`. Estado: vigente.

**D-009 · Validaciones: procesar en streaming a agregados y conservar el zip crudo solo de una muestra (propuesta).**
Motivo: 18 meses podrían ocupar 20–50 GB comprimidos y el disco tiene unos 22 GB libres. Se registrará
el SHA-256 de cada zip procesado aunque luego se borre, para poder rehacer la descarga. Esto es una
**excepción a "data/raw inmutable"** y se confirma con el autor cuando haya acceso a los datos. Estado:
propuesta.

**D-010 · Los tiempos se reconstruyen por ruta + parada + secuencia + hora, no por `trip_id`.**
Motivo: solo el 22,6 % de los `trip_id` troncales del Realtime existen en el GTFS (fase0_datos §2.3).
Estado: vigente para la fase 2-B.

**D-011 · Lluvia: pronóstico emitido antes del origen (Open-Meteo Previous Runs) para validar; ERA5 explícito como oráculo.**
Motivo: el `best_match` del archivo es idéntico al pronóstico del día 0, así que no es una
observación. Estado: vigente. En la fase 2 se buscará una estación del IDEAM como mejor oráculo.

**D-012 · Codificación de las salidas: Windows-1252, separador `;`, punto de miles.**
La lectura se valida contra la columna "Total general" (0 diferencias en oct y nov de 2024). Estado:
vigente.

**D-013 · Hora de Bogotá con desfase fijo UTC−5.**
Motivo: no hay horario de verano y Windows no trae la base de zonas horarias. Se instaló `tzdata` para
pyarrow. Estado: vigente.

**D-014 · Reutilizar el descargador de mercado-al-dia.**
Motivo: mismo autor y mismo estándar (idempotente, inmutable, versiones con sufijo `__AAAAMMDD`). Estado:
vigente.

## Pendientes del autor

**P-1 · Dónde corre el grabador (9.1).** Por defecto (a), el PC con tarea programada. Hoy corre como
proceso suelto: se detiene al reiniciar si no se registra la tarea.

**P-2 · Acceso a las validaciones.** Probar la consola de Google Cloud con su cuenta; si falla, hacer
una petición formal a TRANSMILENIO.

**P-3 · Nombre público del repositorio (9.2).** Propuestas: "salgo" o "LeaveBy".

**P-4 · Pares favoritos y horas (9.3)**, en `config/pares.yaml`.

**P-5 · Registro privado de viajes propios (9.4).**

**P-6 · Confirmar D-009** cuando haya validaciones.
