"""Herramienta COMPUESTA de escalamiento. Se registra para que el planificador la conozca, pero la ejecuta el sub-agente
de logs, que delega (handoff) en el sub-agente de circulares: ver agente/subagentes.py."""
from __future__ import annotations

from ..modelos import ResultadoHerramienta
from .base import Contexto, herramienta


@herramienta(
    "escalar_incidente", "logs",
    "Cuando un servicio falla y la persona pregunta a quién escalar y en cuánto tiempo responden (o pide abrir un ticket): "
    "busca el incidente activo en los logs y consulta, con el servicio afectado, el correo de soporte, la línea de incidentes "
    "críticos y los tiempos ANS de la circular vigente.",
    {"servicio": {"tipo": "texto", "requerido": False, "descripcion": "servicio afectado; si se omite se toma el incidente activo"}})
def escalar_incidente(ctx: Contexto, servicio: str | None = None) -> ResultadoHerramienta:  # pragma: no cover
    raise RuntimeError("`escalar_incidente` es una herramienta compuesta: la ejecuta el sub-agente de logs")
