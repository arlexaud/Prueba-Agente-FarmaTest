"""Interfaz de línea de comandos.

    python -m agente.cli                       conversación interactiva
    python -m agente.cli -p "¿...?" [-f 2026-12-07]   una sola pregunta
Variables: LLM_PROVIDER, AGENTE_NOMBRE, FECHA_REFERENCIA (ver .env.example).
"""
from __future__ import annotations

import argparse
import sys

from .config import Config
from .grafo import Agente, Resultado
from .modelos import Respuesta
from .sesion import Sesion


def formatear(r: Respuesta, detalle: bool = False) -> str:
    partes = [r.texto.strip()]
    if r.opciones:
        partes.append("Opciones:\n" + "\n".join(f"  - {o}" for o in r.opciones))
    if r.evidencias:
        partes.append("Fuentes:\n" + "\n".join(
            f"  [{e.id}] {e.fuente.archivo}" + (f" ({e.fuente.ubicacion})" if e.fuente.ubicacion else "")
            + (f" · vigente {e.vigencia.desde}" + (f" a {e.vigencia.hasta}" if e.vigencia.hasta else " en adelante") if e.vigencia and e.vigencia.desde else "")
            for e in r.evidencias))
    if r.notas:
        partes.append("Notas:\n" + "\n".join(f"  - {n}" for n in r.notas))
    if detalle and r.verificacion:
        partes.append("Verificación: " + ("correcta" if r.verificacion.ok else "FALLÓ") + "\n" + "\n".join(
            f"  [{'ok' if c['ok'] else 'X'}] {c['nombre']} {c['detalle']}".rstrip() for c in r.verificacion.chequeos))
    return "\n\n".join(partes)


def _decidir(agente: Agente, res: Resultado, entrada=input) -> Resultado:
    a = res.pendiente.accion
    print(formatear(res.pendiente.respuesta_previa))
    while True:
        op = entrada("\n¿Apruebas el borrador? [a]probar / [e]ditar / [r]echazar: ").strip().lower()
        if op in ("a", "aprobar"):
            return agente.decidir(res.pendiente, "aprobar", sesion=res.sesion)
        if op in ("r", "rechazar"):
            return agente.decidir(res.pendiente, "rechazar", sesion=res.sesion)
        if op in ("e", "editar"):
            cuerpo = entrada("Nuevo cuerpo del ticket (una línea): ").strip()
            return agente.decidir(res.pendiente, "editar", cuerpo=cuerpo or a.cuerpo, sesion=res.sesion)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agente.cli")
    ap.add_argument("-p", "--pregunta")
    ap.add_argument("-f", "--fecha", help="fecha de referencia AAAA-MM-DD")
    ap.add_argument("-d", "--detalle", action="store_true", help="muestra la verificación")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    config = Config.desde_entorno()
    agente = Agente(config)
    nombre = config.nombre_agente
    sesion = Sesion(fecha_referencia=a.fecha)
    if a.pregunta:
        res = agente.consultar(a.pregunta, sesion)
        if res.pendiente:
            res = _decidir(agente, res)
        print(formatear(res.respuesta, a.detalle))
        return 0
    print(f"{nombre} · proveedor {agente.llm.proveedor} ({agente.llm.modelo}). Escribe /salir para terminar, /fecha AAAA-MM-DD para cambiar la fecha.")
    while True:
        try:
            q = input("\nTú: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q in ("/salir", "/exit"):
            return 0
        if q.startswith("/fecha "):
            sesion.fecha_referencia = q.split(maxsplit=1)[1]
            print(f"Fecha de referencia: {sesion.fecha_referencia}")
            continue
        res = agente.consultar(q, sesion)
        if res.pendiente:
            res = _decidir(agente, res)
        sesion = res.sesion
        sesion.fecha_referencia = sesion.fecha_referencia or a.fecha
        print(f"\n{nombre}: " + formatear(res.respuesta, a.detalle))


if __name__ == "__main__":
    raise SystemExit(main())
