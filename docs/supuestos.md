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
| S-10 | Origen y destino se toman como cualquier andén de la estación; el tiempo para entrar o salir de la estación no se cuenta | El GTFS no trae tiempos de acceso | Fase 2-C: la verdad de terreno por repetición mide desde el andén; el acceso va al margen |
| S-11 | Caminata = distancia en línea recta × 1,3 a 4,5 km/h, entre paradas a menos de 300 m y entre andenes de una misma estación sin límite | Regla del prompt maestro; los andenes de una estación se conectan por dentro | Comparar con recorridos medidos en estaciones grandes (Portal 80, Ricaurte) |
| S-12 | Cambio de vehículo en el mismo andén: 60 s como mínimo | Bajar y volver a subir no es instantáneo | Fase 2-B: tiempos reales de trasbordo en el Realtime |
| S-13 | Solo los viajes del día de servicio; los del día anterior que pasan de medianoche no se usan | El sistema arranca hacia las 4:00 | Contar viajes con horas >= 24:00 que sirvan antes de las 5:00 |
| S-14 | `frequencies.txt` (TransMiCable) se expande a viajes cada `headway_secs` desde `start_time`, sin incluir `end_time` | La norma GTFS deja `end_time` exclusivo | Comparar con la operación publicada del cable |
| S-15 | Los viajes con horas vacías en alguna parada se descartan, no se interpolan | En el GTFS de dic-2026 no hay horas vacías (arrival_time nulas: 0) | Se cuenta en cada versión nueva |
| S-16 | Tarifa: se paga al entrar a una estación desde la calle o al subir a un bus fuera de estación; alimentadores gratis; trasbordo gratis dentro de la ventana con tarjeta personalizada | Aproximación de las reglas de TuLlave con `config/reglas/tarifa.yaml` | Contrastar con casos de la página de TRANSMILENIO |
| S-17 | Un bus pasa por una parada en el punto medio entre la última posición que la trae como próxima y la siguiente | `secuencia` marca la próxima parada (S-04); la cadencia es de 43 s | Fase 2-B: contrastar con la coordenada de la parada |
| S-18 | Quien llega al andén lo hace a una hora cualquiera, sin mirar cuándo pasa el bus | No hay datos de llegada de personas | No se puede comprobar con estas fuentes; es prudente |
| S-19 | El margen medido entre el 23-nov y el 18-dic vale para otras fechas | Es todo lo grabado | Repetir `python -m salgo.margen` cuando haya enero y calendario escolar normal |
