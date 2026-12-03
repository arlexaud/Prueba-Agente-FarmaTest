"""Prueba rápida de conversación natural con el proveedor configurado (pensada para el modelo local).
Uso: LLM_PROVIDER=local python evals/probar_conversacion.py"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import os  # noqa: E402

os.environ.setdefault("RUNS_DIR", tempfile.mkdtemp(prefix="runs_conv_"))
from agente.config import Config  # noqa: E402
from agente.grafo import Agente  # noqa: E402
from agente.sesion import Sesion  # noqa: E402

a = Agente(Config.desde_entorno())
conversacion = [("¿Qué puedes hacer?", None), ("¿Qué circulares tienes vigentes?", None),
                ("¿Qué multa hay por retrasarse en una entrega al Hospital Universitario del Norte?", "s"),
                ("Explícamelo en otras palabras", "s"), ("¿Cuál es la capital de Francia?", None)]
s = Sesion()
for q, mantener in conversacion:
    t = time.perf_counter()
    res = a.consultar(q, s if mantener else Sesion())
    r = res.respuesta
    if mantener:
        s = res.sesion
    plan = r.plan.intencion if r.plan else "-"
    print(f"\n«{q}» → {r.comportamiento} (intención del plan: {plan}) · {time.perf_counter() - t:.0f} s"
          f" · verificación: {None if r.verificacion is None else r.verificacion.ok}", flush=True)
    print("   " + r.texto.replace("\n", " ")[:420], flush=True)
