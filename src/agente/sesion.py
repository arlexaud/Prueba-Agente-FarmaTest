"""Sesión por slots: se recuerda el cliente activo, el último tema, la fecha de referencia, la ÚLTIMA respuesta (sus
evidencias), la aclaración pendiente y un historial corto de turnos.

`ultima` permite atender «explícamelo mejor» o «resúmelo» volviendo a redactar con las MISMAS evidencias, sin consultar de
nuevo. Aislamiento entre clientes: `ultima` se reemplaza con cada respuesta nueva (si la persona cambia de cliente, la
respuesta anterior deja de estar disponible) y un seguimiento solo puede usar los clientes de esa respuesta.

`pendiente` guarda la pregunta que quedó esperando un dato («¿para qué cliente?»): si el mensaje siguiente es la respuesta
(«San Rafael»), el código la une a la pregunta original y la conversación sigue sin que la persona repita todo.

`historial` son los últimos turnos (texto de la persona y comienzo de la respuesta). Solo lo ve el PLANIFICADOR, para
entender referencias («¿y los sábados?»); nunca llega al redactor, así que no puede ser fuente de datos de la respuesta.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_TURNOS_HISTORIAL = 3
MAX_CARACTERES_TURNO = 160


@dataclass
class Sesion:
    cliente_activo: str | None = None
    ultimo_tema: list[dict] = field(default_factory=list)      # [{herramienta, parametros sin cliente_id}]
    fecha_referencia: str | None = None                        # AAAA-MM-DD; None = la de la configuración
    turnos: int = 0
    # {pregunta, evidencias: [dict], clientes: [id], notas, hay_sin_vigente, usa_calendario, fecha_ref} o None
    ultima: dict | None = None
    pendiente: dict | None = None                              # {pregunta, mensaje, opciones} de la última aclaración
    historial: list[dict] = field(default_factory=list)        # [{persona, agente}] de los últimos turnos

    def registrar_turno(self, persona: str, agente: str) -> None:
        corto = " ".join(agente.split())
        if len(corto) > MAX_CARACTERES_TURNO:
            corto = corto[:MAX_CARACTERES_TURNO].rsplit(" ", 1)[0] + "…"
        self.historial = (self.historial + [{"persona": persona[:MAX_CARACTERES_TURNO], "agente": corto}])[-MAX_TURNOS_HISTORIAL:]

    def a_dict(self) -> dict:
        return {"cliente_activo": self.cliente_activo, "ultimo_tema": self.ultimo_tema,
                "fecha_referencia": self.fecha_referencia, "turnos": self.turnos, "ultima": self.ultima,
                "pendiente": self.pendiente, "historial": self.historial}

    @staticmethod
    def desde_dict(d: dict) -> "Sesion":
        return Sesion(d.get("cliente_activo"), d.get("ultimo_tema") or [], d.get("fecha_referencia"), d.get("turnos", 0),
                      d.get("ultima"), d.get("pendiente"), d.get("historial") or [])
