"""Lanzador de la máquina de Oracle: qué rechazos son esperables (sin correo) y cuáles no."""

from __future__ import annotations

import importlib.util

from salgo.comun import RAIZ

_spec = importlib.util.spec_from_file_location("lanzar_oracle", RAIZ / "nube" / "lanzar_oracle.py")
lanzar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lanzar)


def test_clasificar_rechazos_de_oracle():
    assert lanzar.clasificar(500, "InternalError", "Out of host capacity.") == "sin_cupo"
    assert lanzar.clasificar(429, "TooManyRequests", "Too many requests for the user") == "limite"
    assert lanzar.clasificar(500, "TooManyRequests", "x") == "limite"
    # Errores de verdad: llave o huella mal puestas, límite de servicio, permisos.
    assert lanzar.clasificar(401, "NotAuthenticated", "The required information to complete authentication was not provided") is None
    assert lanzar.clasificar(400, "LimitExceeded", "The following service limits were exceeded: standard-a1-core-count") is None
    assert lanzar.clasificar(404, "NotAuthorizedOrNotFound", "Authorization failed or requested resource not found") is None


def test_no_se_publica_la_ip():
    texto = (RAIZ / "nube" / "lanzar_oracle.py").read_text(encoding="utf-8")
    flujo = (RAIZ / ".github" / "workflows" / "lanzar_oracle.yml").read_text(encoding="utf-8")
    assert "ip=ip" not in texto and "outputs.ip" not in flujo
    assert "PROMPT" not in flujo
