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
Motivo: las validaciones traen seudónimos de tarjeta, y el Realtime no declara licencia. `data/raw/`,
`data/rt/` y `data/procesado/` están fuera de git; los manifiestos sí se versionan. Estado: vigente.

**Actualización (23-nov-2026):** el GTFS es **CC BY-SA 4.0** según Datos Abiertos Bogotá. Lo que se
publique derivado del GTFS (horarios, tiempos y la página) se publica con **CC BY-SA 4.0** y con la cita
"Fuente: TRANSMILENIO S.A: www.transmilenio.gov.co". El código puede llevar otra licencia (se decide
al publicar).

**D-008 · La versión de un GTFS es el SHA-256 del zip (12 caracteres).**
Motivo: `feed_version` vale siempre "1". Cada versión se convierte a parquet en
`data/procesado/gtfs/<versión>/`. Estado: vigente.

**D-009 · Validaciones: procesar en streaming a agregados y conservar el zip crudo solo de una muestra (propuesta).**
Motivo: 18 meses podrían ocupar 20–50 GB comprimidos y el disco tiene unos 22 GB libres. Se registrará
el SHA-256 de cada zip procesado aunque luego se borre, para poder rehacer la descarga. Esto es una
**excepción a "data/raw inmutable"** y se confirma con el autor cuando haya acceso a los datos. Estado:
confirmada por D-023 (el crudo se borra en el mismo job); lo de conservar una muestra cruda queda
anulado por D-024.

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

## Respuestas del autor (23-nov-2026)

**D-015 · Nombre público del repositorio: LeaveBy.**
El paquete de Python sigue siendo `salgo` (como en NowMarket / `mercado_al_dia`). Los comandos no
cambian. Estado: vigente.

**D-016 · El grabador corre en el PC del autor con tarea programada (opción a).**
El autor delegó la elección.
- Tarea `salgo-grabador` registrada el 23-nov-2026 a las 14:27: al iniciar sesión y cada 15 min.
- Probada: cuando el grabador ya corre, la instancia nueva sale con código 0 por el candado.
- **Huecos medidos el primer día:** el portátil, en batería, entró en suspensión moderna de 13:42:53 a
  13:48:45 y de 13:48:55 a 14:15:32 (eventos 506/507 de Kernel-Power).
- En batería la suspensión llega a los 5 min de inactividad; enchufado está en "nunca". No se cambió la
  configuración de energía.
- Regla práctica: **dejar el equipo enchufado**.

La opción (b), la nube, queda como respaldo si la cobertura en servicio baja del 80 %. Estado: vigente.

**D-017 · Validaciones: derecho de petición y, mientras tanto, perfiles con salidas.**
El autor tampoco puede listar el bucket con su cuenta de Google ("Se requieren permisos adicionales…
storage.objects.list"). No hay copias en Kaggle, Hugging Face ni Zenodo. Plan:
- (1) Petición a TRANSMILENIO: borrador en `docs/peticion_validaciones.md`.
- (2) La fase 1 hace el perfil de la estación con las **salidas** troncales de 2020–2024, rotulado
  "salidas, no entradas; datos hasta nov-2024".
- (3) La fase 2-A (demanda) y la 2-D (destino inferido) quedan en pausa hasta tener validaciones.
- (4) Se adelantan 2-B y 2-C en cuanto haya semanas grabadas.

Estado: vigente.

**D-018 · Sin pares favoritos fijos por ahora.**
El autor dice que sus viajes son muy variables. La página deja escoger cualquier par de estaciones; se
precalculan solo los pares de prueba. `config/pares.yaml` → `favoritos: []`. Estado: vigente; se revisa
en la fase 3.

**D-019 · El grabador no se queda en el PC del autor (23-nov-2026, 18:56).**
El autor no dejará el equipo encendido 8 semanas y no quiere una tarea programada interna.
La tarea `salgo-grabador` queda solo como puente hasta que exista el grabador en la nube; se borra
después (`Unregister-ScheduledTask salgo-grabador`). Opciones en la nube, por decidir (P-7):
(a) Oracle Cloud Always Free: 24/7, $0, pide tarjeta para verificar;
(b) GitHub Actions en un repositorio público: sin tarjeta, con relevo de trabajos de ~6 h, datos
cifrados antes de subirlos; zona gris de los términos de uso de Actions.
La cobertura se mide igual que hoy (registro de cada lectura y clases por minuto), más un resumen
diario. Estado: vigente; falta P-7.

**D-020 · Sin registro privado de viajes (9.4).**
La verdad de terreno de la fase 2-C es solo la "repetición" sobre posiciones grabadas: a qué hora pasó
cada bus por cada parada. Sin validación externa con viajes reales del autor; se declara como
limitación. Estado: vigente.

## Grabador en la nube (24-nov-2026)

**D-021 · El PC del autor no se deja encendido para ninguna etapa: toda grabación ocurre en Oracle.**
El autor creó la cuenta de Oracle Cloud Free Tier (región de casa `sa-bogota-1`, sin Pay As You Go),
el compartimento `salgo`, el bucket privado `salgo-rt`, el grupo dinámico por compartimento y la
política `salgo-respaldo`. Con eso P-7 queda resuelta: Oracle.
- La doble grabación PC + nube de 48 h (etapa 4 del plan del grabador en la nube) queda **anulada**. La
  reemplaza un **testigo independiente** en la misma máquina (D-022).
- La tarea de Windows `salgo-grabador` queda **deshabilitada, no borrada**, al terminar la etapa 3:
  `Disable-ScheduledTask -TaskName salgo-grabador` (la corre el autor).
- Los días que grabó el PC (23 y 24-nov) se conservan y sirven de referencia de perfil para el primer
  día de la nube (no de igualdad).

Estado: vigente.

**D-022 · Testigo independiente en la misma máquina (`salgo.testigo`) en vez de la doble grabación.**
- Código propio: no importa `salgo.grabador` ni `salgo.comun` (lo verifica una prueba). Descarga
  `positions.pb` con urllib cada 5 min (timer `*:0/5:10`, 10 s después de una lectura del grabador) y
  anota la hora, el SHA-256 y los pares (vehículo, hora del vehículo) comprimidos, en
  `/var/lib/salgo/testigo/muestras/<día>.jsonl`.
- `--comparar`: una muestra pasa si el grabador tiene una lectura a ±45 s con el mismo hash o, si
  no, si lo que el grabador sabía en su lectura `ok` más cercana coincide con Jaccard ≥ 0,98 (ambos
  con la ventana de frescura de ±5 min de D-003). Los fallos en ventanas de pruebas de falla
  declaradas quedan como `explicado`.
- `--perfil`: compara el primer día de la nube con los días del PC (23 y 24-nov) por franja de
  15 min, rutas y lecturas viejas. Busca diferencias mayores del 10 %, no igualdad.
- Cortesía con el feed: suma 1 lectura cada 5 min a las 10 del grabador (+10 %). Es temporal: se
  apaga al cerrar la aceptación de 48 h (`systemctl disable --now salgo-testigo.timer`) o se deja si
  el autor lo prefiere como verificación continua.

Estado: vigente.

## Validaciones TuLlave (18-dic-2026)

**D-023 · Validaciones diarias en GitHub Actions; histórico en Kaggle; nada en el PC del autor.**
- Las **validaciones diarias** se procesan en **GitHub Actions** (servidores estándar, gratis en
  repositorio público), una vez al día. El **histórico** se procesa aparte en un cuaderno de **Kaggle**
  (o Colab), por meses. El **grabador GTFS-RT** sigue pendiente de Oracle (D-021 no cambia para el
  tiempo real).
- Nada de esto corre en el PC del autor.
- **Privacidad (regla dura):** `Numero_Tarjeta` (hash SHA-256), `Dispositivo`, `ID_Vehiculo`, saldos y
  `Fecha_Clearing` **nunca** se guardan ni se publican. Solo se publican conteos agregados. Ninguna
  celda publicada puede tener menos de **10** validaciones: si tiene menos, se suprime (se deja vacía y
  se marca), para no permitir reidentificar viajes de una persona en estaciones o franjas poco usadas.
  El ZIP crudo se borra en el mismo job.
- Con esto D-009 queda confirmada en la práctica: el crudo no se conserva; se anota su SHA-256 en el
  manifiesto de cada día.

Estado: vigente (18-dic-2026).

**D-024 · Decisiones de cierre de las validaciones (18-dic-2026; el autor las delegó).**
- **Totales del manifiesto:** un total (por fecha o del archivo) se publica solo si, con las celdas
  publicadas, deja a cada celda suprimida en todo el intervalo [1, 9]: con k celdas suprimidas que
  suman r, si y solo si k + 8 ≤ r ≤ 9k − 8 (comprobado por enumeración exhaustiva hasta k = 4). Si no,
  queda en `null` y se explica en `totales_ocultos`. Motivo: el troncal del 17-dic traía 15 filas del
  18-dic en pocas celdas suprimidas; publicar "15" las acotaba. Rige también para el resumen del job,
  que es público.
- **Zonal y dual se quedan en parada × 15 min**, como dice D-023, aunque la supresión oculte cerca de la
  mitad del zonal. No se agrega otra vista (por hora o por ruta): restada de las celdas de 15 min
  despejaría celdas suprimidas, y evitarlo exige supresión cruzada entre jerarquías, que no está hecha.
  Para que la pérdida se vea, cada manifiesto trae `validaciones_visibles` por fecha.
- **Histórico fuera de git:** ~240 MB de agregados por año. Se publica como dataset público de Kaggle
  (donde se procesa), con su enlace en el README. En git va solo lo del flujo diario; se revisa si el
  repositorio pasa de 1 GB.
- **Licencia del código: MIT** (`LICENSE`). Los datos derivados conservan la de su fuente (D-007).
- **Acciones del flujo fijadas por SHA** (checkout v7.0.1 y setup-python v7.1.0, comprobado en su
  `action.yml` que aceptan las entradas usadas).
- **Muestras crudas borradas** el 18-dic-2026: traían `Numero_Tarjeta` y D-023 prohíbe guardarlo. Sus
  SHA-256 quedan en `data/manifest.json`. Reemplaza lo de D-009 sobre conservar una muestra cruda.
- **Archivos que entran al repositorio:** `data/manifest_rt.json` (D-005 dice que se versiona) y
  `nube/oracle_formulario.md` (revisados: sin correo, IP, OCID ni llaves). `.vscode/` queda ignorado.
- **Los `PROMPT_*.md` salen del repositorio y de su historia local** antes del primer push: traen la
  ruta de la carpeta del autor y un enlace sin revisar, y no le sirven a quien lee el código. Copia en
  `data/privado/prompts/`; respaldo del repositorio anterior en `data/privado/respaldo_git/`.
- **La petición** (`docs/peticion_validaciones.md`) se queda como plantilla con los datos personales
  entre corchetes; el correo del autor no va en ningún archivo.

Estado: vigente.

## Fase 1 (19-dic-2026)

**D-025 · Margen empírico de la primera respuesta (`salgo.margen`, `salgo.respuesta`).**
- Margen = por cada bus, (razón p90 − 1) × tiempo en el bus + espera p90 de esa ruta (la general de la
  franja si la ruta tiene menos de 200 intervalos o 3 días). Sumar los p90 es prudente a propósito.
- La página **no promete una probabilidad**: eso exige la «repetición» de la fase 2-C.
- Solo se responden rutas con todos los buses troncales: es lo único medido.
- Mínimos: 3 días y 200 bloques por tipo de día y franja. El sábado no alcanza (1 día): no se responde.
- Los 5 últimos días grabados no entran en el cálculo. En ellos el recorrido cubrió 87–90 % y la espera
  78–88 % (meta 90 %): **la espera se queda corta** y la página lo dice.

Estado: vigente.

**D-026 · Perfil de demanda: mínimo 5 días del mismo tipo para la mediana y 20 para el p90.**
Con menos, la página dice cuántos días faltan en vez de mostrar una cifra. Estado: vigente.

**D-027 · El histórico se baja con 2 lotes de Kaggle a la vez, no 5.** Con 5, el servidor de TRANSMILENIO
respondió 429. Es más lento, pero no deja huecos ni abusa de un servicio público. Estado: vigente.

**D-028 · Archivos de 2020 con la hora rotulada « UTC» y con el día repetido (`salgo.validaciones`).**
- El sufijo « UTC» es falso: es hora de Bogotá (evidencia en `docs/validaciones_datos.md` §3.1). Se quita y
  no se corre la hora.
- Si el archivo trae el día dos veces, una por formato, se cuenta **una** copia: la de más filas. Solo se
  quita la otra si al menos el 95 % está contenido en ella y sobran filas por menos del 1 % de la mayor. Si
  no, `error_calidad`: no se adivina.
- Un archivo con más del 2 % de fechas ilegibles (y más de 100) ya no se publica. Antes se publicaba a medias.
- Zonal y dual de enero y febrero de 2020 no traen `Tipo_Tarifa`: se publican con la tarifa «(sin dato)».
- El cable no se pide antes de marzo de 2024: no existe y gastaba solicitudes.

Estado: vigente.

**D-029 · Días con problemas en el histórico: se descartan los vacíos y los que no traen dato útil; los parciales se usan.**
- En un día `parcial` faltan operadores completos, pero los que están vienen en su nivel normal: sirven para sus
  paradas. No sirven para el total del componente ni para una parada que atienda un operador ausente (los códigos
  están en `config/reglas/calidad_historico.yaml`). En troncal no hay días parciales.
- El perfil de demanda usa los últimos 182 días: alcanza para el p90 y no mezcla años con otra demanda.

Estado: vigente.

**D-030 · Nada del proyecto corre en segundo plano en el PC del autor (21-dic-2026).** Lo programado vive en GitHub
Actions. Sin máquina en la nube no se graba el GTFS Realtime y esos días no se recuperan: las validaciones cuentan
entradas, no posiciones de buses. El margen queda con los 21 días ya grabados. Estado: vigente.

**D-031 · La página lleva la red adentro y calcula en el navegador (`salgo.red_web`, `enrutador.js`).**
- Cumple D-018 (cualquier par). Precalcular 143 × 142 pares por cada hora no era viable; la red troncal y dual
  de un día pesa cerca de 1 MB con la página y cada cambio responde en milisegundos.
- `enrutador.js` repite la lógica de `enrutador.py` y `respuesta.py`. Una prueba compara los dos resultados
  exactos en redes al azar y en la red real: si cambia uno, hay que cambiar el otro.
- Alimentadores y zonales no van en la página: son 8 millones de filas de horario. Se consultan por comando.

Estado: vigente.

**D-032 · El margen se mide por servicio: troncal, dual, alimentador y zonal (amplía D-025).**
- Mismo método, mismos mínimos y misma comprobación en los 5 últimos días. No se mezclan servicios.
- Comprobación en día hábil (meta 90 %): recorrido 80–92 % en zonal, 87–93 % en dual y 76–93 % en alimentador;
  espera 79–93 %, 75–86 % y 83–89 %. Como en la troncal, **queda corto** en varias franjas.
- El complementario, el especial y el cable no tienen margen: las rutas que los usan no se ofrecen.
- Lo medido de cada día se guarda en `data/procesado/margen_dias/`; se vuelve a medir solo si cambian los
  datos, el GTFS o el código de la medición.

Estado: vigente.

**D-033 · La respuesta baja el límite de llegada sin saltarse ninguna (corrige la primera versión).**
La versión del 21-dic bajaba el límite de golpe, según el margen de las opciones que veía, y se brincaba salidas
mejores. En 298 consultas al azar, 61 cambiaban al bajar de minuto en minuto, con una diferencia de hasta 31
minutos. Ahora el límite baja a la última llegada encontrada menos un segundo. En 12 consultas coincidió con
revisar todos los segundos. Estado: vigente.

## Pendientes del autor

**P-1 · ~~Dónde corre el grabador~~** → D-016.

**P-2 · ~~Enviar la petición de validaciones~~** → resuelta (18-dic-2026).
- Petición enviada el 24-nov-2026; radicado de entrada **2026-ER-71616**.
- Respuesta: oficio **2026-EE-44599** de la Dirección de TIC de TRANSMILENIO S.A. (fechado 2-dic-2026,
  radicado 17-dic-2026, notificado por correo certificado el 18-dic-2026). Dice que los conjuntos
  siguen publicados y se pueden consultar y descargar en:
  - Portal: https://datosabiertos-transmilenio.hub.arcgis.com/
  - Validaciones diarias: https://validaciones.datosabiertos.transmilenio.gov.co/validaciones_diarias.html
  - Validaciones mensuales por franja: https://validaciones.datosabiertos.transmilenio.gov.co/validaciones_mensuales.html
  - Salidas mensuales troncal: https://validaciones.datosabiertos.transmilenio.gov.co/salidas_mensuales.html
- El PDF del oficio trae datos personales: se guarda fuera de git en
  `data/privado/oficios/2026-EE-44599.pdf`, SHA-256
  `15c9d199494e0f1eaef5f7241f6e26f3a89fb0811a3b72cc01b7cc5f1090bb4b`.
- Acceso comprobado sin usuario ni clave el 18-dic-2026. Decisión que sigue: D-023.

**P-3 · ~~Nombre del repositorio~~** → D-015 (LeaveBy).

**P-4 · ~~Pares favoritos~~** → D-018 (ninguno fijo por ahora).

**P-5 · ~~Registro privado de viajes propios~~** → D-020 (no).

**P-6 · ~~Confirmar D-009~~** → D-023 (el crudo se borra en el mismo job; queda su SHA-256).

**P-7 · ~~Dónde graba la nube~~** → D-021 (Oracle Always Free, región `sa-bogota-1`).
