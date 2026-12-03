"""Motor de vigencia de circulares.

Algoritmo (docs de arquitectura §4.2):
  1. candidatas = reglas del tema;
  2. se descartan las que aún no rigen (fecha < desde);
  3. se descartan las vencidas (fecha > hasta);
  4. se descartan las reemplazadas: si la regla que las reemplaza ya rige (desde <= fecha), quedan fuera
     AUNQUE esa regla ya haya vencido (decisión: lo reemplazado no revive);
  5. 0 reglas -> «sin_vigente»; 1 -> «vigente»; 2 o más -> «conflicto» (se exponen todas).
Siempre se devuelven las descartadas con su motivo: alimentan la transparencia de la respuesta.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .corpus import Regla


@dataclass
class Descartada:
    regla: Regla
    motivo: str          # «aún no rige (desde 2026-09-07)», «venció el 2027-08-04», «reemplazada por CI-2025-012 desde …»


@dataclass
class ResultadoVigencia:
    tema: str
    fecha: str
    estado: Literal["vigente", "sin_vigente", "conflicto"]
    reglas: list[Regla] = field(default_factory=list)
    descartadas: list[Descartada] = field(default_factory=list)

    @property
    def circulares(self) -> list[str]:
        return [r.circular for r in self.reglas]


def temas(reglas: list[Regla]) -> list[str]:
    return sorted({r.tema for r in reglas})


def vigentes(reglas: list[Regla], tema: str, fecha: date | str) -> ResultadoVigencia:
    f = fecha if isinstance(fecha, date) else date.fromisoformat(fecha)
    candidatas = [r for r in reglas if r.tema == tema]
    if not candidatas:
        raise KeyError(f"tema de vigencia desconocido: {tema}")
    por_circular = {r.circular: r for r in candidatas}
    activas: list[Regla] = []
    descartadas: list[Descartada] = []
    for r in candidatas:
        if f < date.fromisoformat(r.desde):
            descartadas.append(Descartada(r, f"aún no rige (desde {r.desde})"))
            continue
        if r.hasta and f > date.fromisoformat(r.hasta):
            descartadas.append(Descartada(r, f"venció el {r.hasta}"))
            continue
        if r.reemplazada_por:
            nueva = por_circular.get(r.reemplazada_por)
            if nueva is not None and f >= date.fromisoformat(nueva.desde):
                descartadas.append(Descartada(r, f"reemplazada por {nueva.circular} desde {nueva.desde}"))
                continue
        activas.append(r)
    estado = "sin_vigente" if not activas else ("vigente" if len(activas) == 1 else "conflicto")
    return ResultadoVigencia(tema, f.isoformat(), estado, activas, descartadas)
