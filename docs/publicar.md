# Publicar el repositorio (lo hace el autor)

Pasos para crear el repositorio público **LeaveBy**, hacer el primer push y activar el flujo diario de
validaciones (D-023). Claude no hace push ni crea el repositorio.

## 1. Lista de verificación de datos sensibles (justo antes del push)

Correr en PowerShell desde la raíz del proyecto. Cada comando dice lo que se espera ver.

```powershell
# 1. Nada sin confirmar en el árbol: lo que no esté en un commit no se sube, pero conviene saber qué es.
git status --short
#    Esperado: sin "A"/"M" en archivos que no quiera publicar. OJO: docs/peticion_validaciones.md tiene
#    un cambio local sin commit con un correo a medio escribir ("joha."): NO lo agregue; descártelo con
#    git restore docs/peticion_validaciones.md   (o deje "[correo del autor]").

# 2. Ningún PDF, zip, .env, sal, llave ni oficio versionado.
git ls-files | Select-String -Pattern '\.(pdf|zip|env|sal|pem|key|p12)$|oficio|privado|secreto|nube\.env$'
#    Esperado: nada (nube/nube.env.ejemplo no sale porque termina en .ejemplo).

# 3. Ni en la historia.
git log --all --name-only --format='' | Sort-Object -Unique | Select-String -Pattern '\.(pdf|zip|env|sal|pem|key)$|oficio|privado'
#    Esperado: nada.

# 4. Correos: solo el noreply de GitHub, radicacion@transmilenio.gov.co y los de OpenSSH.
git grep -nIE '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z.]{2,}' -- ':!nube/*.lock'
git log --all --format='%an <%ae> | %cn <%ce>' | Sort-Object -Unique
#    Esperado: autor y committer "Johan García <89744401+JohanGB@users.noreply.github.com>".

# 5. Cédula, teléfono, nombre del funcionario que firmó el oficio, IP pública o OCID reales.
git grep -nIiE 'c\.c\. *[0-9]|c[eé]dula *[0-9]|\+57|\b3[0-9]{9}\b|ocid1\.[a-z]+\.oc1\.[a-z-]+\.[a-z0-9]{20,}'
#    Esperado: nada. Busque también a mano el nombre de quien firmó el oficio:
#    git grep -niI "<apellido del funcionario>"   -> nada.

# 6. Validaciones: en git solo agregados, y pasan la prueba de privacidad.
git ls-files data/ | Select-String -NotMatch '^data/(manifest\.json|publicado/validaciones/\d{4}/\d{2}/validaciones_[a-z]+_\d{8}\.(parquet|json))$'
#    Esperado: nada (o solo archivos que usted reconozca).
python -m salgo.validaciones verificar data/publicado
python -m pytest -q
#    Esperado: "0 problemas" y todas las pruebas pasan.

# 7. Archivos sin seguimiento que podrían tener algo suyo (no se suben, pero revise antes de un "git add .").
git status --short --ignored | Select-String '^\?\?|^!!' | Select-Object -First 40
#    El oficio está en data/privado/oficios/ (ignorado). PROMPT_VALIDACIONES_ACTIONS.md,
#    nube/oracle_formulario.md, data/manifest_rt.json y .vscode/ están sin seguimiento: decida si van.
```

Notas:
- Los `PROMPT_*.md` versionados traen la ruta de su carpeta en Windows (ruta local), su
  nombre y el correo noreply de GitHub (que ya va en cada commit). No traen correo personal ni cédula.
  Si no quiere publicar la ruta, sáquelos del índice antes del push: `git rm --cached PROMPT_*.md`,
  agréguelos a `.gitignore` y haga commit (siguen en la historia: para eso habría que reescribirla).
- La sección «Fuentes» del README dice «Proyecto personal de Johan García»: es su nombre público.

## 2. Crear el repositorio y hacer el primer push

Con la CLI de GitHub (ya instalada en este equipo):

```powershell
gh auth status                       # si no hay sesión: gh auth login
gh repo create LeaveBy --public --description "¿A qué hora salgo? Probabilidad de llegar a tiempo en TransMilenio y SITP (Bogotá)" --source . --remote origin
git push -u origin main
```

O desde la web: *github.com → New repository*, nombre `LeaveBy`, **Public**, sin README, sin
`.gitignore` y sin licencia (ya existen o se deciden aparte). Luego:

```powershell
git remote add origin https://github.com/<su-usuario>/LeaveBy.git
git push -u origin main
```

## 3. Activar Actions

1. En el repositorio: *Settings → Actions → General*.
   - **Actions permissions:** «Allow all actions» o, más estricto, «Allow actions created by GitHub»
     (el flujo solo usa `actions/checkout` y `actions/setup-python`).
   - **Workflow permissions:** puede dejar «Read repository contents» como predeterminado: el flujo
     pide `contents: write` solo para su job.
2. Si protege la rama `main` (*Settings → Branches*), permita que `github-actions[bot]` haga push o el
   commit diario fallará.
3. *Actions → Validaciones diarias → Run workflow* (deje la fecha vacía). La primera corrida baja los
   últimos 3 días de los cuatro componentes (~600 MB), tarda unos 5 minutos y hace un commit con
   `data/publicado/validaciones/2026/12/`. Revise el resumen del job: filas, celdas suprimidas y SHA-256.
4. Para reprocesar un día: *Run workflow* con `fecha = AAAA-MM-DD` y, si ya existe, `forzar = true`.
5. Desde ahí corre solo todos los días a las 14:17 UTC (09:17 en Bogotá). GitHub apaga los flujos
   programados de repositorios públicos tras 60 días sin actividad; el commit diario del bot cuenta.
   Si llega un correo de GitHub avisando que lo va a desactivar, basta con entrar y reactivarlo.

## 4. Decisiones pendientes antes o justo después de publicar

- **Licencia del código** (D-007 dejó la decisión para este momento): por ejemplo MIT o Apache-2.0
  para el código. Los datos derivados llevan la licencia de su fuente: validaciones CC-BY 4.0 con la
  cita del README; lo derivado del GTFS, CC BY-SA 4.0.
- **Fijar las acciones por SHA** en el flujo (`actions/checkout@<sha>`) en vez de `@v4`/`@v5`, si se
  quiere el máximo de seguridad de la cadena de suministro.
- **Histórico en git o fuera** (`docs/historico_kaggle.md`, ~240 MB por año de agregados).
