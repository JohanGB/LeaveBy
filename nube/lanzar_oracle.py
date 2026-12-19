"""Intenta crear la máquina Always Free `salgo-grabador` en Oracle Cloud (Bogotá).

Corre en GitHub Actions cada 30 minutos (.github/workflows/lanzar_oracle.yml). Un intento por corrida.
El repositorio es público: no se imprime la IP de la máquina ni ningún OCID (los secretos que GitHub
conoce salen enmascarados en el registro, pero la IP no es un secreto y se vería).

Salidas (archivo $GITHUB_OUTPUT, clave `resultado`):
  creada      -> la máquina se creó en esta corrida (el flujo abre un issue sin la IP y se apaga)
  ya_existe   -> ya había una máquina con ese nombre (el flujo se apaga)
  sin_cupo    -> Oracle no tiene capacidad ahora (normal; se reintenta luego)
  limite      -> Oracle pidió bajar el ritmo (429; se reintenta luego)

Cualquier otro error sale con código 1 para que GitHub te avise por correo.

Credenciales: solo por variables de entorno (secretos de GitHub). Este archivo
no contiene ni imprime OCID, huellas ni llaves.
"""

from __future__ import annotations

import os
import sys
import time

try:
    import oci
except ImportError:  # las pruebas importan este módulo sin el SDK
    oci = None  # type: ignore[assignment]


REGION = "sa-bogota-1"
NOMBRE = "salgo-grabador"
VCN = "salgo-vcn"
FORMA = "VM.Standard.A1.Flex"
OCPUS = 1.0
MEMORIA_GB = 6.0
DISCO_GB = 50
ESTADOS_VIVOS = {"PROVISIONING", "STARTING", "RUNNING", "STOPPING", "STOPPED", "CREATING_IMAGE", "MOVING"}


def salida(resultado: str, **extra: str) -> None:
    ruta = os.environ.get("GITHUB_OUTPUT")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(f"resultado={resultado}\n")
            for k, v in extra.items():
                f.write(f"{k}={v}\n")
    print(f"resultado: {resultado}")


def leer(nombre: str) -> str:
    valor = os.environ.get(nombre, "").strip()
    if not valor:
        sys.exit(f"Falta el secreto {nombre}.")
    return valor


def configuracion() -> dict:
    llave = leer("OCI_KEY")
    if "PRIVATE KEY" not in llave:
        sys.exit("OCI_KEY no parece una llave privada PEM (revisa que pegaste el archivo completo).")
    config = {
        "user": leer("OCI_USER"),
        "tenancy": leer("OCI_TENANCY"),
        "fingerprint": leer("OCI_FINGERPRINT"),
        "key_content": llave,
        "region": REGION,
    }
    oci.config.validate_config(config)
    return config


def maquina_existente(compute, compartimento: str):
    for inst in oci.pagination.list_call_get_all_results(
        compute.list_instances, compartimento, display_name=NOMBRE
    ).data:
        if inst.lifecycle_state in ESTADOS_VIVOS:
            return inst
    return None


def dominio_disponibilidad(identidad, tenancy: str) -> str:
    fijo = os.environ.get("OCI_AD", "").strip()
    if fijo:
        return fijo
    ads = identidad.list_availability_domains(tenancy).data
    if not ads:
        sys.exit("Oracle no devolvió dominios de disponibilidad; define el secreto OCI_AD.")
    return ads[0].name  # Bogotá tiene un solo AD


def subred_publica(red, compartimento: str) -> str:
    vcns = [v for v in red.list_vcns(compartimento).data if v.display_name == VCN]
    if not vcns:
        sys.exit(f"No encontré la VCN {VCN} en el compartimento.")
    for s in red.list_subnets(compartimento, vcn_id=vcns[0].id).data:
        if not s.prohibit_public_ip_on_vnic and s.lifecycle_state == "AVAILABLE":
            return s.id
    sys.exit("La VCN no tiene subred pública disponible.")


def imagen_ubuntu(compute, compartimento: str) -> str:
    imagenes = compute.list_images(
        compartimento,
        operating_system="Canonical Ubuntu",
        operating_system_version="24.04",
        shape=FORMA,
        sort_by="TIMECREATED",
        sort_order="DESC",
    ).data
    for img in imagenes:
        if "Minimal" not in img.display_name:
            return img.id
    sys.exit("No encontré imagen Ubuntu 24.04 (no Minimal) para A1.Flex.")


def ip_publica(compute, red, compartimento: str, instancia_id: str) -> str:
    for _ in range(30):  # hasta ~5 min
        anexos = compute.list_vnic_attachments(compartimento, instance_id=instancia_id).data
        for a in anexos:
            if a.lifecycle_state == "ATTACHED":
                ip = red.get_vnic(a.vnic_id).data.public_ip
                if ip:
                    return ip
        time.sleep(10)
    return "pendiente"


def clasificar(status: int, code: str | None, message: str | None) -> str | None:
    """'limite' o 'sin_cupo' para los rechazos esperables; None para un error de verdad."""
    texto = f"{code} {message}".lower()
    if status == 429 or "toomanyrequests" in texto:
        return "limite"
    if "out of host capacity" in texto or "out of capacity" in texto:
        return "sin_cupo"
    return None


def main() -> None:
    if oci is None:
        sys.exit("Falta el SDK de Oracle (pip install oci).")
    config = configuracion()
    compartimento = leer("OCI_COMPARTMENT")
    llave_ssh = leer("SSH_PUBLIC_KEY")

    compute = oci.core.ComputeClient(config)
    red = oci.core.VirtualNetworkClient(config)
    identidad = oci.identity.IdentityClient(config)

    if maquina_existente(compute, compartimento):
        salida("ya_existe")
        return

    detalles = oci.core.models.LaunchInstanceDetails(
        compartment_id=compartimento,
        availability_domain=dominio_disponibilidad(identidad, config["tenancy"]),
        display_name=NOMBRE,
        shape=FORMA,
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(ocpus=OCPUS, memory_in_gbs=MEMORIA_GB),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=imagen_ubuntu(compute, compartimento),
            boot_volume_size_in_gbs=DISCO_GB,
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=subred_publica(red, compartimento),
            assign_public_ip=True,  # IP pública efímera desde el arranque
        ),
        metadata={"ssh_authorized_keys": llave_ssh},
    )

    try:
        instancia = compute.launch_instance(detalles).data
    except oci.exceptions.ServiceError as e:
        resultado = clasificar(e.status, e.code, e.message)
        if resultado:
            salida(resultado)
            return
        print(f"Error de Oracle: estado {e.status}, código {e.code}: {e.message}")
        raise SystemExit(1)

    ip = ip_publica(compute, red, compartimento, instancia.id)
    salida("creada", ip_asignada="si" if ip != "pendiente" else "pendiente")


if __name__ == "__main__":
    main()
