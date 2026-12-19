# Enrutador RAPTOR (fase 1)

`python -m salgo.enrutador --fecha AAAA-MM-DD --origen <stop_id> --destino <stop_id> --llegar HH:MM`
(o `--salir HH:MM`). Código: `src/salgo/enrutador.py`. Supuestos: S-10 a S-16 en `docs/supuestos.md`.

## Qué hace

- **Hacia atrás (`--llegar`)**: la salida más tardía desde el andén de origen para llegar al destino a
  más tardar a esa hora. Es la pregunta «¿a qué hora salgo?», sobre el **horario** del GTFS: todavía
  no tiene margen por atrasos ni por el tiempo de entrar a la estación.
- **Hacia adelante (`--salir`)**: la llegada más temprana saliendo a esa hora.
- Una opción por número de viajes (1, 2, 3…) cuando la de más viajes deja salir más tarde (o llegar
  antes): el usuario escoge entre menos trasbordos o más tiempo en casa.
- Costo con la tarifa y la ventana de trasbordo de `config/reglas/tarifa.yaml` (aproximación, S-16).

## Cómo se comprobó

- **Red hecha a mano** (`tests/test_enrutador.py`): tiempos calculables a ojo, cambio mínimo de 60 s en
  el borde (59 s no alcanza, 60 s sí), caminata de 200 m = 208 s, frecuencias del cable, viajes que se
  adelantan, servicio quitado por `calendar_dates`, costo con y sin ventana.
- **Propiedades sobre redes aleatorias** (hypothesis; 60 redes por prueba en la suite, 3.000 una vez a
  mano el 19-dic-2026 después de la corrección de abajo, todas pasan):
  - salir más tarde nunca hace llegar antes;
  - ningún trasbordo es más corto que su caminata ni que el cambio mínimo, y cada tramo empieza
    donde y después de que termina el anterior;
  - reordenar las filas de todos los archivos no cambia el resultado;
  - **la salida más tardía es exacta**: saliendo a esa hora se llega a tiempo y saliendo 1 s después ya
    no.
  - **coincide con una búsqueda exhaustiva** sin podas, en los dos sentidos.
- **Pares de prueba contra el horario oficial** (`tests/test_enrutador_real.py`, se salta si el GTFS
  no está convertido en el equipo): cada tramo de cada respuesta existe al segundo en `stop_times`, y
  una búsqueda por fuerza bruta de viajes directos nunca encuentra una salida más tardía que la del
  enrutador con un viaje.

## Error corregido (19-dic-2026)

La primera versión guardaba una sola hora por parada. Si a una parada se llegaba a pie igual o antes que
en bus, se borraba la llegada en bus y, con ella, las caminatas que salían de ahí: se perdían rutas
válidas. Las pruebas de ese día pasaron porque el caso es raro y porque comparaban las dos búsquedas
entre sí, y las dos tenían el mismo defecto. Ahora se llevan por separado la llegada en vehículo y la
hora en que se puede tomar otro. En los pares de abajo cambiaron dos filas: Las Aguas → Portal 80 (07:30)
permite salir 58 s más tarde, y Portal 80 → Pradera (18:30, 3 viajes) da otra ruta con la misma salida.

## Pares de prueba (horario, lunes hábil)

| Origen → destino | Llegar antes de | Viajes | Salida más tardía | Llega | Min | Costo | Rutas |
|---|---|---:|---|---|---:|---:|---|
| Portal 80 → Las Aguas | 07:30 | 1 | 06:29:45 | 07:27:53 | 58 | 3550 | J24 |
| Portal 80 → Las Aguas | 07:30 | 2 | 06:33:30 | 07:27:53 | 54 | 3550 | G22 + J24 |
| Portal 80 → Las Aguas | 07:30 | 3 | 06:42:00 | 07:30:00 | 48 | 3550 | G22 + F32 + J70 |
| Las Aguas → Portal 80 | 07:30 | 2 | 06:30:44 | 07:28:15 | 58 | 3550 | B74 + D10 |
| Portal 80 → Las Aguas | 18:30 | 1 | 17:19:00 | 18:25:23 | 66 | 3550 | J24 |
| Portal 80 → Las Aguas | 18:30 | 2 | 17:27:00 | 18:29:03 | 62 | 3550 | G22 + FL422 |
| Portal 80 → Las Aguas | 18:30 | 3 | 17:35:45 | 18:27:53 | 52 | 3550 | B10 + K23 + J74 |
| Las Aguas → Portal 80 | 18:30 | 2 | 17:32:44 | 18:26:00 | 53 | 3550 | B74 + D55 |
| Las Aguas → Portal 80 | 18:30 | 3 | 17:33:00 | 18:29:15 | 56 | 3550 | B70 + C30 + D21 |
| Pradera → Las Aguas | 07:30 | 1 | 07:02:18 | 07:29:00 | 27 | 3550 | J23 |
| Pradera → Las Aguas | 07:30 | 2 | 07:02:21 | 07:30:00 | 28 | 3550 | M51 + J70 |
| Las Aguas → Pradera | 07:30 | 1 | 06:58:45 | 07:24:55 | 26 | 3550 | F23 |
| Pradera → Las Aguas | 18:30 | 1 | 18:04:11 | 18:27:45 | 24 | 3550 | J23 |
| Las Aguas → Pradera | 18:30 | 1 | 17:58:30 | 18:28:47 | 30 | 3550 | F23 |
| Las Aguas → Pradera | 18:30 | 2 | 17:59:15 | 18:28:06 | 29 | 3550 | B70 + F51 |
| Portal 80 → Pradera | 07:30 | 2 | 06:26:41 | 07:24:43 | 58 | 3550 | LD800 + GK505 |
| Portal 80 → Pradera | 07:30 | 3 | 06:29:15 | 07:28:43 | 59 | 3550 | G22 + F32 + 5 |
| Pradera → Portal 80 | 07:30 | 2 | 06:21:05 | 07:27:30 | 66 | 3550 | J23 + D21 |
| Pradera → Portal 80 | 07:30 | 3 | 06:27:00 | 07:28:30 | 62 | 3550 | C154 + 539 + D22 |
| Portal 80 → Pradera | 18:30 | 2 | 17:14:45 | 18:28:06 | 73 | 3550 | H21 + F51 |
| Portal 80 → Pradera | 18:30 | 3 | 17:22:45 | 18:28:47 | 66 | 3550 | G22 + F32 + F23 |
| Pradera → Portal 80 | 18:30 | 2 | 17:18:35 | 18:29:15 | 71 | 3550 | 5 + D21 |
| Pradera → Portal 80 | 18:30 | 3 | 17:26:56 | 18:26:15 | 59 | 3550 | 5 + E32 + D22 |

GTFS 9c7d642863b9, lunes 2026-12-21; 1133 patrones.

«Salida» es la hora en que sale el bus del andén de origen; «Llega» es la llegada al andén (o a la
estación, tras caminar) del destino. Son tiempos de **horario**: la fase 2 los convierte en
probabilidad con los tiempos reales grabados. Carga de la red: ~22 s; cada búsqueda: < 1 s (PC del
autor).
