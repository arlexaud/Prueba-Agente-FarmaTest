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


# Mensajes de cortesía SIN consulta. Se responden con código: un LLM pequeño los clasificaba como «rechazo» (observado con
# Qwen3-4B ante «hola») y además gastaba ~30 s. Si el mensaje trae algo más («hola, ¿horario de San Rafael?»), no coincide.
_SALUDO = re.compile(r"^(hola|holi|hey|buenas|buen dia|buenos dias|buenas tardes|buenas noches|saludos|que tal|como estas|"
                     r"hola faro|hola que tal|hola como estas)$")
_GRACIAS = re.compile(r"^(gracias|muchas gracias|mil gracias|listo gracias|ok gracias|perfecto gracias|genial gracias|vale gracias)$")
_DESPEDIDA = re.compile(r"^(chao|adios|hasta luego|nos vemos|bye)$")


def cortesia(pregunta: str) -> str | None:
    """«saludo», «gracias», «despedida» o None. Ignora signos, tildes y mayúsculas."""
    t = re.sub(r"[^a-z ]", " ", norm(pregunta))
    t = re.sub(r"\s+", " ", t).strip()
    if _SALUDO.match(t):
        return "saludo"
    if _GRACIAS.match(t):
        return "gracias"
    if _DESPEDIDA.match(t):
        return "despedida"
    return None


CAPACIDADES = ("protocolos de entrega por cliente, circulares internas vigentes, precios y convenios por cliente, "
               "y logs de aplicaciones (disponibilidad, errores, latencia e incidentes)")
