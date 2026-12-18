# Declaración de uso de IA

- **Claude (Anthropic)** escribió el código, las pruebas y la documentación de la fase 0 el
  23-nov-2026, a partir del prompt maestro que definió el autor (guardado fuera del repositorio).
- Los datos son públicos y se descargaron desde el equipo del autor con el script del proyecto. Cada
  archivo está en `data/manifest.json` con su SHA-256; la grabación del Realtime, en
  `data/manifest_rt.json`.
- Las cifras de `docs/fase0_datos.md` salen de `python -m salgo.fase0`, que se puede volver a correr.
  No hay cifras escritas a mano.
- Un agente auxiliar leyó las páginas oficiales citadas en `docs/fuentes.md` y devolvió las citas
  textuales.
- Verificación: 25 pruebas automáticas sin internet y contraste de la lectura de salidas con su
  "Total general".
- El autor responde por el contenido. No es un servicio oficial de TRANSMILENIO S.A.
