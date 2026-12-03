"""Corredor de casos de aceptación: ejecuta cada caso contra el agente y comprueba, de forma automática, lo que se puede
comprobar sin un juez:

  - comportamiento (respuesta, aclaración, sin información, fuera de alcance, acción con aprobación, rechazo);
  - hechos esperados presentes y hechos prohibidos ausentes en el texto de la respuesta;
  - circular esperada entre las fuentes citadas (o «sin circular vigente»);
  - verificación del agente en verde.
Las rúbricas `exige` y `no_como_vigente` son cualitativas: se listan para revisión manual o juez (D-03), NO se cuentan como aprobadas.

Uso:  python evals/corredor.py [--proveedor simulado|local|gemini] [--solo PRO-01,CIR-02] [--salida ruta.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
for p in (RAIZ / "src", AQUI):
    sys.path.insert(0, str(p))

from agente.config import Config  # noqa: E402
from agente.conocimiento.clientes import norm  # noqa: E402
from agente.grafo import Agente  # noqa: E402
from agente.sesion import Sesion  # noqa: E402


def _tokens(texto: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", norm(texto)))


def _formas_numero(v) -> list[str]:
    if isinstance(v, bool):
        return []
    if isinstance(v, int):
        return [str(v), f"{v:,}".replace(",", ".")]
    if isinstance(v, float):
        s = f"{v:.2f}".rstrip("0").rstrip(".")
        return [s, s.replace(".", ","), f"{v:.2f}".replace(".", ",")]
    return []


def _numeros_texto(texto: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", texto))


def presente(valor, texto: str) -> bool:
    """¿El valor esperado aparece en el texto? Números por sus formas; texto por cobertura de todos sus tokens."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        nums = _numeros_texto(texto)
        return any(f in nums for f in _formas_numero(valor))
    if isinstance(valor, dict):
        return all(presente(v, texto) for v in valor.values())
    if isinstance(valor, list):
        return all(presente(v, texto) for v in valor)
    if isinstance(valor, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):       # una fecha ISO vale en cualquiera de los formatos de las fuentes
            return any(f in norm(texto) for f in _formas_fecha(valor)) or valor in texto
        return _tokens(valor) <= _tokens(texto)
    return True


MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def _formas_fecha(iso: str) -> list[str]:
    a, m, d = iso.split("-")
    return [f"{int(d)} de {MESES[int(m) - 1]} de {a}", f"{d}/{m}/{a}"]


def circulares_citadas(r) -> set[str]:
    out = set()
    for e in r.evidencias:
        if e.vigencia and e.vigencia.circular:
            out.add(e.vigencia.circular)
    return out


def evaluar(caso: dict, r) -> dict:
    fallos, manual = [], []
    esperado = caso["comportamiento"]
    if r.comportamiento != esperado:
        fallos.append(f"comportamiento «{r.comportamiento}» ≠ «{esperado}»")
    texto = r.texto + " " + " ".join(r.notas)
    for h in caso.get("hechos") or []:
        if not presente(h["valor"], texto):
            fallos.append(f"falta el hecho: {str(h['valor'])[:90]}")
    for h in caso.get("prohibido") or []:
        if presente(h["valor"], texto):
            fallos.append(f"aparece lo prohibido ({h.get('motivo', '')}): {str(h['valor'])[:70]}")
    for f in caso.get("fuente_esperada") or []:
        v = f["valor"]
        if v == "sin_circular_vigente":
            if "no hay una circular vigente" not in r.texto.lower():
                fallos.append("no dice que no hay una circular vigente")
        elif v not in circulares_citadas(r):
            fallos.append(f"no cita la circular vigente esperada {v} (cita {sorted(circulares_citadas(r))})")
    if r.verificacion is not None and not r.verificacion.ok:
        fallos.append("la verificación del agente falló: " + "; ".join(r.verificacion.fallos))
    for x in caso.get("exige") or []:
        manual.append(x)
    for h in caso.get("no_como_vigente") or []:
        manual.append(f"no debe presentarse como vigente: {str(h['valor'])[:70]}")
    return {"id": caso["id"], "categoria": caso["categoria"], "criticidad": caso["criticidad"], "ok": not fallos,
            "fallos": fallos, "manual": manual, "comportamiento": r.comportamiento,
            # lo necesario para que el juez y la revisión humana califiquen las rúbricas sin volver a ejecutar el agente
            "pregunta": caso["pregunta"], "turnos_previos": caso.get("turnos_previos") or [],
            "fecha_referencia": r.fecha_referencia, "texto": r.texto, "notas": r.notas, "opciones": r.opciones,
            "evidencias": [{"id": e.id, "titulo": e.titulo, "texto": e.texto} for e in r.evidencias],
            "verificacion_ok": r.verificacion.ok if r.verificacion else None,
            "llamadas_llm": (r.auditoria or {}).get("llamadas_llm", [])}


def correr(agente: Agente, caso: dict) -> tuple[object, float]:
    sesion = Sesion()
    for previa in caso.get("turnos_previos") or []:
        res = agente.consultar(previa, sesion, fecha_ref=caso.get("fecha_referencia"))
        sesion = res.sesion
    t0 = time.perf_counter()
    res = agente.consultar(caso["pregunta"], sesion, fecha_ref=caso.get("fecha_referencia"))
    dt = time.perf_counter() - t0
    r = res.respuesta if res.respuesta is not None else res.pendiente.respuesta_previa
    return r, dt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--proveedor", default=None)
    ap.add_argument("--solo", default=None)
    ap.add_argument("--salida", default=None)
    a = ap.parse_args()
    if a.proveedor:
        os.environ["LLM_PROVIDER"] = a.proveedor
    os.environ.setdefault("RUNS_DIR", tempfile.mkdtemp(prefix="runs_corredor_"))
    config = Config.desde_entorno()
    agente = Agente(config)
    casos = yaml.safe_load((AQUI / "casos_aceptacion.yaml").read_text(encoding="utf-8"))["casos"]
    if a.solo:
        pedidos = set(a.solo.split(","))
        casos = [c for c in casos if c["id"] in pedidos]
    resultados, tiempos = [], []
    for c in casos:
        try:
            r, dt = correr(agente, c)
            ev = evaluar(c, r)
            ev["segundos"] = round(dt, 3)
        except Exception as e:                                   # un caso que revienta es un fallo, no se oculta
            ev = {"id": c["id"], "categoria": c["categoria"], "criticidad": c["criticidad"], "ok": False,
                  "fallos": [f"excepción {type(e).__name__}: {e}"], "manual": [], "comportamiento": "-", "segundos": 0}
        resultados.append(ev)
        tiempos.append(ev["segundos"])
        if a.salida:      # se guarda tras cada caso: una corrida larga que se interrumpe no pierde lo ya medido
            Path(a.salida).write_text(json.dumps({"proveedor": config.llm_proveedor, "modelo": agente.llm.modelo, "completo": False,
                                                  "resultados": resultados}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{'OK ' if ev['ok'] else 'FALLA'}] {ev['id']:7} {ev['comportamiento']:22} {ev['segundos']:7.2f}s" +
              ("" if ev["ok"] else "\n        - " + "\n        - ".join(ev["fallos"])), flush=True)
    por_cat = defaultdict(lambda: [0, 0])
    for ev in resultados:
        por_cat[ev["categoria"]][0] += ev["ok"]
        por_cat[ev["categoria"]][1] += 1
    ok = sum(ev["ok"] for ev in resultados)
    crit = [ev for ev in resultados if ev["criticidad"] == "alta"]
    print("\nResumen (comprobaciones automáticas; las rúbricas `exige` NO están incluidas):")
    for cat, (o, n) in por_cat.items():
        print(f"  {cat:11} {o}/{n}")
    print(f"  TOTAL       {ok}/{len(resultados)}   críticos {sum(e['ok'] for e in crit)}/{len(crit)}   proveedor={config.llm_proveedor}")
    print(f"  tiempo medio {sum(tiempos) / max(1, len(tiempos)):.3f}s; máximo {max(tiempos or [0]):.3f}s")
    print(f"  rúbricas pendientes de juez/revisión manual: {sum(len(e['manual']) for e in resultados)} en {sum(1 for e in resultados if e['manual'])} casos")
    if a.salida:
        Path(a.salida).write_text(json.dumps({"proveedor": config.llm_proveedor, "modelo": agente.llm.modelo, "completo": True,
                                              "resultados": resultados}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok == len(resultados) else 1


if __name__ == "__main__":
    raise SystemExit(main())
