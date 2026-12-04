"""El conversor de JSON Schema a GBNF produce una gramática compacta, completa y acotada para los esquemas del proyecto."""
import re

import pytest

from agente.llm.gramatica import MAX_CARACTERES, esquema_a_gbnf
from agente.nodos.planificar import esquema_plan


def _reglas(g: str) -> dict[str, str]:
    return dict(l.split(" ::= ", 1) for l in g.strip().splitlines())


def test_plan_todas_las_propiedades_en_orden_y_sin_espacios():
    g = esquema_a_gbnf(esquema_plan())
    r = _reglas(g)
    claves = re.findall(r'\\"(\w+)\\":', r["plan"])
    assert claves == list(esquema_plan()["properties"])          # todas, en el orden del esquema
    assert "space" not in g and "\\n" not in g.replace("\\x7F", "")  # ninguna regla admite espacios ni saltos de línea
    assert r["root"] == "plan"


def test_textos_y_listas_acotados():
    g = esquema_a_gbnf(esquema_plan())
    assert f"char{{0,{MAX_CARACTERES}}}" in g
    assert all("{0,7}" in cuerpo for n, cuerpo in _reglas(g).items() if cuerpo.startswith('"["'))


def test_enum_como_literales_json():
    r = _reglas(esquema_a_gbnf(esquema_plan()))
    assert r["plan-intencion"] == ('"\\"consulta\\"" | "\\"fuera_de_alcance\\"" | "\\"rechazo\\"" | "\\"accion\\"" | '
                                   '"\\"conversacion\\"" | "\\"seguimiento\\""')


def test_esquemas_del_juez_y_del_subagente_se_convierten():
    from juez import ESQUEMA
    assert "veredicto" in esquema_a_gbnf(ESQUEMA)
    esquema_sub = {"title": "Paso", "type": "object", "required": ["herramienta", "parametros"],
                   "properties": {"herramienta": {"type": "string", "enum": ["a", "b"]},
                                  "parametros": {"type": "array", "items": {"type": "object", "properties": {"nombre": {"type": "string"}, "valor": {"type": "string"}}}}}}
    assert "parametros" in esquema_a_gbnf(esquema_sub)


@pytest.mark.parametrize("malo", [{"type": "integer"}, {"type": "object", "properties": {"x": {"$ref": "http://fuera"}}},
                                  {"type": "object"}, {"enum": [1, 2]}])
def test_construcciones_no_soportadas_fallan_en_vez_de_adivinar(malo):
    with pytest.raises(ValueError):
        esquema_a_gbnf(malo)


def test_plan_estricto_cada_paso_es_una_herramienta_con_sus_parametros():
    """Regresión (sondeo del 3-dic-2026): con `parametros` como lista libre, Qwen3-4B dejó vacíos los parámetros en 19 de 24
    planes. En el plan estricto cada paso es una herramienta del catálogo con SUS parámetros, temas y secciones cerrados."""
    from agente.herramientas.base import REGISTRO
    from agente.nodos.planificar import esquema_plan_estricto
    r = _reglas(esquema_a_gbnf(esquema_plan_estricto({"corte_despacho": "x", "ans": "y"})))
    herramientas = {c.strip('"\\') for n, c in r.items() if n.endswith("-herramienta")}
    assert herramientas == set(REGISTRO)
    vig = next(c for n, c in r.items() if n.endswith("-parametros") and '\\"tema\\":' in c and '\\"servicio\\":' in c)
    assert "string" not in vig.split('\\"tema\\":')[1].split('","')[0]          # el tema es una lista cerrada, no texto
    assert not any('\\"cliente_id\\"' in c for c in r.values())                   # el cliente lo resuelve el código
    sec = next(c for n, c in r.items() if n.endswith("-secciones"))
    assert ")? " not in sec                                                        # al menos una sección


def test_la_aclaracion_es_una_pregunta_que_termina_en_el_primer_signo():
    from agente.nodos.planificar import esquema_plan_estricto
    r = _reglas(esquema_a_gbnf(esquema_plan_estricto({"a": "b"})))
    assert r["plan-aclaracion-0"].endswith('"?" "\\""') and "?]" in r["plan-aclaracion-0-car"]


def test_desde_estricto_convierte_y_descarta_nulos():
    from agente.nodos.planificar import _desde_estricto
    crudo = {"pasos": [{"id": "p1", "herramienta": "protocolo_consultar", "parametros": {"secciones": ["penalidades", "contactos"]}},
                       {"id": "p2", "herramienta": "circular_vigente", "parametros": {"tema": "ans", "fecha": None, "servicio": None}}]}
    out = _desde_estricto(crudo)["pasos"]
    assert out[0]["parametros"] == [{"nombre": "secciones", "valor": "penalidades,contactos"}]
    assert out[1]["parametros"] == [{"nombre": "tema", "valor": "ans"}]


def test_el_modelo_local_recibe_el_plan_estricto_y_el_simulado_el_generico():
    from agente.nodos.planificar import planificar

    class Grabadora:
        def __init__(self, proveedor):
            self.proveedor, self.esquemas = proveedor, []

        def estructurado(self, tarea, sistema, usuario, esquema, max_tokens=1024):
            self.esquemas.append(esquema)
            return {"intencion": "consulta", "cliente_texto": None, "clientes_texto": [], "comparativa": False, "fecha": None,
                    "pasos": [{"id": "p1", "herramienta": "logs_incidentes_activos", "parametros": {"tipo": None}}]
                    if self.proveedor == "local" else
                    [{"id": "p1", "herramienta": "logs_incidentes_activos", "parametros": []}], "aclaracion": None}

    local, otro = Grabadora("local"), Grabadora("simulado")
    p = planificar(local, "¿hay incidentes?", "2026-12-02", None, None, temas={"ans": "x"})
    planificar(otro, "¿hay incidentes?", "2026-12-02", None, None, temas={"ans": "x"})
    assert "anyOf" in local.esquemas[0]["properties"]["pasos"]["items"]
    assert "anyOf" not in otro.esquemas[0]["properties"]["pasos"]["items"]
    assert p.pasos[0].herramienta == "logs_incidentes_activos" and p.pasos[0].parametros == {}
