"""Sesión por slots: solo se recuerda el cliente activo, el último tema y la fecha de referencia. No se guarda el historial
crudo ni se reenvía al LLM: así un cliente no puede «arrastrar» datos del anterior."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Sesion:
    cliente_activo: str | None = None
    ultimo_tema: list[dict] = field(default_factory=list)      # [{herramienta, parametros sin cliente_id}]
    fecha_referencia: str | None = None                        # AAAA-MM-DD; None = la de la configuración
    turnos: int = 0

    def a_dict(self) -> dict:
        return {"cliente_activo": self.cliente_activo, "ultimo_tema": self.ultimo_tema,
                "fecha_referencia": self.fecha_referencia, "turnos": self.turnos}

    @staticmethod
    def desde_dict(d: dict) -> "Sesion":
        return Sesion(d.get("cliente_activo"), d.get("ultimo_tema") or [], d.get("fecha_referencia"), d.get("turnos", 0))
