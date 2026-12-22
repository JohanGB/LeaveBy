# Fuentes

Estado al 23-nov-2026. Cada archivo descargado está en `data/manifest.json` (URL, fecha, bytes y
SHA-256), y la grabación del Realtime en `data/manifest_rt.json`.

## Datos

| Fuente | URL | Licencia (y dónde se leyó) | Estado |
|---|---|---|---|
| GTFS estático vigente | https://gtfs.transmilenio.gov.co/GTFS.zip | **CC BY-SA 4.0**: así figura el conjunto "Especificación GTFS (General Transport Feed Specification) - SITP" en Datos Abiertos Bogotá (API CKAN, modificado el 18-dic-2023), que enlaza los GTFS del portal ArcGIS. gtfs.transmilenio.gov.co no declara licencia, y el sitio de TRANSMILENIO tiene el pie "Todos los derechos reservados" | Descargado |
| GTFS estático, archivo de versiones | https://storage.googleapis.com/gtfs-estaticos/GTFS_AAAAMMDD.zip (y `GTFS-AAAA-MM-DD.zip`), listado en el portal ArcGIS | CC BY-SA 4.0 (el mismo conjunto del portal de Bogotá) | 169 versiones; 1 descargada |
| GTFS Realtime | https://gtfs.transmilenio.gov.co/{positions,alerts,tripupdates}.pb | No declarada. Se asume la misma del GTFS (CC BY-SA 4.0) **[SIN CONFIRMAR]** | Grabándose desde el 23-nov-2026, 13:18 |
| Validaciones diarias SITP | https://datosabiertos.bogota.gov.co/dataset/validaciones-diarias-sitp → https://storage.googleapis.com/validaciones_tmsa/validaciones_diarias.html | **CC BY 4.0** (`license_id` en la API CKAN del portal) | **Bloqueado (403)** |
| Validaciones mensuales por franja | https://datosabiertos.bogota.gov.co/dataset/validaciones-mensuales-del-sitp-por-franja-horaria | **CC BY-SA 4.0** (API CKAN) | Mismo bucket, bloqueado |
| Consolidado de salidas troncales por franja | https://datosabiertos.bogota.gov.co/dataset/consolidado-de-salidas-sistema-troncal-por-franja-horaria | **CC BY 4.0** (API CKAN) | 2 meses descargados (oct y nov de 2024) |
| Salidas diarias del sistema troncal | https://datosabiertos.bogota.gov.co/dataset/salidas-diarias-del-sistema-troncal | CC BY-SA 4.0 (API CKAN) | Mismo bucket, bloqueado |
| Capas ArcGIS de TRANSMILENIO | https://datosabiertos-transmilenio.hub.arcgis.com | "Se autoriza el uso, aprovechamiento y construcción de análisis con la información contenida, siempre y cuando se haga la siguiente cita textual: 'Fuente: TRANSMILENIO S.A: www.transmilenio.gov.co'" (texto del ítem) | Estaciones troncales descargadas |
| Lluvia, Open-Meteo | https://open-meteo.com (Archive, ERA5 y Previous Runs) | CC BY 4.0; gratis para uso no comercial; ERA5: Copernicus Climate Change Service | Muestra de nov-2024 |
| Encuesta de Movilidad 2023 | https://bogota.gov.co/mi-ciudad/movilidad/encuesta-de-movilidad-bogota-region-transporte-publico-y-viajes-pie | Por revisar | No descargada (solo contexto) |

**Cita obligatoria** en la página y el README: "Fuente: TRANSMILENIO S.A: www.transmilenio.gov.co";
"Datos meteorológicos: Open-Meteo.com (CC BY 4.0)".

## Hechos que usa el modelo

| Hecho | Fuente | Cita | Estado |
|---|---|---|---|
| Tarifa 2026 de $3.550, unificada (troncal, zonal, cable), desde el 14-ene-2026 | [Abecé de la tarifa 2026](https://bogota.gov.co/mi-ciudad/movilidad/tarifa-transmilenio-transmicable-y-transmizonal-2026-bogota) (9-ene-2026) | "A partir del 14 de enero de 2026 entrará en vigencia la nueva tarifa…"; "…será de $3.550" | **Verificado**, también en `fare_attributes.txt` |
| Trasbordos gratis dentro de 125 min, solo con tarjeta personalizada | Ídem | "los transbordos gratis en un tiempo de 125 minutos solo se pueden hacer con las tarjetas personalizadas" | **Verificado**; `transfer_duration=7500` en el GTFS |
| Evasión del 15,32 % (ene–sep 2023) | [El Espectador](https://www.elespectador.com/bogota/mas-del-84-de-los-usuarios-pagan-su-pasaje-en-transmilenio-segun-estudio-bogota/) (15-nov-2023) | "entre enero y el 30 de septiembre de 2023, el 15,32% de los usuarios ingresaron de forma irregular" | **Verificado** (fuente de prensa, no el estudio original) |
| Pradera: sentido oriente–occidente suspendido desde el 22-feb-2025 por una socavación; vagón 2 desde el 4-oct-2025; operación completa desde el 10-ene-2026; vagón 1: F23 y F51 (a Portal Américas), M51 y J23 (al Eje Ambiental y la Séptima) | [Bogotá.gov.co](https://bogota.gov.co/mi-ciudad/movilidad/transmilenio-bogota-estacion-pradera-retoma-operacion-con-vagon-1) (10-ene-2026) | "una socavación asociada a redes del acueducto"; "el 4 de octubre de 2025 se reanudó la operación del vagón 2" | **Verificado** |
| Las Aguas y Museo del Oro cerradas en 2024 y reabiertas el 12-ago-2024 | [Bogotá.gov.co](https://bogota.gov.co/mi-ciudad/movilidad/movilidad-en-bogota-en-servicio-estaciones-museo-del-oro-y-las-aguas) (13-ago-2024) | "habilitaron este 12 de agosto de 2024 el carril exclusivo… retomar las operaciones" | Reapertura **verificada**; **la fecha de cierre ("junio") no aparece** en la fuente: por verificar con las salidas de jun–ago 2024 |
| GTFS Realtime abierto al público | [Bogotá.gov.co](https://bogota.gov.co/mi-ciudad/movilidad/2026-11/transmilenio-conecta-la-operacion-del-sistema-con-tecnologia-bogota) (4-nov-2026); [TRANSMILENIO](https://www.transmilenio.gov.co/comunicaciones/noticias-de-transmilenio/comunicados-oficiales/datos-abiertos-tiempo-real-transmilenio-conecta-operacion-sistema-tecnologia-ciudad) (actualizada el 3-nov-2026) | "pone a disposición de la ciudadanía sus servicios bajo el estándar internacional GTFS Realtime" | **Verificado**. Ninguna de las dos páginas nombra los archivos, la frecuencia ni la licencia |
| Troncal Av. 68 prevista para 2027; metro con pasajeros hacia 2028; estaciones temporales en la Caracas | Fuentes del prompt (Publimetro 25-sep-2026; Infobae 10-mar-2026) | — | **Por verificar** (no afecta la fase 0). Av. 39 temporal sí aparece en el GTFS |
| Festivos (Ley 51 de 1983) | Paquete `holidays` (clase CO): 16-nov-2026 trasladado y 2-nov-2026 | — | Coincide con `calendar_dates` del GTFS para los días mirados; regla YAML en la fase 1 |

## Historial de posiciones de buses (buscado el 21-dic-2026)

TRANSMILENIO publica las posiciones solo en vivo. No se encontró un historial oficial en Datos Abiertos Bogotá, el
portal ArcGIS ni Kaggle. Hay archivos de terceros:

| Archivo | Qué trae | Sirve |
|---|---|---|
| [Fozzy3/parallel-computing-final](https://github.com/Fozzy3/parallel-computing-final) | Todas las posiciones, del 11 al 24-nov-2026, unos 3,7 GB. Sin licencia declarada; los datos son de TRANSMILENIO | **Sí, pero no se usa** (decisión del autor, 21-dic-2026). Suma 11 días que no grabamos (12 al 22-nov), dos de ellos sábados. El 20-nov le falta el pico de la mañana |
| [Aplicaciones-DATA/Proyecto-2-TransMilenio](https://github.com/Aplicaciones-DATA/Proyecto-2-TransMilenio) | Capturas de un piloto, en Google Drive | No: pide permiso de acceso |
| [bsalarconm/tm-gtfsrt](https://github.com/bsalarconm/tm-gtfsrt) | Código de un recolector que guarda en un Drive personal | No: no enlaza los datos |
| [s4mesag/tm-horarios](https://github.com/s4mesag/tm-horarios) | Pasos por tramo en ventanas de lunes a viernes, desde el 28-nov-2026 | No: no trae viaje ni parada |

**Contraste del primero con nuestra grabación** (23-nov-2026, 16:30 de Bogotá, dos capturas): de 12.735 buses, 12.670
(99,5 %) tienen la misma lectura en lo nuestro, y en todas coinciden viaje, parada y posición.

## Antecedentes (se citan; no se copia código)

- [transmilenio-mcp](https://github.com/PRestrepo2312/transmilenio-mcp)
- [bus-tracking](https://github.com/dieramirezma/bus-tracking)
- [tm-gtfsrt](https://github.com/bsalarconm/tm-gtfsrt)
- [dashboard-transmilenio](https://github.com/alertasletsmovil/dashboard-transmilenio). De su código solo
  se leyó el **patrón de nombres** de los zips de validaciones, para probar el acceso. Sus 10 corridas
  automáticas desde el 19-nov-2026 fallan: es la evidencia de la fecha del bloqueo.

Diferencia de este proyecto: probabilidad calibrada de llegar a tiempo, demanda pronosticada y
validación pública con prueba hacia adelante.
