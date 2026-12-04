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
                     r"como vas|hola que tal|hola como estas|hola como vas|hola buenas|hola buenos dias|hola buenas tardes|"
                     r"hola buenas noches)$")
_GRACIAS = re.compile(r"^((muchas |mil |listo |ok |okay |perfecto |genial |vale |super |excelente )?gracias( por todo| por la ayuda)?|"
                      r"te agradezco|muy amable)$")
_ACUSE = re.compile(r"^(ok|okay|listo|perfecto|vale|dale|entendido|entiendo|de acuerdo|genial|super|excelente|claro|bien|"
                    r"ya entendi|muy bien|ok listo|ok perfecto)$")
_DESPEDIDA = re.compile(r"^(chao|chau|adios|hasta luego|hasta pronto|hasta manana|nos vemos|bye|eso es todo|eso era todo)$")


def cortesia(pregunta: str, nombre: str | None = None) -> str | None:
    """«saludo», «gracias», «acuse», «despedida» o None. Ignora signos, tildes, mayúsculas y el nombre del agente
    («hola Faro»). Solo coincide si el mensaje es SOLO cortesía: «hola, ¿horario de San Rafael?» no coincide."""
    t = re.sub(r"[^a-z ]", " ", norm(pregunta))
    if nombre:
        t = re.sub(rf"\b{re.escape(norm(nombre))}\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for tipo, patron in (("saludo", _SALUDO), ("gracias", _GRACIAS), ("acuse", _ACUSE), ("despedida", _DESPEDIDA)):
        if patron.match(t):
            return tipo
    return None


CAPACIDADES = ("protocolos de entrega por cliente, circulares internas vigentes, precios y convenios por cliente, "
               "y logs de aplicaciones (disponibilidad, errores, latencia e incidentes)")
