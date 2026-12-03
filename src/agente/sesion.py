"""Sesión por slots: se recuerda el cliente activo, el último tema, la fecha de referencia y la ÚLTIMA respuesta (sus
evidencias), nada más. No se guarda el historial crudo ni se reenvía al LLM.

`ultima` permite atender «explícamelo mejor» o «resúmelo» volviendo a redactar con las MISMAS evidencias, sin consultar de
nuevo. Aislamiento entre clientes: `ultima` se reemplaza con cada respuesta nueva (si la persona cambia de cliente, la
respuesta anterior deja de estar disponible) y un seguimiento solo puede usar los clientes de esa respuesta.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Sesion:
    cliente_activo: str | None = None
    ultimo_tema: list[dict] = field(default_factory=list)      # [{herramienta, parametros sin cliente_id}]
    fecha_referencia: str | None = None                        # AAAA-MM-DD; None = la de la configuración
    turnos: int = 0
    # {pregunta, evidencias: [dict], clientes: [id], notas, hay_sin_vigente, usa_calendario, fecha_ref} o None
    ultima: dict | None = None

    def a_dict(self) -> dict:
        return {"cliente_activo": self.cliente_activo, "ultimo_tema": self.ultimo_tema,
                "fecha_referencia": self.fecha_referencia, "turnos": self.turnos, "ultima": self.ultima}

    @staticmethod
    def desde_dict(d: dict) -> "Sesion":
        return Sesion(d.get("cliente_activo"), d.get("ultimo_tema") or [], d.get("fecha_referencia"), d.get("turnos", 0),
                      d.get("ultima"))
