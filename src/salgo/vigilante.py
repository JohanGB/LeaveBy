"""Vigilante del grabador: cada 5 min revisa que todo esté sano y avisa si no.

Uso (en la nube lo corre nube/salgo-vigilante.timer; también sirve en el PC):

    python -m salgo.vigilante              # revisa, escribe en el journal y avisa a healthchecks.io
    python -m salgo.vigilante --resumen    # resumen de la cobertura de ayer (06:00 de Bogotá)
    python -m salgo.vigilante --estado     # estado legible (lo usa scripts/estado_nube.ps1)

Revisa:
- el latido del grabador (<datos>/rt/estado_vivo.json): si no se escribe en 3 min, el proceso murió o
  está colgado;
- que haya habido una lectura `ok` en los últimos 3 min. De 04 a 24 h es una falla; de noche el feed
  suele congelarse y solo se anota;
- disco libre (falla con menos de 3 GB) y el estado `disco_lleno` del grabador;
- desfase del reloj según chrony (falla si pasa de 2 s o si chrony no está sincronizado);
- memoria disponible de la máquina y memoria del grabador;
- tasa de `error_formato` en la última hora (un cambio de formato del feed);
- que los días sellados estén verificados en el bucket a las 3 h de sellarse.

Avisos: si SALGO_HC_URL está definida (healthchecks.io, va en /etc/salgo/nube.env, nunca en git),
manda un ping si todo está bien o un /fail con los motivos. Si la máquina muere, healthchecks avisa
solo porque dejan de llegar pings. Sin SALGO_HC_URL, todo queda solo en el journal. La URL lleva un
token: nunca se escribe en el registro.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import yaml

from salgo.comun import ARCHIVO_VERSION, BOGOTA, DATOS, RAIZ, ahora_utc, escribir_json_atomico, leer_json

log = logging.getLogger("salgo.vigilante")
MB = 2**20


@dataclass
class ConfigVigilante:
    sin_ok_max_s: int = 180
    latido_max_s: int = 180
    disco_alerta_mb: int = 3072
    desfase_reloj_max_s: float = 2
    memoria_disponible_min_mb: int = 100
    memoria_grabador_max_mb: int = 600
    error_formato_max_pct: float = 20
    respaldo_atraso_max_h: float = 3
    resumen_umbral_pct: float = 99
    servicio_desde_h: int = 4
    servicio_hasta_h: int = 24

    @classmethod
    def desde_yaml(cls, ruta: Path) -> "ConfigVigilante":
        with open(ruta, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        campos = {k: v for k, v in (d.get("vigilante") or {}).items() if k in cls.__dataclass_fields__}
        for k in ("servicio_desde_h", "servicio_hasta_h"):
            if k in d:
                campos[k] = d[k]
        return cls(**campos)


# --------------------------------------------------------------------------- sondas (inyectables)


def leer_chrony(ejecutar: Callable[[list[str]], str] | None = None) -> dict[str, Any] | None:
    """`chronyc -c tracking` → desfase y sincronía. None si no es Linux (en el PC no se revisa).

    Campos CSV (documentación de chronyc): 0 id de referencia, 1 nombre, 2 estrato, 3 hora de
    referencia, 4 desfase del sistema (s), 5 último desfase, 6 RMS, 7 frecuencia, 8 frecuencia
    residual, 9 sesgo, 10 retardo raíz, 11 dispersión raíz, 12 intervalo, 13 estado de salto."""
    if ejecutar is None:
        if not sys.platform.startswith("linux"):
            return None

        def ejecutar(cmd: list[str]) -> str:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=True).stdout
    try:
        campos = ejecutar(["chronyc", "-c", "tracking"]).strip().split(",")
        estrato = int(campos[2])
        salto = campos[13].strip()
        return {
            "desfase_s": abs(float(campos[4])), "ultimo_desfase_s": float(campos[5]),
            "dispersion_raiz_s": float(campos[11]), "estrato": estrato, "salto": salto,
            "referencia": campos[1], "sincronizado": salto == "Normal" and estrato > 0,
        }
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:200], "sincronizado": False}


def leer_meminfo() -> dict[str, float] | None:
    try:
        datos = {}
        with open("/proc/meminfo") as f:
            for linea in f:
                k, v = linea.split(":", 1)
                datos[k] = int(v.split()[0]) / 1024
        return {"total_mb": round(datos["MemTotal"], 1), "disponible_mb": round(datos["MemAvailable"], 1)}
    except Exception:
        return None


def leer_memoria_servicio(unidad: str = "salgo-grabador.service") -> dict[str, float] | None:
    """Memoria del servicio según su cgroup (v2): actual, pico (memory.peak) y límite (MemoryMax)."""
    base = Path("/sys/fs/cgroup/system.slice") / unidad
    if not base.is_dir():
        return None
    r: dict[str, float] = {}
    for clave, archivo in (("actual_mb", "memory.current"), ("pico_mb", "memory.peak"), ("limite_mb", "memory.max")):
        try:
            v = (base / archivo).read_text().strip()
            if v != "max":
                r[clave] = round(int(v) / MB, 1)
        except OSError:
            pass
    return r or None


def _disco_libre(ruta: Path) -> int:
    p = ruta
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def enviar_http(url: str, cuerpo: str, intentos: int = 3) -> bool:
    """POST a healthchecks con reintentos. No registra la URL (lleva el token)."""
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, data=cuerpo.encode("utf-8")[:90_000], method="POST",
                                         headers={"User-Agent": "salgo-vigilante/0.1"})
            with urllib.request.urlopen(req, timeout=10) as r:
                if 200 <= r.status < 300:
                    return True
        except Exception as e:
            log.warning("Aviso a healthchecks falló (intento %s): %s", i + 1, type(e).__name__)
        time.sleep(2 * (i + 1))
    return False


@dataclass
class Sondas:
    reloj: Callable[[], float] = time.time
    disco_libre: Callable[[Path], int] = _disco_libre
    chrony: Callable[[], dict[str, Any] | None] = leer_chrony
    meminfo: Callable[[], dict[str, float] | None] = leer_meminfo
    memoria_servicio: Callable[[], dict[str, float] | None] = leer_memoria_servicio
    enviar: Callable[[str, str], bool] = enviar_http


# --------------------------------------------------------------------------- revisión


@dataclass
class Informe:
    problemas: list[str] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    medidas: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problemas

    def texto(self) -> str:
        lineas = ["OK" if self.ok else f"FALLA: {len(self.problemas)} problema(s)"]
        lineas += [f"- {p}" for p in self.problemas]
        lineas += [f"· {n}" for n in self.notas]
        lineas.append(json.dumps(self.medidas, ensure_ascii=False, sort_keys=True))
        return "\n".join(lineas)


def en_servicio(t: float, cfg: ConfigVigilante) -> bool:
    h = datetime.fromtimestamp(t, BOGOTA).hour
    return cfg.servicio_desde_h <= h < cfg.servicio_hasta_h


def revisar(datos: Path, cfg: ConfigVigilante, sondas: Sondas) -> Informe:
    inf = Informe()
    ahora = sondas.reloj()
    m = inf.medidas
    m["hora_bogota"] = datetime.fromtimestamp(ahora, BOGOTA).isoformat(timespec="seconds")

    # 1. Latido y última lectura buena
    latido = leer_json(datos / "rt" / "estado_vivo.json", None)
    if latido is None:
        inf.problemas.append("El grabador no tiene latido (estado_vivo.json no existe): ¿nunca arrancó?")
    else:
        edad = ahora - float(latido.get("t_latido") or 0)
        m["latido_hace_s"] = round(edad)
        m["version_grabador"] = latido.get("version_codigo")
        m["ultimo_estado"] = latido.get("ultimo_estado")
        if edad > cfg.latido_max_s:
            inf.problemas.append(f"El grabador no da señales hace {edad / 60:.1f} min (proceso detenido o colgado)")
        t_ok = latido.get("t_ultimo_ok")
        sin_ok = ahora - t_ok if t_ok else None
        m["ultimo_ok_hace_s"] = round(sin_ok) if sin_ok is not None else None
        if sin_ok is None or sin_ok > cfg.sin_ok_max_s:
            que = (f"Sin lectura ok hace {sin_ok / 60:.1f} min" if sin_ok is not None else "Sin lectura ok en esta sesión")
            que += f" (último estado: {latido.get('ultimo_estado')})"
            if en_servicio(ahora, cfg):
                inf.problemas.append(que)
            else:
                inf.notas.append(que + "; fuera del horario de servicio, solo se anota")
        hora = latido.get("ultima_hora") or {}
        total = sum(hora.values())
        if total >= 20:
            pct = 100 * hora.get("error_formato", 0) / total
            m["error_formato_pct_1h"] = round(pct, 1)
            if pct >= cfg.error_formato_max_pct:
                inf.problemas.append(f"error_formato en {pct:.0f} % de las lecturas de la última hora: "
                                     "¿cambió el formato del feed?")
        if latido.get("disco_lleno"):
            inf.problemas.append("El grabador dejó de guardar posiciones por disco casi lleno (disco_lleno)")
        mem = latido.get("memoria_mb")
        m["memoria_grabador_mb"] = mem
        if mem is not None and mem > cfg.memoria_grabador_max_mb:
            inf.problemas.append(f"El grabador usa {mem:.0f} MB (límite de alerta {cfg.memoria_grabador_max_mb} MB)")

    # 2. Disco
    try:
        libre = sondas.disco_libre(datos) / MB
        m["disco_libre_mb"] = round(libre)
        if libre < cfg.disco_alerta_mb:
            inf.problemas.append(f"Disco con {libre / 1024:.2f} GB libres (alerta bajo {cfg.disco_alerta_mb / 1024:.0f} GB)")
    except OSError as e:
        inf.problemas.append(f"No se pudo medir el disco: {e}")

    # 3. Reloj
    ch = sondas.chrony()
    if ch is not None:
        m["reloj"] = ch
        if "error" in ch:
            inf.problemas.append(f"chrony no responde ({ch['error']}): el reloj no está vigilado")
        elif not ch["sincronizado"]:
            inf.problemas.append(f"chrony no está sincronizado (estado {ch['salto']}, estrato {ch['estrato']})")
        elif ch["desfase_s"] > cfg.desfase_reloj_max_s:
            inf.problemas.append(f"Reloj desfasado {ch['desfase_s']:.2f} s (máximo {cfg.desfase_reloj_max_s} s): "
                                 "afecta el filtro de atraso y la cobertura")

    # 4. Memoria
    mi = sondas.meminfo()
    if mi is not None:
        m["memoria_maquina"] = mi
        if mi["disponible_mb"] < cfg.memoria_disponible_min_mb:
            inf.problemas.append(f"Memoria disponible baja: {mi['disponible_mb']:.0f} MB")
    ms = sondas.memoria_servicio()
    if ms is not None:
        m["memoria_servicio"] = ms

    # 5. Respaldo
    revisar_respaldo(datos, cfg, ahora, inf)
    return inf


def revisar_respaldo(datos: Path, cfg: ConfigVigilante, ahora: float, inf: Informe) -> None:
    estado = leer_json(datos / "respaldo" / "estado.json", None)
    if estado is None:
        if os.environ.get("SALGO_OCI_BUCKET"):
            inf.notas.append("El respaldo está configurado pero todavía no ha corrido")
        else:
            inf.notas.append("Respaldo sin configurar (SALGO_OCI_BUCKET vacío)")
        return
    man = leer_json(datos / "manifest_rt.json", {"dias": {}})
    pendientes = []
    for dia, e in man.get("dias", {}).items():
        sellado = datetime.fromisoformat(e["sellado_utc"].replace("Z", "+00:00")).timestamp()
        if ahora - sellado > cfg.respaldo_atraso_max_h * 3600 and not (estado.get("dias", {}).get(dia) or {}).get("bucket"):
            pendientes.append(dia)
    if pendientes:
        inf.problemas.append(f"Días sellados sin verificar en el bucket tras {cfg.respaldo_atraso_max_h:g} h: "
                             + ", ".join(sorted(pendientes)[-5:]))
    ultima = estado.get("ultima_corrida") or {}
    inf.medidas["respaldo_ultima_corrida"] = {k: ultima.get(k) for k in ("fin_utc", "ok", "solicitudes")}
    inf.medidas["respaldo_solicitudes_mes"] = estado.get("solicitudes_por_mes", {})
    exito = estado.get("ultimo_exito_utc")
    if exito:
        hace = ahora - datetime.fromisoformat(exito.replace("Z", "+00:00")).timestamp()
        if hace > cfg.respaldo_atraso_max_h * 3600:
            inf.problemas.append(f"El respaldo no termina bien hace {hace / 3600:.1f} h "
                                 f"(último error: {(ultima.get('errores') or ['?'])[-1]})")


def notificar(inf: Informe, sondas: Sondas, url: str | None) -> bool | None:
    if not url:
        return None
    return sondas.enviar(url.rstrip("/") + ("" if inf.ok else "/fail"), inf.texto())


# --------------------------------------------------------------------------- resumen diario


def resumen_de_ayer(datos: Path, cfg: ConfigVigilante, ahora: float) -> tuple[str, bool]:
    """Texto del resumen de la cobertura de ayer en servicio y si cumple el umbral."""
    from salgo import grabador as g  # pyarrow solo aquí: la revisión de cada 5 min queda liviana

    ayer = (datetime.fromtimestamp(ahora, BOGOTA).date() - timedelta(days=1)).isoformat()
    man = leer_json(datos / "manifest_rt.json", {"dias": {}})
    entrada = man.get("dias", {}).get(ayer)
    if entrada:
        cob = entrada["cobertura"]
        origen = f"sellado ({entrada.get('fuente', 'pc')}, {entrada['posiciones']['filas']:,} posiciones, " \
                 f"{entrada['posiciones']['bytes'] / 1e6:.1f} MB)"
    else:
        cfg_g = g.Config.desde_yaml(RAIZ / "config" / "realtime.yaml")
        alm = g.almacen_por_defecto(cfg_g, datos)
        cob = g.cobertura(alm.lecturas_del_dia(ayer), ayer, servicio=(cfg.servicio_desde_h, cfg.servicio_hasta_h))
        origen = "SIN SELLAR (calculado con las partes)"
    s = next(v for k, v in cob.items() if k.startswith("servicio_"))
    pct = s["pct_con_dato"] or 0.0
    cumple = pct >= cfg.resumen_umbral_pct
    texto = (f"Cobertura {ayer}, servicio {cfg.servicio_desde_h:02d}-{cfg.servicio_hasta_h:02d} h: "
             f"{pct:.2f} % con dato ({s['con_dato']} de {s['minutos']} min); "
             f"feed_caido {s['feed_caido']}, sin_guardar {s.get('sin_guardar', 0)}, sin_lectura {s['sin_lectura']}. "
             f"24 h: {cob['24h']['pct_con_dato']} %. Día {origen}. "
             f"{'Cumple' if cumple else 'NO cumple'} el umbral de {cfg.resumen_umbral_pct:g} %.")
    return texto, cumple


# --------------------------------------------------------------------------- estado legible


def _systemctl_activo(unidad: str) -> str:
    try:
        return subprocess.run(["systemctl", "is-active", unidad], capture_output=True, text=True,
                              timeout=10).stdout.strip() or "?"
    except Exception:
        return "no aplica"


def estado_legible(datos: Path, cfg: ConfigVigilante, sondas: Sondas) -> str:
    from salgo import grabador as g

    ahora = sondas.reloj()
    inf = revisar(datos, cfg, sondas)
    hoy = datetime.fromtimestamp(ahora, BOGOTA).date()
    cfg_g = g.Config.desde_yaml(RAIZ / "config" / "realtime.yaml")
    alm = g.almacen_por_defecto(cfg_g, datos)
    lineas = [f"Hora de Bogotá: {inf.medidas['hora_bogota']}"]
    for u in ("salgo-grabador.service", "salgo-vigilante.timer", "salgo-respaldo.timer", "salgo-resumen.timer"):
        lineas.append(f"{u:26} {_systemctl_activo(u)}")
    version = RAIZ / ARCHIVO_VERSION
    lineas.append(f"Commit desplegado: {version.read_text().strip() if version.is_file() else '(sin VERSION_DESPLEGADA)'}"
                  f"; grabador corriendo: {inf.medidas.get('version_grabador')}")
    lineas.append(f"Última lectura ok hace: {inf.medidas.get('ultimo_ok_hace_s')} s; último estado: "
                  f"{inf.medidas.get('ultimo_estado')}")
    for dia, hasta in ((hoy, ahora), (hoy - timedelta(days=1), None)):
        d = dia.isoformat()
        e = alm.manifiesto()["dias"].get(d)
        cob = e["cobertura"] if e else g.cobertura(alm.lecturas_del_dia(d), d, hasta_epoch=hasta,
                                                     servicio=(cfg.servicio_desde_h, cfg.servicio_hasta_h))
        s = next(v for k, v in cob.items() if k.startswith("servicio_"))
        lineas.append(f"Cobertura {d} ({'sellado' if e else 'en curso' if hasta else 'sin sellar'}): servicio "
                      f"{s['pct_con_dato']} % ({s['con_dato']}/{s['minutos']} min; caído {s['feed_caido']}, "
                      f"sin_guardar {s.get('sin_guardar', 0)}, sin_lectura {s['sin_lectura']}); 24 h {cob['24h']['pct_con_dato']} %")
    lineas.append(f"Disco libre: {inf.medidas.get('disco_libre_mb')} MB")
    lineas.append(f"Reloj: {inf.medidas.get('reloj', 'no aplica')}")
    lineas.append(f"Memoria del servicio: {inf.medidas.get('memoria_servicio')}; máquina: {inf.medidas.get('memoria_maquina')}")
    lineas.append(f"Respaldo: {inf.medidas.get('respaldo_ultima_corrida')}; solicitudes por mes: "
                  f"{inf.medidas.get('respaldo_solicitudes_mes')}")
    ultimo = leer_json(datos / "vigilante.json", None)
    if ultimo:
        lineas.append(f"Último vigilante ({ultimo.get('utc')}): {'OK' if ultimo.get('ok') else 'FALLA'} "
                      f"{'; '.join(ultimo.get('problemas', []))}")
    lineas.append("Revisión ahora: " + ("OK" if inf.ok else "FALLA"))
    lineas += [f"  - {p}" for p in inf.problemas] + [f"  · {n}" for n in inf.notas]
    return "\n".join(lineas)


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None, sondas: Sondas | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.vigilante", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--resumen", action="store_true", help="resumen de la cobertura de ayer")
    ap.add_argument("--estado", action="store_true", help="estado legible del grabador")
    ap.add_argument("--config", default=str(RAIZ / "config" / "realtime.yaml"))
    ap.add_argument("--datos", default=str(DATOS))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = ConfigVigilante.desde_yaml(Path(a.config))
    sondas = sondas or Sondas()
    datos = Path(a.datos)
    url = os.environ.get("SALGO_HC_URL", "").strip() or None

    if a.estado:
        print(estado_legible(datos, cfg, sondas))
        return 0
    if a.resumen:
        texto, cumple = resumen_de_ayer(datos, cfg, sondas.reloj())
        print(texto)
        url_resumen = os.environ.get("SALGO_HC_RESUMEN_URL", "").strip()
        if url_resumen:  # chequeo propio de periodo diario: falla (correo) solo si no cumple
            sondas.enviar(url_resumen.rstrip("/") + ("" if cumple else "/fail"), texto)
        elif url:  # sin chequeo propio, queda como evento del chequeo principal (sin cambiar su estado)
            sondas.enviar(url.rstrip("/") + "/log", texto)
        return 0

    inf = revisar(datos, cfg, sondas)
    (log.info if inf.ok else log.warning)("%s", inf.texto())
    enviado = notificar(inf, sondas, url)
    try:
        escribir_json_atomico(datos / "vigilante.json", {
            "utc": ahora_utc(), "ok": inf.ok, "problemas": inf.problemas, "notas": inf.notas,
            "medidas": inf.medidas, "aviso_enviado": enviado}, durable=False)
    except OSError as e:
        log.warning("No se pudo guardar vigilante.json: %s", e)
    if enviado is False:
        log.warning("No se pudo avisar a healthchecks; queda solo en el journal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
