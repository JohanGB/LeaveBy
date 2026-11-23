# Supuestos

Fecha: 23-nov-2026. Cada supuesto dice cómo se comprueba. Si uno resulta falso, el cambio se registra
en `decisiones.md`.

| # | Supuesto | Por qué | Cómo se comprueba |
|---|---|---|---|
| S-01 | La hora del vehículo (`vehicle.timestamp`) es la hora real de la posición | Norma GTFS-RT | Comparar con el encabezado: va 54 s detrás en la mediana, coherente con el envío desde el bus |
| S-02 | Bogotá está en UTC−5 todo el año | No hay horario de verano desde 1993 | Fijo en `salgo.comun.BOGOTA` |
| S-03 | El reloj del equipo del autor está sincronizado | Windows sincroniza por NTP | El registro de lecturas guarda la hora local y la del encabezado del feed; se puede medir el desfase |
| S-04 | `stop_id` y `current_stop_sequence` del Realtime indican la parada actual o la próxima de la ruta | No viene `current_status` | Fase 2-B: contrastar la posición con la coordenada de la parada |
| S-05 | Ruta y parada son estables entre versiones del GTFS; los viajes no | Jaccard 0,99 en paradas, 0,74 en rutas y 0,27 en viajes en un mes | Se mide en cada versión nueva |
| S-06 | Una lectura cada 30 s basta para tiempos por tramo con ±30 s | Cadencia de 43 s por vehículo (mediana) | Error de la verdad de terreno declarado en la fase 2-C |
| S-07 | El consolidado de salidas está completo para las estaciones que trae | Cuadra con su "Total general" | Contraste con las validaciones del mismo mes, cuando existan |
| S-08 | El punto Open-Meteo (4,605; −74,053) representa la lluvia de la ciudad | No hay otro dato horario gratuito probado | Fase 2-A: varios puntos (norte, sur, occidente) o IDEAM |
| S-09 | El grabador ocupa 60–110 MB por día | 15,6 B por fila en las partes y unas 400.000 filas por hora pico | Primer día sellado (24-nov-2026) |
