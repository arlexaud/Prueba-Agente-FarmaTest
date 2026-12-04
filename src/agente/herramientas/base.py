"""Registro de herramientas deterministas y contexto de ejecución.

Una herramienta es una función pura sobre los datos locales: recibe parámetros ya resueltos por el código
(ids de cliente, fechas, ventanas) y devuelve un `ResultadoHerramienta` con evidencias citables.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable

from ..config import Config
from ..conocimiento.calendario import Calendario
from ..conocimiento.clientes import RegistroClientes
from ..conocimiento.corpus import Corpus
from ..modelos import Evidencia, Fuente, ResultadoHerramienta, Vigencia


@dataclass
class Contexto:
    corpus: Corpus
    config: Config
    calendario: Calendario
    clientes: RegistroClientes
    fecha_ref: date
    ahora: datetime                      # «ahora» de los logs: por defecto, el final de los registros


@dataclass(frozen=True)
class Herramienta:
    nombre: str
    dominio: str                         # protocolos | circulares | precios | logs
    descripcion: str
    parametros: dict[str, dict]
    fn: Callable[..., ResultadoHerramienta]


REGISTRO: dict[str, Herramienta] = {}

TIPOS = {"cliente": str, "texto": str, "entero": int, "booleano": bool, "lista": list, "fecha": str, "instante": str}


def herramienta(nombre: str, dominio: str, descripcion: str, parametros: dict[str, dict]):
    def deco(fn):
        if nombre in REGISTRO:
            raise ValueError(f"herramienta duplicada: {nombre}")
        REGISTRO[nombre] = Herramienta(nombre, dominio, descripcion, parametros, fn)
        return fn
    return deco


# Cómo se le pide a la persona un dato obligatorio que no dio. Se muestra tal cual: es la aclaración que ve la persona.
PREGUNTA_POR_PARAMETRO = {
    "cliente_id": "¿De qué cliente me hablas?",
    "servicio": "¿De qué servicio o aplicación me hablas?",
    "producto": "¿Qué producto necesitas?",
    "fecha_hora_pedido": "¿Qué día y a qué hora se hizo el pedido?",
    "fecha": "¿Para qué fecha?",
    "usuario": "¿Qué usuario? Escríbelo como aparece en los logs (por ejemplo, u.vherrera).",
    "tema": "¿Sobre qué tema de las circulares?",
    "operacion": "¿Qué necesitas de esa fecha: saber si es día hábil, el siguiente día hábil o sumar días hábiles?",
}


def validar_parametros(h: Herramienta, params: dict[str, Any]) -> list[str]:
    """Errores de forma (no de contenido). Los valores `@pN.campo` los resuelve antes el ejecutor.
    Un dato obligatorio que falta se devuelve como la pregunta que se le hace a la persona."""
    errores = []
    for k in params:
        if k not in h.parametros:
            errores.append(f"{h.nombre}: parámetro desconocido «{k}»")
    for k, spec in h.parametros.items():
        v = params.get(k)
        if v is None:
            if spec.get("requerido"):
                errores.append(PREGUNTA_POR_PARAMETRO.get(k, f"Me falta un dato para consultarlo ({k}). ¿Me lo indicas?"))
            continue
        esperado = TIPOS[spec["tipo"]]
        if not isinstance(v, esperado) or (esperado is int and isinstance(v, bool)):
            errores.append(f"{h.nombre}: «{k}» debe ser {spec['tipo']}")
        elif spec.get("enum") and (set(v) - set(spec["enum"]) if isinstance(v, list) else v not in spec["enum"]):
            errores.append(f"{h.nombre}: «{k}» fuera de los valores permitidos {spec['enum']}")
    return errores


def ejecutar_herramienta(nombre: str, ctx: Contexto, params: dict[str, Any]) -> ResultadoHerramienta:
    h = REGISTRO[nombre]
    errores = validar_parametros(h, params)
    if errores:
        return ResultadoHerramienta(estado="aclaracion", mensaje=" ".join(dict.fromkeys(errores)))
    res = h.fn(ctx, **{k: v for k, v in params.items() if v is not None})
    for e in res.evidencias:
        e.tool = nombre
        e.parametros = {k: v for k, v in params.items() if v is not None}
    return res


def catalogo() -> list[dict]:
    """Descripción de las herramientas para el planificador."""
    return [{"nombre": h.nombre, "dominio": h.dominio, "descripcion": h.descripcion, "parametros": h.parametros}
            for h in REGISTRO.values()]


# --------------------------------------------------------------------------- ayudas de formato
def cop(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def pct(valor: float) -> str:
    return f"{valor:.2f}".replace(".", ",") + " %"


def evidencia(tipo: str, titulo: str, texto: str, archivo: str, ubicacion: str = "", *, cliente_id: str | None = None,
              vigencia: Vigencia | None = None, datos: dict | None = None) -> Evidencia:
    return Evidencia(tipo=tipo, titulo=titulo, texto=texto, cliente_id=cliente_id,
                     fuente=Fuente(archivo=archivo, ubicacion=ubicacion), vigencia=vigencia, datos=datos or {})
