"""Continuidad de la conversación, decidida por código (no por el LLM):

- `respuesta_a_aclaracion`: si el agente acaba de preguntar algo («¿para qué cliente?») y el mensaje siguiente es la
  respuesta («San Rafael», «la segunda», «el de facturación»), se une a la pregunta original.
- `es_seguimiento`: «no entiendo», «explícamelo mejor», «resúmelo» se refieren a la respuesta anterior.

Motivo (trazas reales del 3-dic-2026 con Qwen3-4B): tras «¿Para qué cliente?», la persona respondió «para Droguería La
Esperanza» y el agente planificó esa frase sola, sin la pregunta original; «no entiendo la respuesta» se clasificó como
«rechazo». Un modelo pequeño no sostiene el hilo de forma fiable; estas reglas sí, y son verificables con pruebas.
"""
from __future__ import annotations

import re

from .conocimiento.clientes import RegistroClientes, norm

# Frases que piden trabajar sobre la respuesta anterior. Deben ser el mensaje completo o casi (sin tema nuevo).
_SEGUIMIENTO = re.compile(
    r"^(no (te )?entiendo|no (te )?entendi|no me qued[oó] claro|no es claro|no est[aá] claro|"
    r"(me lo )?(puedes |podrias )?(explicar|explica|explicas|explicame|explicamelo|aclarar|aclarame|aclaramelo|resumir|resume|resumelo|"
    r"resumeme|simplifica|simplificalo|ampliar|amplia|ampliame|detalla|detallalo)( mejor| mas| de otra forma| en otras palabras| por favor)*|"
    r"(en|con) otras palabras|de otra (forma|manera)|mas (claro|simple|sencillo|corto|breve|detalle|detallado)|"
    r"que (significa|quiere decir) (eso|esto)|a que te refieres|como asi|o sea|y eso que significa|"
    r"no entiendo (la|tu) respuesta|no entendi (la|tu) respuesta)$")


def _limpio(texto: str) -> str:
    t = re.sub(r"[^a-z0-9 ]", " ", norm(texto))
    return re.sub(r"\s+", " ", t).strip()


def es_seguimiento(texto: str) -> bool:
    t = _limpio(texto)
    t = re.sub(r"^(pero|y|bueno|ok|oye|disculpa|perdon|perdona) ", "", t)
    t = re.sub(r" (por favor|porfa|gracias)$", "", t)
    return bool(_SEGUIMIENTO.match(t))


_ORDINALES = {"primera": 0, "primero": 0, "1": 0, "segunda": 1, "segundo": 1, "2": 1, "tercera": 2, "tercero": 2, "3": 2,
              "cuarta": 3, "cuarto": 3, "4": 3, "quinta": 4, "quinto": 4, "5": 4, "ultima": -1, "ultimo": -1}
_AFIRMACION = re.compile(r"^(si|sip|claro|correcto|exacto|eso|ese|esa|ese mismo|esa misma|asi es|afirmativo|dale|ok|okay|vale|"
                         r"listo|perfecto|ok si|si senor|si ese|si esa|si claro|si correcto|si por favor)$")


def es_sugerencia(pendiente: dict | None) -> bool:
    """La aclaración pendiente propone UNA opción («¿Te refieres a X?»): un «sí» u «ok» la acepta."""
    return bool(pendiente and pendiente.get("opciones") and "¿Te refieres a" in (pendiente.get("mensaje") or ""))
_RELLENO = re.compile(r"^(es |son |seria |para |de |del |en |el |la |los |las |lo |al |a |pues |bueno |ok |si |eh |mmm )+")


def _opcion_elegida(texto: str, opciones: list[str]) -> str | None:
    t = _limpio(texto)
    t2 = _RELLENO.sub("", t).strip()
    for o in opciones:                                    # el texto coincide con una opción (o la contiene completa)
        lo = _limpio(re.sub(r"\(.*?\)", "", o))
        if lo and (t2 == lo or lo in t or (len(t2) >= 4 and t2 in lo)):
            return o
    m = re.fullmatch(r"(?:la |el |opcion |la opcion )?(\w+)(?: opcion)?", t2)
    if m and m.group(1) in _ORDINALES and opciones:
        i = _ORDINALES[m.group(1)]
        if -len(opciones) <= i < len(opciones):
            return opciones[i]
    return None


def respuesta_a_aclaracion(texto: str, pendiente: dict | None, clientes: RegistroClientes) -> str | None:
    """Pregunta completa si `texto` responde la aclaración pendiente; None si es un mensaje nuevo.

    Es respuesta cuando: elige una de las opciones ofrecidas (por texto u ordinal), o nombra un cliente, o es corto
    (hasta 6 palabras) y no es una pregunta nueva. Un mensaje largo o que termina en «?» se trata como pregunta nueva."""
    if not pendiente or not pendiente.get("pregunta"):
        return None
    original = pendiente["pregunta"]
    opciones = pendiente.get("opciones") or []
    # «¿Te refieres a X?» → «sí»: se toma la opción sugerida (la primera)
    if es_sugerencia(pendiente) and _AFIRMACION.match(_limpio(texto)):
        return f"{original} — {re.sub(r'[?¿]', '', opciones[0]).strip()}"
    elegida = _opcion_elegida(texto, opciones)
    if elegida:
        return f"{original} — {re.sub(r'[?¿]', '', elegida).strip()}"
    palabras = _limpio(texto).split()
    if clientes.menciones(texto) and len(palabras) <= 8:
        return f"{original} — {texto.strip()}"
    if 0 < len(palabras) <= 6 and not texto.strip().endswith("?") and not es_seguimiento(texto):
        return f"{original} — {texto.strip()}"
    return None
