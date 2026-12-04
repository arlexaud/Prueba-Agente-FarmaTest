"""Adaptador de LLM propio (sin envoltorios de LangChain).

El LLM solo interviene en dos nodos: planificar (salida estructurada) y sintetizar (texto). Los hechos los decide código.
Toda implementación mide latencia y tokens por llamada.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import Config


class ErrorLLM(Exception):
    """Fallo del proveedor (red, cuota, formato). El grafo lo degrada con un mensaje claro; nunca inventa respuesta."""


@dataclass
class Medicion:
    tarea: str
    proveedor: str
    modelo: str
    latencia_s: float
    tokens_entrada: int | None = None
    tokens_salida: int | None = None


@dataclass
class Estadisticas:
    llamadas: list[Medicion] = field(default_factory=list)

    def registrar(self, m: Medicion) -> None:
        self.llamadas.append(m)

    def reiniciar(self) -> list[Medicion]:
        out, self.llamadas = self.llamadas, []
        return out


class LLM(Protocol):
    proveedor: str
    modelo: str
    estadisticas: Estadisticas

    def estructurado(self, tarea: str, sistema: str, usuario: str, esquema: dict, max_tokens: int = 1024) -> dict: ...
    def texto(self, tarea: str, sistema: str, usuario: str, max_tokens: int = 1024) -> str: ...


class Cronometro:
    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *a):
        self.s = time.perf_counter() - self.t0


ESPERA_MAXIMA_S = 65.0       # un pico por minuto se recupera en menos de un minuto; más que eso no se espera en pantalla


def reintentar(fn, intentos: int = 3, espera: float = 1.5):
    """Reintenta ante 429 y errores 5xx. Espera lo que pida el proveedor (`espera_s`, por ejemplo el `retryDelay` de
    Gemini ante un pico por minuto), con un tope de ESPERA_MAXIMA_S; si no lo dice, espera creciente (1,5 s, 3 s).
    `fn` debe lanzar ErrorLLM con atributo `reintentable`. Si el proveedor pide esperar más que el tope, no se espera."""
    ultimo = None
    for i in range(intentos):
        try:
            return fn()
        except ErrorLLM as e:
            ultimo = e
            if not getattr(e, "reintentable", False) or i == intentos - 1:
                raise
            pedido = getattr(e, "espera_s", None)
            if pedido is not None and pedido > ESPERA_MAXIMA_S:
                raise
            time.sleep(pedido + 1.0 if pedido is not None else espera * (2 ** i))
    raise ultimo  # pragma: no cover


def crear_llm(config: Config, clientes=None, servicios: list[str] | None = None, productos: list[str] | None = None) -> LLM:
    p = config.llm_proveedor
    if p == "simulado":
        from .simulado import SimuladoLLM
        return SimuladoLLM(clientes, servicios or [], productos or [])
    if p == "local":
        from .local import LocalLLM
        return LocalLLM(config)
    if p == "gemini":
        from .gemini import GeminiLLM
        return GeminiLLM(config)
    raise ValueError(f"proveedor desconocido: {p}")
