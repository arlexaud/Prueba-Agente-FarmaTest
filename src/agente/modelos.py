"""Contratos de datos del agente (Pydantic). Todo lo que ve el sintetizador es una lista de `Evidencia`."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Fuente(BaseModel):
    archivo: str
    ubicacion: str = ""            # «sección 3», «filas LOG-000551…LOG-000597»


class Vigencia(BaseModel):
    desde: str | None = None       # ISO, calendario desplazado
    hasta: str | None = None
    circular: str | None = None
    nota: str | None = None


class Evidencia(BaseModel):
    id: str = ""                   # E1, E2… (lo asigna el ejecutor)
    tipo: Literal["protocolo", "circular", "precio", "log", "calendario", "sistema"]
    titulo: str
    texto: str
    cliente_id: str | None = None
    fuente: Fuente
    vigencia: Vigencia | None = None
    tool: str = ""
    parametros: dict[str, Any] = Field(default_factory=dict)
    datos: dict[str, Any] = Field(default_factory=dict)   # cifras estructuradas (el verificador también las acepta)


class ResultadoHerramienta(BaseModel):
    estado: Literal["ok", "sin_informacion", "aclaracion"] = "ok"
    evidencias: list[Evidencia] = Field(default_factory=list)
    datos: dict[str, Any] = Field(default_factory=dict)    # valores que otros pasos pueden usar (p1.servicio)
    notas: list[str] = Field(default_factory=list)         # convenciones y advertencias que la respuesta debe declarar
    mensaje: str | None = None                             # explicación para sin_informacion / aclaracion
    opciones: list[str] = Field(default_factory=list)


class Paso(BaseModel):
    id: str
    herramienta: str
    parametros: dict[str, Any] = Field(default_factory=dict)   # valores literales o «@p1.campo»


class Plan(BaseModel):
    # conversacion = mensajes sobre el propio asistente («¿qué puedes hacer?»); seguimiento = pedir que se explique, resuma o
    # amplíe la respuesta ANTERIOR, sin tema nuevo
    intencion: Literal["consulta", "fuera_de_alcance", "rechazo", "accion", "conversacion", "seguimiento"] = "consulta"
    cliente_texto: str | None = None        # texto crudo; lo resuelve el código
    clientes_texto: list[str] = Field(default_factory=list)
    comparativa: bool = False
    fecha: str | None = None                # AAAA-MM-DD si la pregunta fija una fecha
    pasos: list[Paso] = Field(default_factory=list)
    aclaracion: str | None = None
    razon: str | None = None


class Verificacion(BaseModel):
    ok: bool = True
    chequeos: list[dict[str, Any]] = Field(default_factory=list)   # {nombre, ok, detalle}
    fallos: list[str] = Field(default_factory=list)
    reparaciones: int = 0


class AccionPropuesta(BaseModel):
    tipo: Literal["ticket_escalamiento"] = "ticket_escalamiento"
    titulo: str
    cuerpo: str
    destinatario: str
    prioridad: str | None = None
    evidencias: list[str] = Field(default_factory=list)


class Respuesta(BaseModel):
    comportamiento: Literal["respuesta", "aclaracion", "sin_informacion", "fuera_de_alcance",
                            "accion_con_aprobacion", "rechazo", "conversacion"]
    texto: str
    citas: list[str] = Field(default_factory=list)
    evidencias: list[Evidencia] = Field(default_factory=list)
    plan: Plan | None = None
    verificacion: Verificacion | None = None
    accion: AccionPropuesta | None = None
    notas: list[str] = Field(default_factory=list)
    fecha_referencia: str = ""
    cliente_activo: str | None = None
    traza_id: str = ""
    opciones: list[str] = Field(default_factory=list)
    auditoria: dict[str, Any] = Field(default_factory=dict)      # eventos de sub-agentes, tiempos, llamadas al LLM, versión del corpus
