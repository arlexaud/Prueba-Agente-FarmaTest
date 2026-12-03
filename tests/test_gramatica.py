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
