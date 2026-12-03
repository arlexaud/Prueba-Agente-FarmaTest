"""Sub-agentes de dominio y supervisor.

Cada sub-agente atiende un dominio (protocolos, circulares, precios, logs) con una interfaz común:
    ejecutar(paso, ctx, supervisor) -> ResultadoHerramienta
Dos clases de «intercambio»:
  1. Intercambio de implementación: cada dominio puede ser «reglas» (herramienta directa) o «llm» (el LLM elige la
     herramienta y sus parámetros DENTRO del dominio), por variable de entorno SUBAGENTE_<DOMINIO>. Con «llm», el cliente
     nunca lo decide el LLM: se conserva el que resolvió el código.
  2. Handoff en ejecución: el sub-agente de logs, ante un incidente, delega en el de circulares el servicio afectado.
El supervisor ejecuta el plan como un DAG: los parámetros «@pN.campo» se sustituyen por el resultado de pasos anteriores.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from .herramientas.base import REGISTRO, Contexto, ejecutar_herramienta, validar_parametros
from .herramientas.logs import resolver_servicio
from .llm.base import LLM, ErrorLLM
from .modelos import Evidencia, Paso, ResultadoHerramienta

REF = re.compile(r"^@(p\d+)\.([A-Za-z_]\w*)$")

# Ejemplo de la tabla de ANS (CI-2025-003 §3) que corresponde al incidente de cada servicio. Es un vínculo semántico
# declarado a mano: solo se usa para señalar una discrepancia de prioridad, nunca para decidir la prioridad.
EJEMPLO_ANS_POR_SERVICIO = {"facturacion": "Usuario no puede facturar", "wms": "Caída del WMS", "cadena_frio": "falla de sensores de cadena de frío"}


def _coaccionar(tipo: str, valor: Any) -> Any:
    """Los LLM devuelven los parámetros como texto; se convierten al tipo que declara la herramienta."""
    if not isinstance(valor, str):
        return valor
    if tipo == "entero":
        return int(valor)
    if tipo == "lista":
        return [x.strip() for x in valor.split(",") if x.strip()]
    if tipo == "booleano":
        return valor.strip().lower() in ("true", "1", "si", "sí")
    return valor


class SubAgente(Protocol):
    dominio: str
    implementacion: str

    def ejecutar(self, paso: Paso, ctx: Contexto, supervisor: "Supervisor") -> ResultadoHerramienta: ...


class SubAgenteReglas:
    implementacion = "reglas"

    def __init__(self, dominio: str):
        self.dominio = dominio

    def ejecutar(self, paso: Paso, ctx: Contexto, supervisor: "Supervisor") -> ResultadoHerramienta:
        h = REGISTRO[paso.herramienta]
        if h.dominio != self.dominio:
            return ResultadoHerramienta(estado="aclaracion", mensaje=f"La herramienta {paso.herramienta} no pertenece al dominio {self.dominio}.")
        return ejecutar_herramienta(paso.herramienta, ctx, paso.parametros)


class SubAgenteLLM(SubAgenteReglas):
    """El LLM propone herramienta y parámetros restringidos al dominio; el código valida y fija el cliente."""
    implementacion = "llm"

    def __init__(self, dominio: str, llm: LLM):
        super().__init__(dominio)
        self.llm = llm

    def ejecutar(self, paso: Paso, ctx: Contexto, supervisor: "Supervisor") -> ResultadoHerramienta:
        permitidas = {n: h for n, h in REGISTRO.items() if h.dominio == self.dominio}
        catalogo = {n: {k: v["tipo"] for k, v in h.parametros.items()} for n, h in permitidas.items()}
        sistema = (f"Eres el sub-agente del dominio «{self.dominio}». Recibes una tarea y devuelves la herramienta del dominio y "
                   f"sus parámetros. Herramientas permitidas: {json.dumps(catalogo, ensure_ascii=False)}. No cambies el cliente.")
        esquema = {"title": "Paso", "type": "object", "required": ["herramienta", "parametros"], "additionalProperties": False,
                   "properties": {"herramienta": {"type": "string", "enum": list(permitidas)},
                                  "parametros": {"type": "array", "items": {"type": "object", "required": ["nombre", "valor"],
                                                                           "additionalProperties": False,
                                                                           "properties": {"nombre": {"type": "string"}, "valor": {"type": "string"}}}}}}
        try:
            r = self.llm.estructurado("subagente", sistema, json.dumps({"paso": paso.model_dump()}, ensure_ascii=False), esquema, 400)
            nombre = r["herramienta"]
            params = {p["nombre"]: p["valor"] for p in r["parametros"]}
            spec = permitidas[nombre].parametros if nombre in permitidas else {}
            params = {k: _coaccionar(spec[k]["tipo"], v) if k in spec else v for k, v in params.items()}
        except (ErrorLLM, KeyError, TypeError, ValueError):
            return super().ejecutar(paso, ctx, supervisor)
        if nombre not in permitidas:
            return super().ejecutar(paso, ctx, supervisor)
        if paso.parametros.get("cliente_id"):
            params["cliente_id"] = paso.parametros["cliente_id"]       # el LLM no decide el cliente
        elif "cliente_id" in params:
            params.pop("cliente_id")
        propuesto = Paso(id=paso.id, herramienta=nombre, parametros={**paso.parametros, **params} if nombre == paso.herramienta else params)
        if validar_parametros(permitidas[nombre], propuesto.parametros) or nombre != paso.herramienta:
            return super().ejecutar(paso, ctx, supervisor)             # propuesta inválida o desviada: se usa el plan validado
        return ejecutar_herramienta(nombre, ctx, propuesto.parametros)


class SubAgenteLogs(SubAgenteReglas):
    """Además de sus herramientas, resuelve `escalar_incidente` delegando en circulares (handoff)."""

    def __init__(self, base: SubAgente):
        self.base, self.dominio, self.implementacion = base, "logs", base.implementacion

    def ejecutar(self, paso: Paso, ctx: Contexto, supervisor: "Supervisor") -> ResultadoHerramienta:
        if paso.herramienta != "escalar_incidente":
            return self.base.ejecutar(paso, ctx, supervisor)
        return self._escalar(paso, ctx, supervisor)

    def _escalar(self, paso: Paso, ctx: Contexto, sup: "Supervisor") -> ResultadoHerramienta:
        inc = self.base.ejecutar(Paso(id=paso.id, herramienta="logs_incidentes_activos", parametros={"tipo": "servicios"}), ctx, sup)
        activos = inc.datos.get("servicios") or []
        pedido = paso.parametros.get("servicio")
        servicio = resolver_servicio(ctx, pedido) if pedido else (activos[0] if activos else None)
        if pedido and servicio is None:
            return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay un servicio «{pedido}» en los logs.")
        if not activos or (servicio and servicio not in activos):
            return ResultadoHerramienta(
                estado="sin_informacion", evidencias=inc.evidencias,
                mensaje=(f"No hay un incidente activo en {servicio}." if servicio else "No hay incidentes activos.")
                        + (f" Incidentes activos ahora: {', '.join(activos)}." if activos else ""))
        # --- handoff: logs -> circulares
        evidencias = list(inc.evidencias)
        notas: list[str] = []
        datos: dict[str, Any] = {"servicio": servicio, "ticket": (inc.datos.get("tickets") or {}).get(servicio)}
        canales = sup.delegar("circulares", Paso(id=f"{paso.id}.canales", herramienta="circular_vigente",
                                                 parametros={"tema": "canales_soporte", "servicio": servicio}), ctx, origen="logs")
        ans = sup.delegar("circulares", Paso(id=f"{paso.id}.ans", herramienta="circular_vigente", parametros={"tema": "ans"}), ctx, origen="logs")
        linea = sup.delegar("circulares", Paso(id=f"{paso.id}.linea", herramienta="circular_vigente",
                                               parametros={"tema": "linea_incidentes_criticos"}), ctx, origen="logs")
        for r in (canales, ans, linea):
            evidencias += r.evidencias
            notas += r.notas
            if r.estado != "ok" and r.mensaje:
                notas.append(r.mensaje)
        datos["correo_soporte"] = canales.datos.get("correo_nuevo")
        texto_linea = " ".join(e.texto for e in linea.evidencias)
        m = re.search(r"línea de incidentes críticos 24/7: (\d{3}-\d{4})", texto_linea)
        datos["linea_incidentes"] = m.group(1) if m else None
        ejemplo = EJEMPLO_ANS_POR_SERVICIO.get(servicio)
        fila = None
        if ejemplo:
            for e in ans.evidencias:
                for linea_ans in e.texto.split("\n"):
                    if f"Ejemplo: {ejemplo}" in linea_ans:
                        fila = dict(p.split(": ", 1) for p in linea_ans.split(" | "))
        if fila:
            datos["ans"] = fila
            ticket = datos["ticket"]
            if ticket and ticket["prioridad"] != fila["Prioridad"]:
                notas.append(f"Discrepancia de prioridad, sin conciliar: el ticket {ticket['ticket']} se registró con prioridad "
                             f"{ticket['prioridad']} en los logs, pero la tabla de ANS de la {canales.datos.get('circulares', [''])[0]} "
                             f"clasifica «{ejemplo}» como prioridad {fila['Prioridad']} "
                             f"(primera respuesta {fila['Tiempo de primera respuesta']}, solución {fila['Tiempo de solución']}).")
        return ResultadoHerramienta(estado="ok", evidencias=evidencias, datos=datos, notas=list(dict.fromkeys(notas)))


# --------------------------------------------------------------------------- supervisor
@dataclass
class EventoTraza:
    paso: str
    herramienta: str
    parametros: dict
    subagente: str
    implementacion: str
    estado: str
    ms: float
    origen: str | None = None             # «logs» si es un handoff
    mensaje: str | None = None


@dataclass
class ResultadoEjecucion:
    resultados: dict[str, ResultadoHerramienta] = field(default_factory=dict)
    evidencias: list[Evidencia] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    traza: list[EventoTraza] = field(default_factory=list)

    @property
    def estados(self) -> list[str]:
        return [r.estado for r in self.resultados.values()]


class Supervisor:
    def __init__(self, subagentes: dict[str, SubAgente]):
        self.subagentes = subagentes
        self.traza: list[EventoTraza] = []

    @staticmethod
    def construir(config, llm: LLM) -> "Supervisor":
        subs: dict[str, SubAgente] = {}
        for dominio in ("protocolos", "circulares", "precios", "logs"):
            base: SubAgente = SubAgenteLLM(dominio, llm) if config.subagentes.get(dominio) == "llm" else SubAgenteReglas(dominio)
            subs[dominio] = SubAgenteLogs(base) if dominio == "logs" else base
        return Supervisor(subs)

    def delegar(self, dominio: str, paso: Paso, ctx: Contexto, origen: str | None = None) -> ResultadoHerramienta:
        sub = self.subagentes[dominio]
        t0 = time.perf_counter()
        res = sub.ejecutar(paso, ctx, self)
        for e in res.evidencias:
            if not e.tool:
                e.tool = paso.herramienta
        self.traza.append(EventoTraza(paso.id, paso.herramienta, paso.parametros, dominio, sub.implementacion, res.estado,
                                      round((time.perf_counter() - t0) * 1000, 2), origen, res.mensaje))
        return res

    def _sustituir(self, params: dict, previos: dict[str, ResultadoHerramienta]) -> tuple[dict, str | None]:
        out = {}
        for k, v in params.items():
            if isinstance(v, str) and (m := REF.match(v)):
                prev = previos.get(m.group(1))
                if prev is None:
                    return out, f"el paso {m.group(1)} no se ejecutó"
                valor = prev.datos.get(m.group(2))
                if valor in (None, [], ""):
                    return out, f"el paso {m.group(1)} no produjo «{m.group(2)}»"
                out[k] = valor
            else:
                out[k] = v
        return out, None

    def ejecutar_plan(self, pasos: list[Paso], ctx: Contexto) -> ResultadoEjecucion:
        self.traza = []
        res = ResultadoEjecucion()
        for paso in pasos:
            params, falla = self._sustituir(paso.parametros, res.resultados)
            if falla:
                r = ResultadoHerramienta(estado="sin_informacion", mensaje=f"No pude completar «{paso.herramienta}»: {falla}.")
                res.traza.append(EventoTraza(paso.id, paso.herramienta, paso.parametros, REGISTRO[paso.herramienta].dominio, "-", r.estado, 0.0, None, r.mensaje))
            else:
                r = self.delegar(REGISTRO[paso.herramienta].dominio, Paso(id=paso.id, herramienta=paso.herramienta, parametros=params), ctx)
            res.resultados[paso.id] = r
            res.notas += r.notas
        res.traza = self.traza + [e for e in res.traza if e not in self.traza]
        # ids de evidencia estables y sin duplicados exactos
        vistos: dict[tuple, str] = {}
        for pid, r in res.resultados.items():
            for e in r.evidencias:
                clave = (e.titulo, e.texto, e.fuente.archivo, e.fuente.ubicacion)
                if clave in vistos:
                    e.id = vistos[clave]
                    continue
                e.id = f"E{len(vistos) + 1}"
                vistos[clave] = e.id
                res.evidencias.append(e)
        res.notas = list(dict.fromkeys(res.notas))
        return res
