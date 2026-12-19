# El grabador en Oracle Cloud (Always Free)

El grabador del GTFS Realtime (`python -m salgo.grabador`) deja de depender del PC: corre 24/7 en una
máquina gratuita de Oracle, con respaldo diario a un bucket privado y avisos por correo si algo falla
(decisión D-019).

- **Parte A** (pasos 1 a 7): lo que solo usted puede hacer, porque necesita su cuenta y su tarjeta.
  Toma unos 30 a 45 minutos.
- **Parte B**: cómo está armado y los comandos del día a día.
- **Parte C**: problemas y recuperación.
- **Parte D**: costos.

> Nunca le voy a pedir contraseñas ni datos de la tarjeta: no los necesito. La IP de la máquina, la
> ruta de la llave y las URL de aviso van en `%USERPROFILE%\.salgo\nube.env`, en su PC. Ese archivo
> nunca va a git.

---

## Parte A · Lo que hace usted

### Paso 1 · Crear la cuenta de Oracle Cloud Free Tier

1. Entre a <https://signup.cloud.oracle.com/> y cree la cuenta con su correo.
2. **Tarjeta:** Oracle la pide solo para verificar que usted es una persona. Puede hacer un cobro de
   verificación pequeño y temporal, que se reversa. Con los recursos *Always Free* no cobra nada.
   - **No acepta** tarjetas virtuales de un solo uso, tarjetas prepago ni tarjetas débito que piden
     PIN. Use una tarjeta de crédito (o débito sin PIN) a su nombre.
3. **Región de casa (home region): elíjala con cuidado.**
   - Escoja **Colombia Central (Bogotá)** si aparece. Si no aparece, escoja la más cercana: Querétaro
     (México), Santiago (Chile) o São Paulo (Brasil). Así la latencia con el feed de TRANSMILENIO es
     baja.
   - ⚠️ **La región de casa NO se puede cambiar después.** Los recursos gratuitos solo existen en esa
     región: una máquina creada en otra región cobra.
4. Al terminar queda en una **prueba gratuita de 30 días** con créditos. No hace falta usarlos. Al
   terminar la prueba, los recursos *Always Free* siguen gratis. Una sola trampa: si al final de la
   prueba hay más de 20 GB en Object Storage, Oracle borra **todos** los objetos. El respaldo queda
   muy por debajo (unos 4 a 6 GB en 8 semanas) y el PC guarda siempre la copia completa.

### Paso 2 · ¿Pasar la cuenta a "Pay As You Go"? (la decisión es suya)

**El riesgo real.** Oracle puede *recuperar* (reclaim) una máquina Always Free que considere inactiva.
Lo es cuando, durante 7 días, se cumplen las tres condiciones:
- el percentil 95 de la CPU está por debajo del 20 %;
- el uso de red está por debajo del 20 %;
- en las máquinas A1, la memoria está por debajo del 20 %.

El grabador es eficiente: lee unos 590 KB cada 30 s y casi no usa CPU. **Por eso cumple las tres
condiciones.**

- ⚠️ **Oracle puede recuperar recursos inactivos de cuentas gratis sin aviso previo.** No cuente con
  un correo antes: la máquina puede desaparecer de un día para otro. Por eso existen el respaldo
  diario al bucket y la Parte C.
- Si llega el correo de Oracle sobre inactividad, ese mismo correo dice que **pasar la cuenta a Pay As
  You Go evita la recuperación**.

| | Quedarse en Always Free | Pasar a Pay As You Go (PAYG) |
|---|---|---|
| Costo de los recursos Always Free | USD 0 | USD 0 (siguen siendo gratis) |
| Recuperación por inactividad | Posible, **sin aviso previo** | Evitada: lo dice el propio correo de Oracle sobre inactividad |
| Riesgo de cobro | Ninguno: lo que no es gratis no se puede crear | Si alguien crea algo pago por error, se cobra. Lo evitan las cuotas y el presupuesto de abajo |
| Tarjeta | Solo verificación | Queda como medio de pago. **Al pasar a PAYG, Oracle hace una retención o cargo cercano a USD 100** (artículo propio de Oracle sobre el cambio), que luego libera. Mismas reglas de tarjeta del paso 1 |
| Si recuperan la máquina | Se pierden horas de grabación, no datos: está el respaldo en el bucket y en el PC, y `instalar.sh` rearma todo en menos de 30 min (Parte C) | — |

**Mi recomendación:** PAYG, con el presupuesto y las cuotas de abajo, si le parece aceptable tener la
tarjeta como medio de pago bajo esos controles y la retención de unos USD 100 al cambiar. Si no,
quédese en Always Free: el respaldo y la reinstalación rápida hacen que una recuperación cueste horas
de grabación, no datos. Pero como puede llegar sin aviso, el hueco dura hasta que usted lo note: el
aviso de healthchecks (paso 6) es lo que se lo dice.
**No se hace trampa:** nada de rellenar CPU o memoria para parecer activo, porque eso engaña al
proveedor.

Si elige PAYG:
1. Menú ☰ → **Billing & Cost Management** → **Upgrade and Manage Payment** → *Pay As You Go*.
2. **Presupuesto con alerta:** *Billing & Cost Management* → **Budgets** → *Create Budget*.
   - Compartimento: el raíz (*root*).
   - Monto mensual: **USD 1**.
   - Reglas de alerta: *Actual spend* al **1 %** (USD 0,01) y al **100 %**, a su correo.
   - Así cualquier centavo de gasto le llega como correo.
3. **Cuotas para no salir del nivel gratis:** *Governance & Administration* → **Quota Policies** →
   *Create*, en el compartimento raíz. Copie estas líneas:
   ```
   zero compute-core quotas in tenancy
   set compute-core quota standard-a1-core-count to 2 in tenancy
   set compute-core quota standard-e2-micro-core-count to 2 in tenancy
   set compute-memory quota standard-a1-memory-count to 12 in tenancy
   ```
   - Los nombres vienen de la documentación oficial de *Compute Quotas* (revisada el 23-nov-2026).
   - Después de guardarlas, revise en *Governance* → **Limits, Quotas and Usage** que A1 permita 2 OCPU
     y 12 GB, que E2.1.Micro permita 2, y que todo lo demás de cómputo quede en 0.
   - Si la consola rechaza la primera línea, deje solo las tres `set` y avíseme.

### Paso 3 · Llave SSH y máquina

**3.1 La llave (en PowerShell, en su PC):**
```powershell
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\salgo_oracle" -C salgo-oracle
```
La frase de paso tiene dos opciones:
- **Dejarla vacía.** Es lo más simple, y la llave queda protegida por su cuenta de Windows.
- **Ponerle una frase.** Los scripts corren sin preguntar, así que hay que cargar la llave en el
  agente una vez. En PowerShell como administrador:
  ```powershell
  Get-Service ssh-agent | Set-Service -StartupType Automatic; Start-Service ssh-agent
  ssh-add "$env:USERPROFILE\.ssh\salgo_oracle"
  ```

**3.2 Compartimento:** menú ☰ → **Identity & Security** → **Compartments** → *Create Compartment*.
Nombre `salgo`, padre el raíz. La máquina vive ahí: así el permiso del paso 4 vale para cualquier
máquina de ese compartimento, también si hay que recrearla.

**3.3 La máquina:** menú ☰ → **Compute** → **Instances** → elija el compartimento **`salgo`** a la
izquierda → *Create instance*.
| Campo | Valor |
|---|---|
| Name | `salgo-grabador` |
| Compartment | `salgo` |
| Image | **Canonical Ubuntu 24.04** (la normal, no "Minimal") |
| Shape | *Ampere* → **VM.Standard.A1.Flex**, **1 OCPU** y **6 GB** de memoria (aparece "Always Free-eligible") |
| Networking | *Create new virtual cloud network* y *public subnet*; **Assign a public IPv4 address**: sí |
| Add SSH keys | *Upload public key files (.pub)* → `salgo_oracle.pub` (de `%USERPROFILE%\.ssh\`) |
| Boot volume | *Specify a custom boot volume size*: **50 GB** |

- **"Out of host capacity":** no hay A1 libres en ese momento.
  - Pruebe otro *Availability domain* si la región tiene varios; Bogotá tiene uno solo.
  - Si no, reintente más tarde. Suele haber cupo de madrugada.
- **Plan B:** forma **VM.Standard.E2.1.Micro** (AMD x86_64, 1 GB). El grabador está hecho para caber
  ahí: en esa máquina el límite del servicio baja a 600 MB y la swap es de 1 GB. El lock de versiones
  trae hashes para las dos arquitecturas.
- Cuando la máquina esté *Running*, copie la **Public IP address** (botón *Copy*). Va en `nube.env`
  (paso 5), nunca en git.

**3.4 Lista de seguridad (firewall de Oracle):**
1. Entre a *Networking* → *Virtual cloud networks* → su VCN → *Security Lists* → *Default Security List*.
2. En **Ingress rules** debe quedar solo TCP **22** (más las de ICMP que trae por defecto). Si hay otra
   regla de entrada, bórrela.
3. Las reglas de salida déjelas como están: la máquina misma limita la salida a HTTPS, NTP y los
   servicios de Oracle, con su propio firewall.

### Paso 4 · Bucket privado y permiso de la máquina (instance principal)

**4.1 Bucket:** menú ☰ → **Storage** → **Buckets** → *Create Bucket*.
| Campo | Valor |
|---|---|
| Bucket name | `salgo-rt` |
| Default storage tier | **Standard** |
| Auto-tiering, versioning, events | **No** (versioning duplicaría el espacio) |
| Encryption | *Encrypt using Oracle managed keys* |

El bucket nace **privado**: no lo cambie. Anote el **namespace**: menú de perfil (arriba a la
derecha) → *Tenancy* → **Object storage namespace**.

**4.2 Grupo dinámico** (identifica a la máquina sin llaves guardadas en disco):
1. Menú ☰ → **Identity & Security** → **Domains** → *Default* → **Dynamic groups** → *Create*.
2. Nombre: `salgo-grabador`.
3. Regla **por compartimento**, no por instancia: así sobrevive si la máquina se recrea. Pegue el OCID
   del compartimento `salgo` (*Identity* → *Compartments* → `salgo` → *Copy*):
   ```
   instance.compartment.id = 'ocid1.compartment.oc1..…'
   ```
   El OCID va solo en la consola; no lo copie a ningún archivo del proyecto.

**4.3 Política:** **Identity & Security** → **Policies**, en el compartimento **raíz** → *Create Policy*.
- Nombre: `salgo-respaldo`.
- *Show manual editor* y copie. Lleva el prefijo del dominio `Default`, que es como lo acepta la
  consola en las cuentas con dominios de identidad:
  ```
  Allow dynamic-group 'Default'/'salgo-grabador' to manage objects in tenancy where target.bucket.name = 'salgo-rt'
  ```
- Dice `in tenancy` porque el bucket está en el compartimento raíz.

Cualquier máquina del compartimento `salgo` queda con permiso para leer, escribir y borrar objetos
**solo en ese bucket**. El respaldo borra únicamente lo que ya está verificado en su PC (Parte B).

### Paso 5 · `nube.env` en su PC

En PowerShell, desde la carpeta del proyecto:
```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.salgo" | Out-Null
Copy-Item nube\nube.env.ejemplo "$env:USERPROFILE\.salgo\nube.env"
notepad "$env:USERPROFILE\.salgo\nube.env"
```
Llene:
- `SALGO_NUBE_IP` (paso 3.3);
- `SALGO_NUBE_LLAVE` (la ruta a `salgo_oracle`, sin `.pub`);
- `SALGO_OCI_BUCKET=salgo-rt`;
- `SALGO_OCI_NAMESPACE` (paso 4.1);
- `SALGO_OCI_REGION=sa-bogota-1` (ya viene en la plantilla).

Pruebe la conexión. La primera vez pregunta si confía en la máquina: responda `yes`.
```powershell
ssh -i "$env:USERPROFILE\.ssh\salgo_oracle" ubuntu@LA_IP "uname -a"
```

### Paso 6 · Avisos por correo (opcional, gratis, sin tarjeta)

1. Cree una cuenta en <https://healthchecks.io/> (plan *Hobbyist*: gratis, 20 chequeos).
2. Cree un chequeo `salgo-grabador`: **Period 5 minutes**, **Grace 15 minutes**. Copie su *Ping URL* en
   `SALGO_HC_URL`.
3. Opcional: un segundo chequeo `salgo-resumen` con **Period 1 day** y **Grace 2 hours**, en
   `SALGO_HC_RESUMEN_URL`.
4. El correo de alerta llega a la dirección de la cuenta (integración *Email*, ya activa).

Así funcionan los avisos:
- El vigilante hace un ping cada 5 min si todo está bien, y un `/fail` con el motivo si algo falla.
- Si la máquina muere, los pings dejan de llegar y healthchecks avisa solo, a los 15 min de gracia.
- El resumen diario (06:00 de Bogotá) envía la cobertura de ayer. Solo se marca como falla, y le
  escribe, si la cobertura en servicio fue menor del 99 %.

Las URL llevan un token: van solo en `nube.env`. Sin cuenta, todo queda en el journal de la máquina y
`scripts\estado_nube.ps1` lo muestra.

### Paso 7 · Avíseme

Escríbame "la máquina está lista", y si creó o no la cuenta de healthchecks. Desde ahí sigo yo por SSH
(Parte B): despliego, corro las pruebas en la máquina, la pongo a grabar y hago las pruebas de fallas.

---

## Parte B · Cómo está armado

**Esta cuenta (la creó el autor el 24-nov-2026):**
| Pieza | Valor |
|---|---|
| Región de casa | `sa-bogota-1` (Colombia Central, Bogotá). Free Tier, sin Pay As You Go |
| Compartimento | `salgo` (la máquina vive ahí) |
| Máquina | `salgo-grabador`: Ubuntu 24.04, VM.Standard.A1.Flex 1 OCPU / 6 GB (aarch64), arranque 50 GB, VCN `salgo-vcn` con subred pública, IP pública efímera |
| Bucket | `salgo-rt`: privado, Standard, sin versionado, en el compartimento raíz. Namespace: en `nube.env` |
| Grupo dinámico | `salgo-grabador` (dominio *Default*), regla `instance.compartment.id = '<OCID del compartimento salgo>'` |
| Política | `salgo-respaldo` (raíz): `Allow dynamic-group 'Default'/'salgo-grabador' to manage objects in tenancy where target.bucket.name = 'salgo-rt'` |

Los OCID, la IP y el namespace no van en git: viven en la consola de Oracle y en
`%USERPROFILE%\.salgo\nube.env`.

```
            cada 30 s                              cada hora y al sellar un día
 feed TM ─────────────► grabador (systemd) ──► /var/lib/salgo/data ─────────────► bucket privado salgo-rt
 (positions.pb,          salgo-grabador         rt/partes/<día>/ (cada 5 min)      dias/<tipo>/<día>.parquet
  alerts.pb)             .service               rt/<tipo>/<día>.parquet (sellado)  manifest_rt.json
                              │                 manifest_rt.json                    en_curso/<día>/*.tar
                              │ latido 30 s            ▲      │
                              ▼                        │      │ scp (cuando usted quiera)
                         vigilante (cada 5 min) ─► healthchecks.io ─► correo        ▼
                                                             PC: data\rt_nube\ (espejo verificado)
                                                                 data\procesado\rt_unido\ (PC ∪ nube)
```

| Pieza | Archivo | Qué hace |
|---|---|---|
| Grabador | `src/salgo/grabador.py`, `nube/salgo-grabador.service` | El mismo del PC. `Restart=always`, `MemoryMax=700M`, sistema de solo lectura salvo la carpeta de datos |
| Vigilante | `src/salgo/vigilante.py`, `nube/salgo-vigilante.timer` | Cada 5 min: latido, lectura ok en 3 min, disco < 3 GB, reloj > 2 s, memoria, `error_formato`, respaldo atrasado |
| Respaldo | `src/salgo/respaldo.py`, `nube/salgo-respaldo.{timer,path}` | Sube y **verifica bajando** (SHA-256) cada día sellado, el manifiesto y una copia horaria de las partes en curso |
| Resumen | `nube/salgo-resumen.timer` | 06:00 de Bogotá: cobertura de ayer en servicio |
| Firewall | `nube/firewall.nft` | Entrada solo 22. Salida solo HTTPS, NTP y servicios de Oracle (apt, por HTTP, solo como `_apt`) |
| Instalador | `nube/instalar.sh` | Idempotente. Versiones fijas con hash (`nube/requirements.lock`) |

**Reglas de borrado** (nada se pierde por limpiar):
- En el bucket solo se borra lo que el PC ya verificó: las copias `en_curso` de un día sellado y, si
  se configura `bucket_conservar_dias`, los días más viejos que ese número. Por defecto no se borra
  ningún día del bucket.
- En la máquina, un día sellado se borra solo cuando está verificado en el bucket **y** en el PC, y
  después de los últimos 30 días.

### Comandos (en su PC, desde la carpeta del proyecto)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\desplegar_nube.ps1    # despliega el commit actual
powershell -ExecutionPolicy Bypass -File scripts\estado_nube.ps1       # estado: servicios, cobertura, disco, reloj
powershell -ExecutionPolicy Bypass -File scripts\sincronizar_nube.ps1  # trae al PC los días que falten
.venv\Scripts\python -m salgo.sincronizar fusionar --todos            # une PC + nube sin duplicados
```

En la máquina (`ssh -i ... ubuntu@IP`):
```bash
sudo salgo grabador --cobertura      # cobertura de hoy
sudo salgo grabador --estado         # días sellados
sudo salgo vigilante --estado        # todo junto
sudo salgo respaldo --estado
sudo salgo pruebas                   # la suite de pruebas
journalctl -u salgo-grabador -f      # el grabador en vivo
```

---

## Parte C · Problemas y recuperación

*(Se completa en la etapa 5 con lo aprendido en las pruebas de fallas.)*

**Correo de Oracle de "instancia inactiva" (idle):**
1. No haga nada para aparentar actividad.
2. Decida entre pasar la cuenta a PAYG (paso 2) o aceptar la recuperación.
3. Mientras tanto, corra `scripts\sincronizar_nube.ps1` para tener todo en el PC.

**Recrear la máquina desde cero (< 30 min):**
1. Pasos 3.3 y 3.4 de nuevo, con la máquina en el compartimento `salgo`.
2. El grupo dinámico (paso 4.2) la reconoce sola, por el compartimento. Actualice la IP en `nube.env`.
3. Corra `scripts\desplegar_nube.ps1`. En una máquina nueva, `instalar.sh` trae del bucket el
   manifiesto y las partes del día en curso (`salgo respaldo --restaurar`) antes de arrancar.

---

## Parte D · Costos

USD 0, dentro del nivel *Always Free* (documentación oficial de Oracle, revisada el 23-nov-2026):

| Recurso | Límite gratis | Uso del grabador |
|---|---|---|
| Ampere A1 | 1.500 OCPU-hora y 9.000 GB-hora al mes (≈ 2 OCPU y 12 GB) | 1 OCPU y 6 GB |
| E2.1.Micro (plan B) | Hasta 2 máquinas de 1/8 OCPU y 1 GB | 1 |
| Disco (arranque + bloques) | 200 GB | 50 GB |
| Object Storage | 20 GB; 50.000 solicitudes al mes | ~100 MB por día; ~100 solicitudes por día (≈ 3.000 al mes), medidas en `salgo respaldo --estado` |
| Salida de datos | 10 TB al mes | Casi nada |

Las cifras reales de consumo (CPU, memoria pico, MB por día, solicitudes) se anotan aquí al terminar
la etapa 4.

## Lanzador automático (19-dic-2026)

Como Oracle casi nunca tiene cupo de A1.Flex en `sa-bogota-1`, la máquina se pide sola:
`.github/workflows/lanzar_oracle.yml` corre `nube/lanzar_oracle.py` cada 30 minutos hasta lograrlo.

- Usa el usuario de API `salgo-lanzador`, que solo puede tocar el compartimento `salgo` (política
  `salgo-lanzador-politica`) y solo tiene llave de API. No hay que activar su correo.
- Crea `salgo-grabador` con los valores de la tabla de arriba e IP pública desde el arranque.
- «Sin cupo» (`Out of host capacity`) y 429 terminan bien, sin correo. Cualquier otro error (401 por
  llave o huella, límite de servicio, permisos) falla la corrida y GitHub avisa.
- Al crearla abre un issue **sin la IP** (el repositorio es público) y se apaga solo. La IP está en la
  consola: *Compute → Instances*. Después: etapa 3 y, con la máquina grabando,
  `Disable-ScheduledTask -TaskName salgo-grabador` en el PC.
- Secretos del repositorio (*Settings → Secrets and variables → Actions*): `OCI_USER`, `OCI_TENANCY`,
  `OCI_FINGERPRINT`, `OCI_KEY` (el `.pem` completo), `OCI_COMPARTMENT`, `SSH_PUBLIC_KEY` y, opcional,
  `OCI_AD`. La llave privada se carga desde el archivo (`gh secret set OCI_KEY < archivo.pem`) y no se
  guarda en el repositorio.
- Para detenerlo a mano: *Actions → Lanzar máquina Oracle → … → Disable workflow*.
- Si en ~1 semana no hay cupo, el plan B (Pay As You Go con alerta de presupuesto de USD 1) lo decide
  el autor.
