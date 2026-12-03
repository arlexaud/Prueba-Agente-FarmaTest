"""Sonda rápida del proveedor de LLM configurado: una llamada estructurada (plan) y una de texto (síntesis).
Mide latencia y comprueba que el JSON cumple el esquema. Uso: LLM_PROVIDER=local python evals/sonda_llm.py"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agente.config import Config  # noqa: E402
from agente.contexto import construir_contexto  # noqa: E402
from agente.herramientas.precios import catalogo_productos  # noqa: E402
from agente.llm.base import crear_llm  # noqa: E402
from agente.nodos.planificar import planificar, sistema_planificador  # noqa: E402

cfg = Config.desde_entorno()
ctx = construir_contexto(cfg)
llm = crear_llm(cfg, ctx.clientes, ctx.corpus.servicios(), [p["nombre"] for p in catalogo_productos(ctx).values()])
print(f"proveedor={llm.proveedor} modelo={llm.modelo} largo del prompt del planificador={len(sistema_planificador())} caracteres")
for q in ["¿Qué penalidad aplica la Clínica San Rafael si entregamos fuera de la ventana horaria?",
          "Se cayó facturación, ¿a quién escalo y en cuánto tiempo responden?"]:
    t = time.perf_counter()
    plan = planificar(llm, q, "2026-12-02", None, None)
    print(f"\n{q}\n  {time.perf_counter() - t:.1f} s -> {json.dumps(plan.model_dump(), ensure_ascii=False)}")
t = time.perf_counter()
txt = llm.texto("sintetizar", "Responde en una frase y cita [E1].", json.dumps({"evidencias": [{"id": "E1", "texto": "La penalidad es del 2% del valor de la factura."}]}), 80)
print(f"\nsíntesis {time.perf_counter() - t:.1f} s -> {txt}")
for m in llm.estadisticas.llamadas:
    print(f"  {m.tarea}: {m.latencia_s:.1f} s, tokens {m.tokens_entrada} -> {m.tokens_salida}")
