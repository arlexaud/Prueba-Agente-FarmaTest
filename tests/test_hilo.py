"""Continuidad de la conversación: aclaraciones que se responden, seguimientos sin planificador, historial para el
planificador y preguntas de datos faltantes en lenguaje natural."""
import json

import pytest

from agente.config import Config
from agente.contexto import construir_contexto
from agente.conversacion import es_seguimiento, respuesta_a_aclaracion
from agente.grafo import Agente
from agente.herramientas.base import ejecutar_herramienta
from agente.llm.base import ErrorLLM
from agente.llm.simulado import SimuladoLLM
from agente.sesion import Sesion

HORARIO = "¿Cuál es el horario de recepción?"


@pytest.fixture()
def cfg(tmp_path):
    return Config.desde_entorno({"RUNS_DIR": str(tmp_path / "runs")})


@pytest.fixture()
def agente(cfg):
    return Agente(cfg)


def _clientes_de(r):
    return {e.cliente_id for e in r.evidencias if e.cliente_id}


# --------------------------------------------------------------------------- aclaración que se responde
@pytest.mark.parametrize("respuesta", ["San Rafael", "la Clínica San Rafael", "para la clínica san rafael", "Clínica San Rafael (CLI-001)",
                                       "la primera", "CLI-001"])
def test_la_respuesta_a_una_aclaracion_continua_la_pregunta_original(agente, respuesta):
    res = agente.consultar(HORARIO, Sesion())
    assert res.respuesta.comportamiento == "aclaracion" and res.sesion.pendiente["pregunta"] == HORARIO
    r2 = agente.consultar(respuesta, res.sesion)
    assert r2.respuesta.comportamiento == "respuesta", r2.respuesta.texto
    assert _clientes_de(r2.respuesta) == {"CLI-001"}
    assert r2.sesion.pendiente is None and r2.sesion.cliente_activo == "CLI-001"


def test_la_traza_guarda_lo_que_escribio_la_persona_y_la_respuesta(agente, cfg):
    s = agente.consultar(HORARIO, Sesion()).sesion
    agente.consultar("San Rafael", s)
    ultima = json.loads((cfg.runs_dir / "trazas.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert ultima["mensaje_usuario"] == "San Rafael" and ultima["pregunta"].startswith(HORARIO)
    assert ultima["respuesta"] and ultima["comportamiento"] == "respuesta"


def test_una_pregunta_nueva_no_se_pega_a_la_aclaracion_pendiente(agente):
    s = agente.consultar(HORARIO, Sesion()).sesion
    r = agente.consultar("¿Hay algún incidente activo ahora?", s)
    assert r.respuesta.comportamiento == "respuesta" and not _clientes_de(r.respuesta)
    assert r.sesion.pendiente is None


def test_un_ok_no_borra_la_aclaracion_pendiente(agente):
    s = agente.consultar(HORARIO, Sesion()).sesion
    s = agente.consultar("ok", s).sesion
    assert s.pendiente and s.pendiente["pregunta"] == HORARIO
    assert _clientes_de(agente.consultar("Vida Plena", s).respuesta) == {"CLI-002"}


def test_unir_respuesta_reglas():
    reg = construir_contexto(Config.desde_entorno({}), "2026-12-02").clientes
    p = {"pregunta": HORARIO, "opciones": ["Clínica San Rafael (CLI-001)", "Aseguradora de Salud Vida Plena (CLI-002)"]}
    assert respuesta_a_aclaracion("la segunda", p, reg) == f"{HORARIO} — Aseguradora de Salud Vida Plena (CLI-002)"
    assert respuesta_a_aclaracion("¿Cuál es el precio de la insulina para Vida Plena y el horario?", p, reg) is None
    assert respuesta_a_aclaracion("San Rafael", None, reg) is None


# --------------------------------------------------------------------------- seguimiento sin planificador
@pytest.mark.parametrize("q", ["no entiendo", "No entiendo la respuesta", "explícamelo mejor", "¿me lo puedes resumir?",
                               "pero no te entendí", "en otras palabras por favor", "¿qué significa eso?"])
def test_frases_de_seguimiento(q):
    assert es_seguimiento(q)


@pytest.mark.parametrize("q", ["¿Cuál es el horario de San Rafael?", "explícame el procedimiento de entrega del HUN",
                               "no entiendo cómo se calcula la multa de Vida Plena"])
def test_no_son_seguimiento(q):
    assert not es_seguimiento(q)


class PlanificadorCaido(SimuladoLLM):
    def __init__(self, base):
        super().__init__(base.clientes, base.servicios, [])
        self.productos = base.productos
        self.planes = 0

    def estructurado(self, tarea, *a, **k):
        if tarea == "planificar":
            self.planes += 1
            if self.planes > 1:
                raise ErrorLLM("el seguimiento no debía llamar al planificador")
        return super().estructurado(tarea, *a, **k)


def test_no_entiendo_redacta_de_nuevo_sin_planificar_y_sin_otro_cliente(cfg):
    base = Agente(cfg)
    a = Agente(cfg, llm=PlanificadorCaido(base.llm))
    s = a.consultar("¿Qué multa hay por retrasarse en una entrega al Hospital Universitario del Norte?", Sesion()).sesion
    r = a.consultar("no entiendo", s).respuesta
    assert r.comportamiento == "respuesta" and _clientes_de(r) == {"CLI-003"}


# --------------------------------------------------------------------------- historial para el planificador
class Espia(SimuladoLLM):
    def __init__(self, base):
        super().__init__(base.clientes, base.servicios, [])
        self.productos = base.productos
        self.entradas = []

    def estructurado(self, tarea, sistema, usuario, *a, **k):
        if tarea == "planificar":
            self.entradas.append(json.loads(usuario))
        return super().estructurado(tarea, sistema, usuario, *a, **k)


def test_el_planificador_recibe_los_ultimos_turnos_y_el_redactor_no(cfg):
    base = Agente(cfg)
    esp = Espia(base.llm)
    a = Agente(cfg, llm=esp)
    s = Sesion()
    for q in ["¿Hay algún incidente activo ahora?", "¿Cuál fue la disponibilidad de facturación en las últimas 24 horas?",
              "¿Y la del ERP?", "¿Y la del WMS?", "¿Y la de trazatest?"]:
        s = a.consultar(q, s).sesion
    hist = esp.entradas[-1]["historial"]
    assert len(hist) == 3 and hist[-1]["persona"] == "¿Y la del WMS?" and hist[0]["agente"]
    assert all(len(t["agente"]) <= 161 for t in hist)


# --------------------------------------------------------------------------- datos faltantes en lenguaje natural
def test_un_dato_faltante_se_pide_como_pregunta_y_no_como_error_tecnico():
    ctx = construir_contexto(Config.desde_entorno({}), "2026-12-02")
    r = ejecutar_herramienta("calcular_despacho", ctx, {})
    assert r.estado == "aclaracion" and r.mensaje == "¿Qué día y a qué hora se hizo el pedido?"
    assert "parámetro" not in r.mensaje and "calcular_despacho" not in r.mensaje


def test_saludar_de_nuevo_no_repite_la_presentacion(agente):
    s = agente.consultar("¿Hay algún incidente activo ahora?", Sesion()).sesion
    r = agente.consultar("hola", s).respuesta
    assert "Soy" not in r.texto and not r.opciones


def test_una_aclaracion_del_llm_junto_a_pasos_validos_se_ignora():
    """Regresión: Qwen3-4B devolvió un paso correcto y, en «aclaracion», la palabra «aclaracion» o la misma pregunta."""
    from agente.modelos import Paso, Plan
    from agente.nodos.validar import validar_plan
    ctx = construir_contexto(Config.desde_entorno({}), "2026-12-02")
    for basura in ["aclaracion", "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?"]:
        plan = Plan(intencion="consulta", aclaracion=basura,
                    pasos=[Paso(id="p1", herramienta="circular_vigente", parametros={"tema": "horario_mesa_ayuda"})])
        assert validar_plan(plan, "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?", ctx, Sesion()).tipo == "ok"
    sin_pasos = Plan(intencion="consulta", aclaracion="¿A qué servicio te refieres?", pasos=[])
    assert validar_plan(sin_pasos, "¿a qué hora cierran?", ctx, Sesion()).tipo == "aclaracion"


# --------------------------------------------------------------------------- nombres parecidos: sugerir, nunca asumir
@pytest.mark.parametrize("texto,esperado", [("Hospital del Norte", ["CLI-003"]), ("san rafel", ["CLI-001"]),
                                            ("Santa Maria", ["CLI-005"]), ("hospital universitario", ["CLI-003"]),
                                            ("la vida útil mínima", []), ("Clínica del Sol", [])])
def test_parecidos(texto, esperado):
    reg = construir_contexto(Config.desde_entorno({}), "2026-12-02").clientes
    assert reg.parecidos(texto) == esperado


def test_un_nombre_parecido_se_sugiere_y_un_si_lo_acepta(agente):
    res = agente.consultar("¿Cuál es el horario de recepción del Hospital del Norte?", Sesion())
    r = res.respuesta
    assert r.comportamiento == "aclaracion" and "¿Te refieres a Hospital Universitario del Norte (CLI-003)?" in r.texto
    assert not r.evidencias
    for si in ["sí", "ok"]:
        r2 = agente.consultar(si, res.sesion).respuesta
        assert r2.comportamiento == "respuesta" and _clientes_de(r2) == {"CLI-003"}, (si, r2.texto)


def test_un_plan_solo_de_circulares_para_un_cliente_con_protocolo_agrega_la_seccion_que_corresponde():
    """Regresión (corrida con Qwen, PRO-07): el plan solo consultó circulares y la respuesta fue «no hay información»."""
    from agente.modelos import Paso, Plan
    from agente.nodos.validar import validar_plan
    ctx = construir_contexto(Config.desde_entorno({}), "2026-12-02")
    q = "¿Qué pasa con la facturación si no cumplimos el indicador de oportunidad con Vida Plena?"
    plan = Plan(intencion="consulta", pasos=[Paso(id="p1", herramienta="circular_vigente",
                                                  parametros={"tema": "precedencia_requisito_mas_exigente"})])
    v = validar_plan(plan, q, ctx, Sesion())
    assert [(p.herramienta, p.parametros.get("secciones"), p.parametros.get("cliente_id")) for p in v.pasos][-1] == \
        ("protocolo_consultar", ["penalidades"], "CLI-002")
    canales = Plan(intencion="consulta", pasos=[Paso(id="p1", herramienta="circular_vigente", parametros={"tema": "canales_clientes"})])
    assert [p.herramienta for p in validar_plan(canales, "¿Qué canales de atención tiene la Clínica San Rafael?", ctx, Sesion()).pasos] \
        == ["circular_vigente"]


def test_el_simulado_entiende_una_referencia_al_tema_anterior(agente):
    """«¿y los sábados?» tras el horario de San Rafael: mismo tema y mismo cliente (antes: fuera de alcance)."""
    s = agente.consultar("¿Cuál es el horario de recepción?", Sesion()).sesion
    s = agente.consultar("San Rafael", s).sesion
    r = agente.consultar("¿y los sábados?", s).respuesta
    assert r.comportamiento == "respuesta" and _clientes_de(r) == {"CLI-001"}
    assert "Sábados de 7:00 a.m. a 11:00 a.m." in " ".join(e.texto for e in r.evidencias)
