# Oracle Cloud: configuración de `salgo-grabador` (para rehacer el formulario)

Guardado el 24-nov-2026. Sin IP, OCID ni llaves: eso va en `%USERPROFILE%\.salgo\nube.env` y en la consola.
Región de casa: **Colombia Central (Bogotá)**, `sa-bogota-1`. Cuenta Free Tier, sin Pay As You Go.

## Ya creado en la cuenta (no hay que repetirlo)
| Recurso | Nombre | Detalle |
|---|---|---|
| Bucket | `salgo-rt` | Privado, Standard, sin versionado, llaves de Oracle. Namespace en `nube.env` |
| Compartimento | `salgo` | Debajo del raíz. La máquina vive aquí |
| Grupo dinámico | `salgo-grabador` (dominio Default) | Regla: `instance.compartment.id = '<OCID del compartimento salgo>'` |
| Política | `salgo-respaldo` (raíz) | `Allow dynamic-group 'Default'/'salgo-grabador' to manage objects in tenancy where target.bucket.name = 'salgo-rt'` |

## Formulario de la máquina (☰ → Compute → Instances → Create instance)
| Apartado | Valor |
|---|---|
| Name | `salgo-grabador` |
| Create in compartment | `salgo` |
| Availability domain | AD-1 (el único) |
| Image | Canonical Ubuntu **24.04** (no «Minimal») |
| Shape | Ampere → **VM.Standard.A1.Flex**, 1 OCPU, 6 GB (Always Free-eligible) |
| Shielded instance | apagado |
| Primary network | **Create new virtual cloud network** `salgo-vcn`, compartimento `salgo` |
| Subnet | **Create new public subnet**, compartimento `salgo`, CIDR 10.0.0.0/24 |
| Public IPv4 | El interruptor sale bloqueado con subred nueva: se asigna **después** de crear la máquina |
| SSH keys | **Paste public key** → la línea `ssh-ed25519 … salgo-oracle` de `%USERPROFILE%\.ssh\salgo_oracle.pub` |
| Boot volume | «Specify a custom boot volume size» activado: **50 GB**, **10 VPU** |
| Review | **Create** (no «Save as stack» si se va a crear de inmediato) |

El «costo estimado» de ~USD 2/mes es solo el estimador de la consola: no refleja el cupo Always Free
(200 GB de disco y la A1.Flex de 1 OCPU/6 GB son gratis mientras la cuenta no pase a Pay As You Go).

## Si sale «Out of capacity» (pasó el 24-nov en AD-1, varias veces)
1. Esperar y reintentar de madrugada o temprano en la mañana. Máximo 3 intentos seguidos, separados por
   2 a 3 minutos: más rápido da «Too many requests for the tenant» y bloquea un rato.
2. Plan B: **VM.Standard.E2.1.Micro** (x86_64, 1 GB), también gratis. El instalador ya prevé la máquina
   pequeña (límite de 600 MB y 1 GB de swap).

## Después de crear la máquina
1. Instancia → **Attached VNICs** → el VNIC → **IPv4 Addresses** → ⋮ → **Edit** → **Ephemeral public IP** →
   **Update**. Copiar la IP a `SALGO_NUBE_IP` en `nube.env`.
2. Probar: `ssh -i "$env:USERPROFILE\.ssh\salgo_oracle" ubuntu@IP "uname -a"`.
3. Antes de instalar nada: `curl -sI https://gtfs.transmilenio.gov.co/GTFS.zip | head -1` desde la máquina.
   Si no responde 200, avisar.
4. Seguir con las etapas 3 a 5 del plan del grabador en la nube (`docs/estado.md`).
