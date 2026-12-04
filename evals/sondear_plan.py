"""Sonda del planificador con el LLM configurado: para cada pregunta muestra el plan crudo, la validación del código,
los segundos y los tokens. No ejecuta herramientas ni redacta. Sirve para medir cambios del prompt o de la gramática.

    $env:LLM_PROVIDER='local'; python evals/sondear_plan.py [--salida res.json] ["pregunta" ...]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agente.config import Config  # noqa: E402
from agente.grafo import Agente  # noqa: E402
from agente.llm.base import ErrorLLM  # noqa: E402
from agente.nodos import planificar as n_planificar  # noqa: E402
from agente.nodos.validar import validar_plan  # noqa: E402
from agente.sesion import Sesion  # noqa: E402

PREGUNTAS = [
    "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?",
    "¿A qué hora es el corte para despachar pedidos el mismo día?",
    "Hice un pedido hoy lunes 7 de diciembre de 2026 a las 11:00 a.m. ¿Cuándo se despacha?",
    "¿Cuándo puedo entregar en el Hospital Universitario del Norte?",
    "¿Qué multa hay por retrasarse en una entrega al Hospital Universitario del Norte?",
    "¿Hay algún incidente activo ahora?",
    "¿Cuál es el precio de convenio de la Enoxaparina 40 mg para la Clínica San Rafael?",
    "qué circulares están vigentes hoy",
    "¿Qué documentos debo llevar para entregar en la Clínica San Rafael?",
    "¿Cuál es el correo de soporte de facturación?",
    "¿Cuántos errores tuvo el WMS entre las 10:00 y las 11:00?",
    "¿Quién es el ejecutivo de cuenta de Vida Plena?",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("preguntas", nargs="*")
    ap.add_argument("--salida")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    agente = Agente(Config.desde_entorno())
    print("proveedor:", agente.llm.proveedor, agente.llm.modelo, "| calentado:", agente.calentar(), flush=True)
    ctx = agente.contexto()
    filas = []
    for q in a.preguntas or PREGUNTAS:
        antes = len(agente.llm.estadisticas.llamadas)
        t = time.perf_counter()
        fila: dict = {"pregunta": q}
        try:
            plan = n_planificar.planificar(agente.llm, q, ctx.fecha_ref.isoformat(), None, None, temas=agente.temas)
            v = validar_plan(plan, q, ctx, Sesion())
            fila.update(plan={"intencion": plan.intencion, "cliente_texto": plan.cliente_texto, "aclaracion": plan.aclaracion,
                              "pasos": [{"h": p.herramienta, "p": p.parametros} for p in plan.pasos]},
                        validacion=v.tipo, pasos_validos=[{"h": p.herramienta, "p": p.parametros} for p in v.pasos],
                        descartados=v.descartados, mensaje=v.mensaje)
        except ErrorLLM as e:
            fila["error"] = str(e)
        fila["s"] = round(time.perf_counter() - t, 1)
        fila["tokens"] = [(m.tokens_entrada, m.tokens_salida) for m in agente.llm.estadisticas.llamadas[antes:]]
        filas.append(fila)
        print(json.dumps(fila, ensure_ascii=False), flush=True)
    if a.salida:
        Path(a.salida).write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
