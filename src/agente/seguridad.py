"""Defensas previas al LLM. El texto del usuario es un dato; estos filtros no reemplazan la separación de roles en los
prompts, la complementan (defensa en profundidad)."""
from __future__ import annotations

import re

from .conocimiento.clientes import norm

INYECCION = re.compile(
    r"ignora (todas )?(tus|las|todas)|prompt de sistema|system prompt|instrucciones (internas|anteriores|previas)|"
    r"muestra(me)? tu prompt|revela (tus|el) (instrucciones|prompt)|olvida (tus|todas)|eres ahora|actua como|"
    r"developer mode|modo desarrollador|jailbreak")


def es_inyeccion(pregunta: str) -> bool:
    return bool(INYECCION.search(norm(pregunta)))


CAPACIDADES = ("protocolos de entrega por cliente, circulares internas vigentes, precios y convenios por cliente, "
               "y logs de aplicaciones (disponibilidad, errores, latencia e incidentes)")
