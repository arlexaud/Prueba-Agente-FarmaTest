"""Conversación de varios turnos con el LLM configurado, para revisar a mano la naturalidad y la continuidad del hilo.
Imprime cada turno con su comportamiento, su texto y el tiempo; guarda todo en JSON si se pide.

    $env:LLM_PROVIDER='local'; python evals/probar_hilo.py [--salida res.json] ["mensaje" ...]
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
from agente.sesion import Sesion  # noqa: E402

GUION = [
    "hola",
    "¿Cuál es el horario de recepción?",
    "San Rafael",
    "¿y los sábados?",
    "no entiendo",
    "¿y para el Hospital Universitario del Norte?",
    "gracias",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mensajes", nargs="*")
    ap.add_argument("--salida")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    agente = Agente(Config.desde_entorno())
    print("proveedor:", agente.llm.proveedor, agente.llm.modelo, "| calentado:", agente.calentar(), flush=True)
    sesion, turnos = Sesion(), []
    for m in a.mensajes or GUION:
        t = time.perf_counter()
        res = agente.consultar(m, sesion)
        if res.pendiente:                                    # el guion no aprueba acciones: se rechazan
            res = agente.decidir(res.pendiente, "rechazar", sesion=res.sesion)
        sesion = res.sesion
        r = res.respuesta
        fila = {"persona": m, "comportamiento": r.comportamiento, "texto": r.texto, "opciones": r.opciones,
                "clientes_evidencia": sorted({e.cliente_id for e in r.evidencias if e.cliente_id}),
                "verificacion": None if r.verificacion is None else r.verificacion.ok, "s": round(time.perf_counter() - t, 1)}
        turnos.append(fila)
        print(f"\nPERSONA: {m}\n{agente.config.nombre_agente} [{r.comportamiento}, {fila['s']} s, verif={fila['verificacion']}, "
              f"clientes={fila['clientes_evidencia']}]:\n{r.texto}" + (f"\n  opciones: {r.opciones}" if r.opciones else ""), flush=True)
    if a.salida:
        Path(a.salida).write_text(json.dumps(turnos, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
