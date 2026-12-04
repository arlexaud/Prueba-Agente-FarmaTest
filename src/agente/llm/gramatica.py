"""Convierte un JSON Schema (el que genera Pydantic para el plan y el juez) en una gramática GBNF de llama.cpp que solo
admite JSON COMPACTO: sin espacios ni saltos de línea entre elementos.

Motivo (medido con el tokenizador del servidor): el mismo plan ocupa 219 tokens con las sangrías que escribe Qwen3-4B y
135 en forma compacta (−38 %). A 3–6 tokens/s en CPU son 14–25 s por plan. La gramática que llama.cpp deriva del esquema
permite espacios, así que pedirlo en el prompt no lo garantiza; esta sí.

Además de compacta, la gramática es más estricta que el esquema, a propósito:
  - todas las propiedades se escriben, en el orden del esquema (el modelo no puede saltarse «pasos»);
  - los textos tienen un largo máximo y las listas un número máximo de elementos (defensa contra salidas desbocadas).
La salida sigue validándose después con Pydantic: la gramática restringe, no reemplaza la validación.
Solo cubre lo que usan los esquemas del proyecto; cualquier otra construcción lanza ValueError (no se adivina).
"""
from __future__ import annotations

import json
import re

MAX_CARACTERES = 400      # textos: alcanza para una pregunta de aclaración o un nombre de producto largo
MAX_ELEMENTOS = 8         # listas: el plan admite 4 pasos y ninguna herramienta tiene más de 4 parámetros

_BASE = r'''
string ::= "\"" char{0,%d} "\""
char ::= [^"\\\x7F\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4})
boolean ::= "true" | "false"
null ::= "null"
''' % MAX_CARACTERES


def _lit(texto: str) -> str:
    """Literal GBNF que produce exactamente `texto` (ya serializado como JSON)."""
    return json.dumps(texto, ensure_ascii=False)


def _nombre(base: str) -> str:
    return re.sub(r"[^a-zA-Z0-9-]", "-", base).strip("-").lower() or "r"


class _Conversor:
    def __init__(self, esquema: dict):
        self.esquema = esquema
        self.reglas: dict[str, str] = {}

    def regla(self, nombre: str, cuerpo: str) -> str:
        n, i = _nombre(nombre), 1
        while n in self.reglas and self.reglas[n] != cuerpo:
            i += 1
            n = f"{_nombre(nombre)}{i}"
        self.reglas[n] = cuerpo
        return n

    def tipo(self, s: dict, nombre: str) -> str:
        if "$ref" in s:
            ref = s["$ref"]
            if not ref.startswith("#/$defs/"):
                raise ValueError(f"referencia no soportada: {ref}")
            clave = ref.split("/")[-1]
            return self.tipo(self.esquema["$defs"][clave], clave)
        if "enum" in s:
            if not all(isinstance(v, str) for v in s["enum"]):
                raise ValueError("solo se admiten enum de cadenas")
            return self.regla(nombre, " | ".join(_lit(json.dumps(v, ensure_ascii=False)) for v in s["enum"]))
        if "anyOf" in s:
            return self.regla(nombre, " | ".join(self.tipo(x, f"{nombre}-{i}") for i, x in enumerate(s["anyOf"])))
        t = s.get("type")
        if t == "string" and s.get("x-termina-en"):
            # extensión propia: el texto debe terminar en ese literal (por ejemplo «?» para una pregunta de aclaración)
            # El texto no puede contener ese literal antes del final: el primer «?» cierra la pregunta. Con `char` libre,
            # Qwen3-4B siguió escribiendo después de un «?» intermedio hasta agotar el tope (sondeo del 3-dic-2026).
            fin = s["x-termina-en"]
            if len(fin) != 1 or fin in '"\\]^-':
                raise ValueError(f"x-termina-en admite un solo carácter simple, no {fin!r}")
            sin_fin = self.regla(f"{nombre}-car", f'[^"\\\\\\x7F\\x00-\\x1F{fin}]')
            return self.regla(nombre, f'"\\"" {sin_fin}{{1,{MAX_CARACTERES - 1}}} {_lit(fin)} "\\""')
        if t == "string":
            return "string"
        if t == "boolean":
            return "boolean"
        if t == "null":
            return "null"
        if t == "array":
            item = self.tipo(s.get("items", {}), f"{nombre}-item")
            maximo = min(int(s.get("maxItems", MAX_ELEMENTOS)), MAX_ELEMENTOS)
            vacia = "" if int(s.get("minItems", 0)) >= 1 else "?"      # solo se distingue «puede estar vacía» de «al menos 1»
            return self.regla(nombre, f'"[" ( {item} ( "," {item} ){{0,{maximo - 1}}} ){vacia} "]"')
        if t == "object":
            props = s.get("properties")
            if props is None:
                raise ValueError(f"objeto sin propiedades declaradas: {nombre}")
            if not props:                      # objeto vacío explícito (herramienta sin parámetros)
                return self.regla(nombre, '"{" "}"')
            partes = [f'{_lit(json.dumps(k, ensure_ascii=False) + ":")} {self.tipo(v, f"{nombre}-{k}")}' for k, v in props.items()]
            return self.regla(nombre, '"{" ' + ' "," '.join(partes) + ' "}"')
        raise ValueError(f"construcción de esquema no soportada en {nombre}: {s}")


def esquema_a_gbnf(esquema: dict) -> str:
    c = _Conversor(esquema)
    raiz = c.tipo(esquema, esquema.get("title", "raiz"))
    lineas = [f"root ::= {raiz}"] + [f"{n} ::= {cuerpo}" for n, cuerpo in c.reglas.items()]
    return "\n".join(lineas) + "\n" + _BASE.strip() + "\n"
