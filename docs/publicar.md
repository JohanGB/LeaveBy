# Publicar el repositorio (lo hace el autor)

Pasos para que crees el repositorio público **LeaveBy**, hacer el primer push y activar el flujo diario de
validaciones (D-023). Claude no hace push ni crea el repositorio.

## 1. Lista de verificación de datos sensibles (justo antes del push)

Córrelos en PowerShell desde la raíz del proyecto. Cada comando dice lo que se espera ver.

```powershell
# 1. Nada sin confirmar en el árbol: lo que no esté en un commit no se sube, pero conviene saber qué es.
git status --short
#    Esperado: vacío.

# 2. Ningún PDF, zip, .env, sal, llave ni oficio versionado.
git ls-files | Select-String -Pattern '\.(pdf|zip|env|sal|pem|key|p12)$|oficio|privado|secreto|nube\.env$'
#    Esperado: nada (nube/nube.env.ejemplo no sale porque termina en .ejemplo).

# 3. Ni en la historia (tampoco los PROMPT_*.md, que son privados).
git log --all --name-only --format='' | Sort-Object -Unique | Select-String -Pattern '\.(pdf|zip|env|sal|pem|key)$|oficio|privado|PROMPT'
git log --all -p | Select-String -Pattern 'C:.Users.joh[a]n|seasond[a]ne' | Measure-Object | Select-Object -ExpandProperty Count
#    Esperado: nada, y 0. Si aparece PROMPT, la historia todavía no se ha limpiado: no hagas push.

# 4. Correos: solo el noreply de GitHub, radicacion@transmilenio.gov.co y los de OpenSSH.
git grep -nIE '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z.]{2,}' -- ':!nube/*.lock'
git log --all --format='%an <%ae> | %cn <%ce>' | Sort-Object -Unique
#    Esperado: autor y committer "Johan García <89744401+JohanGB@users.noreply.github.com>".

# 5. Cédula, teléfono, nombre del funcionario que firmó el oficio, IP pública o OCID reales.
git grep -nIiE 'c\.c\. *[0-9]|c[eé]dula *[0-9]|\+57|\b3[0-9]{9}\b|ocid1\.[a-z]+\.oc1\.[a-z-]+\.[a-z0-9]{20,}'  -- ':!docs/publicar.md'
#    Esperado: nada. Busca también a mano el nombre de quien firmó el oficio:
#    git grep -niI "<apellido del funcionario>"   -> nada.

# 6. Validaciones: en git solo agregados, y pasan la prueba de privacidad.
git ls-files data/ | Select-String -NotMatch '^data/(manifest\.json|manifest_rt\.json|publicado/validaciones/\d{4}/\d{2}/validaciones_[a-z]+_\d{8}\.(parquet|json))$'
#    Esperado: nada (o solo archivos que reconozcas).
python -m salgo.validaciones verificar data/publicado
python -m pytest -q
#    Esperado: "0 problemas" y todas las pruebas pasan. Revisa también que ningún manifiesto
#    publique un total que la regla de D-024 debía ocultar (lo hace el código; la prueba lo cubre).

# 7. Archivos sin seguimiento que podrían tener algo tuyo (no se suben, pero revísalos antes de un "git add .").
git status --short --ignored | Select-String '^\?\?|^!!' | Select-Object -First 40
#    El oficio y la copia de los prompts están en data/privado/ (ignorado); .vscode/ y PROMPT_*.md también.
```

Notas:
- Los `PROMPT_*.md` (tus instrucciones a Claude Code) no van al repositorio: traen la ruta de tu
  carpeta en Windows y un enlace sin revisar. Están en `.gitignore` y hay copia en
  `data/privado/prompts/`.
- La sección «Fuentes» del README dice «Proyecto personal de Johan García»: es tu nombre público.

## 2. Crear el repositorio y hacer el primer push

Con la CLI de GitHub (ya instalada en este equipo):

```powershell
gh auth status                       # si no hay sesión: gh auth login
gh repo create LeaveBy --public --description "¿A qué hora salgo? Probabilidad de llegar a tiempo en TransMilenio y SITP (Bogotá)" --source . --remote origin
git push -u origin main
```

O desde la web: *github.com → New repository*, nombre `LeaveBy`, **Public**, sin README, sin
`.gitignore` y sin licencia (ya existen en el repositorio). Luego:

```powershell
git remote add origin https://github.com/<tu-usuario>/LeaveBy.git
git push -u origin main
```

## 3. Activar Actions

1. En el repositorio: *Settings → Actions → General*.
   - **Actions permissions:** «Allow all actions» o, más estricto, «Allow actions created by GitHub»
     (el flujo solo usa `actions/checkout` y `actions/setup-python`).
   - **Workflow permissions:** puedes dejar «Read repository contents» como predeterminado: el flujo
     pide `contents: write` solo para su job.
2. Si proteges la rama `main` (*Settings → Branches*), permite que `github-actions[bot]` haga push o el
   commit diario fallará.
3. *Actions → Validaciones diarias → Run workflow* (deja la fecha vacía). La primera corrida baja los
   últimos 3 días de los cuatro componentes (~600 MB; unos 4–5 minutos, estimado con los 73 s por día
   medidos en el PC, sin medir aún en GitHub) y hace un commit con
   `data/publicado/validaciones/2026/12/`. Revisa el resumen del job: filas, celdas suprimidas y SHA-256.
4. Para reprocesar un día: *Run workflow* con `fecha = AAAA-MM-DD` y, si ya existe, `forzar = true`.
5. Desde ahí corre solo todos los días a las 14:17 UTC (09:17 en Bogotá). GitHub apaga los flujos
   programados de repositorios públicos tras 60 días sin actividad; el commit diario del bot cuenta.
   Si llega un correo de GitHub avisando que lo va a desactivar, basta con entrar y reactivarlo.

## 4. Ya decidido (D-024)

- Código con licencia **MIT** (`LICENSE`); los datos conservan la licencia de su fuente.
- Acciones fijadas por SHA. Para actualizarlas: `git ls-remote --tags https://github.com/actions/checkout.git`
  y cambiar el SHA y el comentario de versión.
- El histórico va como dataset público de Kaggle, no en git (`docs/historico_kaggle.md`).
