"""LLM Gemini mediante el SDK oficial `google-genai`.

Estado de verificación: el SDK acepta el esquema estricto del planificador al construir la configuración y el flujo está
probado con un cliente falso (tests/test_gemini.py). NO se ha ejecutado una llamada real: la cuota del nivel gratuito y que
el servicio acepte el esquema estricto quedan por comprobar con la clave. Si lo rechaza (400), el planificador usa el
genérico.
"""
from __future__ import annotations

import json

from ..config import Config
from .base import Cronometro, ErrorLLM, Estadisticas, Medicion, reintentar


def esquema_para_gemini(esquema):
    """Copia del esquema sin las extensiones propias del proyecto (claves «x-…», como `x-termina-en`, que solo entiende
    nuestra gramática de llama.cpp). Lo demás (type, properties, required, enum, anyOf, items, minItems, maxItems, title)
    está en el subconjunto de JSON Schema que documenta Gemini para la salida estructurada."""
    if isinstance(esquema, dict):
        return {k: esquema_para_gemini(v) for k, v in esquema.items() if not str(k).startswith("x-")}
    if isinstance(esquema, list):
        return [esquema_para_gemini(v) for v in esquema]
    return esquema


class GeminiLLM:
    proveedor = "gemini"

    def __init__(self, config: Config):
        if not config.llm_api_key:
            raise ErrorLLM("falta la clave: defina LLM_API_KEY o GEMINI_API_KEY (nunca en el código ni en el repositorio)")
        from google import genai
        self._genai = genai
        self.client = genai.Client(api_key=config.llm_api_key)
        self.modelo = config.llm_modelo or "gemini-2.5-flash"
        self.estadisticas = Estadisticas()

    def _generar(self, tarea: str, sistema: str, usuario: str, max_tokens: int, esquema: dict | None):
        from google.genai import errors, types
        cfg = {"system_instruction": sistema, "temperature": 0, "max_output_tokens": max_tokens}
        if esquema is not None:
            cfg.update(response_mime_type="application/json", response_json_schema=esquema_para_gemini(esquema))

        def llamar():
            try:
                return self.client.models.generate_content(model=self.modelo, contents=usuario,
                                                           config=types.GenerateContentConfig(**cfg))
            except errors.APIError as e:
                codigo = getattr(e, "code", 0)
                err = ErrorLLM(f"Gemini respondió {codigo or '?'}: {str(e)[:200]}")
                err.reintentable = codigo in (429, 500, 502, 503, 504)
                # 400 al pedir salida estructurada = el servicio no acepta ESE esquema (tamaño, anidación, palabra clave);
                # el planificador lo usa para volver al esquema genérico
                err.esquema_rechazado = codigo == 400 and esquema is not None
                raise err from e
            except Exception as e:  # red, DNS, etc.
                err = ErrorLLM(f"no se pudo llamar a Gemini: {type(e).__name__}")
                err.reintentable = False
                raise err from e

        with Cronometro() as c:
            resp = reintentar(llamar)
        u = getattr(resp, "usage_metadata", None)
        self.estadisticas.registrar(Medicion(tarea, self.proveedor, self.modelo, c.s,
                                             getattr(u, "prompt_token_count", None), getattr(u, "candidates_token_count", None)))
        if not resp.text:
            raise ErrorLLM("Gemini no devolvió texto (posible bloqueo de seguridad o límite de tokens)")
        return resp.text

    def estructurado(self, tarea: str, sistema: str, usuario: str, esquema: dict, max_tokens: int = 1024) -> dict:
        texto = self._generar(tarea, sistema, usuario, max_tokens, esquema)
        try:
            return json.loads(texto)
        except json.JSONDecodeError as e:
            raise ErrorLLM("Gemini no devolvió un JSON válido") from e

    def texto(self, tarea: str, sistema: str, usuario: str, max_tokens: int = 1024) -> str:
        return self._generar(tarea, sistema, usuario, max_tokens, None).strip()
