"""Adaptador de Gemini SIN red: se reemplaza el cliente del SDK por uno falso que registra lo que se le envía.

Comprueba lo que se puede comprobar sin clave: que el plan estricto llega a Gemini sin las extensiones propias, que el SDK
acepta el esquema al construir la configuración, que la respuesta se convierte en un plan y que, si Gemini rechaza el
esquema estricto (400), el planificador vuelve al genérico. Lo que NO comprueba: que el servicio real acepte el esquema.
"""
import json
from types import SimpleNamespace

import pytest
from google.genai import errors, types

from agente.config import Config
from agente.llm.base import ErrorLLM
from agente.llm.gemini import GeminiLLM, esquema_para_gemini
from agente.nodos.planificar import esquema_plan_estricto, planificar

TEMAS = {"horario_mesa_ayuda": "Horario de la Mesa de Ayuda", "corte_despacho": "Corte de pedidos"}
PLAN_ESTRICTO = {"intencion": "consulta", "cliente_texto": None, "clientes_texto": [], "comparativa": False, "fecha": None,
                 "pasos": [{"id": "p1", "herramienta": "circular_vigente", "parametros": {"tema": "horario_mesa_ayuda"}}],
                 "aclaracion": None}
PLAN_GENERICO = {**PLAN_ESTRICTO, "pasos": [{"id": "p1", "herramienta": "circular_vigente",
                                             "parametros": [{"nombre": "tema", "valor": "horario_mesa_ayuda"}]}]}


class ClienteFalso:
    """Imita `client.models.generate_content`. `rechazar_estricto`: responde 400 si el esquema trae `anyOf` en los pasos."""
    def __init__(self, rechazar_estricto=False):
        self.rechazar_estricto, self.configs = rechazar_estricto, []
        self.models = self

    def generate_content(self, model, contents, config):
        self.configs.append(config)
        esq = config.response_json_schema
        estricto = "anyOf" in esq["properties"]["pasos"]["items"]
        if estricto and self.rechazar_estricto:
            raise errors.APIError(400, {"error": {"code": 400, "message": "schema too complex", "status": "INVALID_ARGUMENT"}})
        cuerpo = PLAN_ESTRICTO if estricto else PLAN_GENERICO
        return SimpleNamespace(text=json.dumps(cuerpo), usage_metadata=None)


def _gemini(cliente):
    g = GeminiLLM(Config.desde_entorno({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "clave-de-prueba"}))
    g.client = cliente
    return g


def test_el_esquema_que_va_a_gemini_no_trae_extensiones_propias_y_el_sdk_lo_acepta():
    esq = esquema_para_gemini(esquema_plan_estricto(TEMAS))
    assert "x-termina-en" not in json.dumps(esq)
    assert "x-termina-en" in json.dumps(esquema_plan_estricto(TEMAS))           # el original no se modifica
    cfg = types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=esq)
    assert cfg.response_json_schema["properties"]["pasos"]["items"]["anyOf"]
    # sin límites de listas ni títulos: con ellos Gemini respondió 400 «too many states» (medido el 3-dic-2026)
    assert not any(k in json.dumps(esq) for k in ('"maxItems"', '"minItems"', '"title"'))
    paso = next(p for p in esq["properties"]["pasos"]["items"]["anyOf"]
                if p["properties"]["herramienta"]["enum"] == ["calcular_despacho"])
    assert paso["properties"]["parametros"]["required"] == ["fecha_hora_pedido"]   # lo obligatorio, obligatorio


def test_gemini_recibe_el_plan_estricto_y_su_respuesta_se_convierte_en_plan():
    cliente = ClienteFalso()
    p = planificar(_gemini(cliente), "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?", "2026-12-02", None, None, temas=TEMAS)
    assert "anyOf" in cliente.configs[0].response_json_schema["properties"]["pasos"]["items"]
    assert [(x.herramienta, x.parametros) for x in p.pasos] == [("circular_vigente", {"tema": "horario_mesa_ayuda"})]


def test_si_gemini_rechaza_el_esquema_estricto_se_usa_el_generico_y_no_se_vuelve_a_intentar():
    cliente = ClienteFalso(rechazar_estricto=True)
    g = _gemini(cliente)
    p = planificar(g, "¿Hasta qué hora atiende la Mesa de Ayuda?", "2026-12-02", None, None, temas=TEMAS)
    assert p.pasos[0].parametros == {"tema": "horario_mesa_ayuda"} and g.rechaza_esquema_estricto
    planificar(g, "¿Y el corte de despacho?", "2026-12-02", None, None, temas=TEMAS)
    estrictos = ["anyOf" in c.response_json_schema["properties"]["pasos"]["items"] for c in cliente.configs]
    assert estrictos == [True, False, False]                     # 1 rechazo y después siempre el genérico


def test_otros_errores_de_gemini_no_activan_el_respaldo():
    class Caido(ClienteFalso):
        def generate_content(self, model, contents, config):
            raise errors.APIError(403, {"error": {"code": 403, "message": "API key not valid", "status": "PERMISSION_DENIED"}})
    g = _gemini(Caido())
    with pytest.raises(ErrorLLM, match="403"):
        planificar(g, "¿Hay incidentes?", "2026-12-02", None, None, temas=TEMAS)
    assert not getattr(g, "rechaza_esquema_estricto", False)


# --------------------------------------------------------------------------- picos de uso y cuota agotada
def _error_429(retry=None, por_dia=False):
    detalles = []
    if retry:
        detalles.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry})
    if por_dia:
        detalles.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]})
    return errors.APIError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED", "details": detalles}})


class ClientePico(ClienteFalso):
    """Falla con 429 las primeras `fallos` veces y después responde."""
    def __init__(self, fallos, error):
        super().__init__()
        self.fallos, self.error, self.llamadas = fallos, error, 0

    def generate_content(self, model, contents, config):
        self.llamadas += 1
        if self.llamadas <= self.fallos:
            raise self.error
        return super().generate_content(model, contents, config)


def test_un_pico_por_minuto_espera_lo_que_pide_gemini_y_responde(monkeypatch):
    esperas = []
    monkeypatch.setattr("agente.llm.base.time.sleep", esperas.append)
    cliente = ClientePico(2, _error_429("7s"))
    p = planificar(_gemini(cliente), "¿Hasta qué hora atiende la Mesa de Ayuda?", "2026-12-02", None, None, temas=TEMAS)
    assert p.pasos and cliente.llamadas == 3 and esperas == [8.0, 8.0]       # retryDelay + 1 s de margen


def test_la_cuota_diaria_agotada_no_se_reintenta_y_lo_dice_claro(monkeypatch):
    esperas = []
    monkeypatch.setattr("agente.llm.base.time.sleep", esperas.append)
    cliente = ClientePico(99, _error_429("30s", por_dia=True))
    with pytest.raises(ErrorLLM, match="cuota diaria"):
        planificar(_gemini(cliente), "¿Hay incidentes?", "2026-12-02", None, None, temas=TEMAS)
    assert cliente.llamadas == 1 and esperas == []


def test_una_espera_mayor_al_tope_no_se_hace_en_pantalla(monkeypatch):
    esperas = []
    monkeypatch.setattr("agente.llm.base.time.sleep", esperas.append)
    cliente = ClientePico(99, _error_429("300s"))
    with pytest.raises(ErrorLLM, match="429"):
        planificar(_gemini(cliente), "¿Hay incidentes?", "2026-12-02", None, None, temas=TEMAS)
    assert cliente.llamadas == 1 and esperas == []
