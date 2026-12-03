"""LLM local con servidor compatible con la API de OpenAI (llama.cpp `llama-server`).

Estado de verificación: el esquema JSON estructurado (`response_format: json_schema`) se verificó con Qwen3-4B Q4_K_M en un
proyecto anterior; en ESTE repositorio aún no se ha ejecutado contra un servidor real.
"""
from __future__ import annotations

import json

import httpx

from ..config import Config
from .base import Cronometro, ErrorLLM, Estadisticas, Medicion, reintentar
from .gramatica import esquema_a_gbnf


class LocalLLM:
    proveedor = "local"

    def __init__(self, config: Config):
        self.base = config.llm_base_url.rstrip("/")
        self.modelo = config.llm_modelo or "qwen3-4b"
        self.timeout = config.llm_timeout_s
        self.key = config.llm_api_key
        self.estadisticas = Estadisticas()

    def _post(self, tarea: str, cuerpo: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}

        def llamar():
            try:
                r = httpx.post(f"{self.base}/chat/completions", json=cuerpo, headers=headers, timeout=self.timeout)
            except httpx.HTTPError as e:
                err = ErrorLLM(f"no se pudo conectar con el servidor local en {self.base}: {type(e).__name__}")
                err.reintentable = isinstance(e, httpx.TimeoutException)
                raise err from e
            if r.status_code == 429 or r.status_code >= 500:
                err = ErrorLLM(f"el servidor local respondió {r.status_code}")
                err.reintentable = True
                raise err
            if r.status_code >= 400:
                raise ErrorLLM(f"el servidor local rechazó la petición ({r.status_code}): {r.text[:200]}")
            return r.json()

        with Cronometro() as c:
            data = reintentar(llamar)
        uso = data.get("usage") or {}
        self.estadisticas.registrar(Medicion(tarea, self.proveedor, self.modelo, c.s, uso.get("prompt_tokens"), uso.get("completion_tokens")))
        return data

    def _cuerpo(self, sistema: str, usuario: str, max_tokens: int, extra: dict | None = None) -> dict:
        cuerpo = {"model": self.modelo, "temperature": 0, "max_tokens": max_tokens,
                  "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                  "chat_template_kwargs": {"enable_thinking": False}}
        cuerpo.update(extra or {})
        return cuerpo

    def estructurado(self, tarea: str, sistema: str, usuario: str, esquema: dict, max_tokens: int = 1024) -> dict:
        # Gramática propia (JSON compacto, todas las propiedades en orden, largos acotados) en vez de `response_format`:
        # ver agente/llm/gramatica.py. Parámetro `grammar`: extensión de llama.cpp a la API compatible con OpenAI.
        formato = {"grammar": esquema_a_gbnf(esquema)}
        data = self._post(tarea, self._cuerpo(sistema, usuario, max_tokens, formato))
        try:
            eleccion = data["choices"][0]
        except (KeyError, IndexError) as e:
            raise ErrorLLM("el modelo local no devolvió ninguna respuesta") from e
        if eleccion.get("finish_reason") == "length":
            # Observado con Qwen3-4B en el planificador: el plan llega al tope sin cerrar el JSON (no reproducido con la misma
            # petición enviada aparte). Se informa con el inicio y el final del texto para poder diagnosticarlo en la traza.
            txt = (eleccion.get("message") or {}).get("content") or ""
            raise ErrorLLM(f"el modelo local agotó el máximo de {max_tokens} tokens sin terminar el JSON "
                           f"(inicio: {txt[:120]!r} … final: {txt[-120:]!r})")
        try:
            return json.loads(eleccion["message"]["content"])
        except (KeyError, json.JSONDecodeError) as e:
            raise ErrorLLM("el modelo local no devolvió un JSON válido") from e

    def texto(self, tarea: str, sistema: str, usuario: str, max_tokens: int = 1024) -> str:
        data = self._post(tarea, self._cuerpo(sistema, usuario, max_tokens))
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError) as e:
            raise ErrorLLM("el modelo local no devolvió texto") from e
