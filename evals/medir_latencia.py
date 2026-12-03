"""Medición de latencia de punta a punta con el proveedor configurado (para comparar configuraciones del servidor).

Ejecuta un conjunto fijo de preguntas en orden, cada una en una sesión nueva, y registra por pregunta el tiempo total,
el de cada llamada al LLM y sus tokens, y si la respuesta pasó las comprobaciones automáticas del caso.
El orden importa: la 2.ª y 3.ª pregunta muestran si el servidor reutiliza el prompt del planificador.

Uso:  python evals/medir_latencia.py --etiqueta base --salida evals/latencia_base.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "src"))
sys.path.insert(0, str(AQUI))

import corredor  # noqa: E402
from agente.config import Config  # noqa: E402
from agente.grafo import Agente  # noqa: E402

CASOS = ["PRO-05", "CIR-01", "LOG-02"]       # protocolo, circular, logs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--etiqueta", required=True)
    ap.add_argument("--salida", required=True)
    ap.add_argument("--calentar", action="store_true", help="calienta el prompt del planificador antes de medir")
    a = ap.parse_args()
    os.environ.setdefault("RUNS_DIR", tempfile.mkdtemp(prefix="runs_latencia_"))
    agente = Agente(Config.desde_entorno())
    casos = {c["id"]: c for c in yaml.safe_load((AQUI / "casos_aceptacion.yaml").read_text(encoding="utf-8"))["casos"]}
    calentamiento = None
    if a.calentar:
        t = time.perf_counter()
        agente.calentar()
        calentamiento = round(time.perf_counter() - t, 1)
        print(f"calentamiento: {calentamiento} s", flush=True)
    filas = []
    for cid in CASOS:
        r, dt = corredor.correr(agente, casos[cid])
        ev = corredor.evaluar(casos[cid], r)
        llam = (r.auditoria or {}).get("llamadas_llm", [])
        fila = {"caso": cid, "total_s": round(dt, 1), "ok": ev["ok"], "fallos": ev["fallos"],
                "llamadas": [{"tarea": m["tarea"], "s": round(m["latencia_s"], 1), "entrada": m["tokens_entrada"], "salida": m["tokens_salida"]}
                             for m in llam],
                "palabras_respuesta": len(r.texto.split())}
        filas.append(fila)
        detalle = "; ".join(f"{x['tarea']} {x['s']} s ({x['entrada']}→{x['salida']} tok)" for x in fila["llamadas"])
        print(f"{cid}: {fila['total_s']} s · {'OK' if fila['ok'] else 'FALLA'} · {detalle} · {fila['palabras_respuesta']} palabras", flush=True)
    total = round(sum(f["total_s"] for f in filas), 1)
    print(f"TOTAL {total} s · media {round(total / len(filas), 1)} s por pregunta", flush=True)
    Path(a.salida).write_text(json.dumps({"etiqueta": a.etiqueta, "modelo": agente.llm.modelo, "calentamiento_s": calentamiento,
                                          "preguntas": filas, "total_s": total}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
