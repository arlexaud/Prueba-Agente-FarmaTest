"""Herramientas de catálogo: responden «¿qué tienes?» con datos reales del corpus (circulares con su vigencia, clientes,
servicios de los logs y productos). Cada una pertenece al dominio de sus datos, así que la ejecuta su sub-agente.

Aislamiento entre clientes: listar los NOMBRES de los clientes no mezcla reglas de uno con otro; por eso `clientes_listar`
declara en `datos.clientes_listados` qué clientes aparecen, y el verificador los acepta solo en esa respuesta.
"""
from __future__ import annotations

from datetime import date

from ..conocimiento.vigencia import temas, vigentes
from ..modelos import ResultadoHerramienta, Vigencia
from .base import Contexto, cop, evidencia, herramienta
from .logs import clase_healthcheck
from .precios import catalogo_productos


def _nombre_circular(doc: dict) -> str:
    asunto = doc["encabezado"].get("asunto")
    return asunto if asunto else doc["titulo"].split(": ", 1)[-1]


@herramienta(
    "circulares_listar", "circulares",
    "Lista TODAS las circulares cargadas con su asunto, sus fechas y en qué temas rige cada una en la fecha de referencia "
    "(o en `fecha`). Úsala para «¿qué circulares tienes?» o «¿cuáles están vigentes?».",
    {"fecha": {"tipo": "fecha", "requerido": False, "descripcion": "AAAA-MM-DD; por defecto la fecha de referencia"}})
def circulares_listar(ctx: Contexto, fecha: str | None = None) -> ResultadoHerramienta:
    f = date.fromisoformat(fecha) if fecha else ctx.fecha_ref
    rige: dict[str, list[str]] = {c: [] for c in ctx.corpus.circulares}
    motivos: dict[str, list[str]] = {c: [] for c in ctx.corpus.circulares}
    for t in temas(ctx.corpus.reglas):
        res = vigentes(ctx.corpus.reglas, t, f)
        for r in res.reglas:
            rige[r.circular].append(r.descripcion)
        for d in res.descartadas:
            motivos[d.regla.circular].append(d.motivo)
    evs, vigentes_hoy = [], []
    for codigo, doc in sorted(ctx.corpus.circulares.items()):
        v = doc["vigencia"]
        fechas = (f"emitida el {v['emision']}" + (f"; en vigor desde {v['entrada_vigor']}" if v["entrada_vigor"] else "")
                  + (f"; vigente hasta {v['hasta']}" if v["hasta"] else "; sin fecha de fin general"))
        if rige[codigo]:
            vigentes_hoy.append(codigo)
            estado = f"Rige al {f.isoformat()} en: " + "; ".join(dict.fromkeys(rige[codigo])) + "."
        else:
            estado = f"No rige en ningún tema al {f.isoformat()} (" + "; ".join(dict.fromkeys(motivos[codigo])) + ")."
        evs.append(evidencia("circular", f"{codigo} · {_nombre_circular(doc)}", f"{codigo}: {fechas}. {estado}", doc["archivo"],
                             "encabezado y reglas de vigencia",
                             vigencia=Vigencia(desde=v["entrada_vigor"] or v["emision"], hasta=v["hasta"], circular=codigo,
                                               nota="vigente" if rige[codigo] else "sin temas vigentes"),
                             datos={"circular": codigo, "rige_en": rige[codigo]}))
    return ResultadoHerramienta(estado="ok", evidencias=evs, datos={"circulares": sorted(ctx.corpus.circulares),
                                                                    "vigentes": vigentes_hoy, "fecha": f.isoformat()})


@herramienta(
    "clientes_listar", "protocolos",
    "Lista los clientes registrados con su código, si tienen protocolo de entrega cargado y cuántos productos tienen en convenio. "
    "Úsala para «¿qué clientes hay?» o «¿con qué clientes trabajas?».",
    {})
def clientes_listar(ctx: Contexto) -> ResultadoHerramienta:
    lineas = []
    for cid, c in sorted(ctx.corpus.clientes.items()):
        n = sum(1 for r in ctx.corpus.precios if r["codigo_cliente"] == cid)
        prot = f"protocolo {c['protocolo']}" if c["tiene_protocolo"] else "sin protocolo cargado"
        lineas.append(f"{c['nombre']} ({cid}): {prot}; {n} productos en convenio.")
    ev = evidencia("sistema", "Clientes registrados", "\n".join(lineas), "clientes.json",
                   "registro construido de precios, protocolos y la CI-2025-010", datos={"clientes": sorted(ctx.corpus.clientes)})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"clientes_listados": sorted(ctx.corpus.clientes)})


@herramienta(
    "servicios_listar", "logs",
    "Lista los servicios que aparecen en los logs, cuántos eventos tiene cada uno y el estado de su último healthcheck. "
    "Úsala para «¿qué servicios monitoreas?» o «¿qué aplicaciones tienes?».",
    {})
def servicios_listar(ctx: Contexto) -> ResultadoHerramienta:
    lineas = []
    for s in ctx.corpus.servicios():
        filas = [f for f in ctx.corpus.logs if f.servicio == s]
        hcs = [f for f in filas if f.tipo_evento == "HEALTHCHECK" and f.dt <= ctx.ahora]
        ult = f"último healthcheck {hcs[-1].dt:%Y-%m-%d %H:%M:%S}: {clase_healthcheck(hcs[-1])}" if hcs else "sin healthchecks"
        lineas.append(f"{s}: {len(filas)} eventos; {ult}.")
    a, b = ctx.corpus.primer_log, ctx.corpus.ultimo_log
    ev = evidencia("log", "Servicios en los logs", f"Registros del {a:%Y-%m-%d %H:%M:%S} al {b:%Y-%m-%d %H:%M:%S}.\n" + "\n".join(lineas),
                   "logs_aplicaciones.csv", "todas las filas", datos={"servicios": ctx.corpus.servicios()})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"servicios": ctx.corpus.servicios()})


@herramienta(
    "productos_listar", "precios",
    "Lista los productos del catálogo de precios con su código y su precio estándar (igual para todos los clientes). "
    "Para el precio de convenio de un cliente usa precio_consultar o precio_listar.",
    {})
def productos_listar(ctx: Contexto) -> ResultadoHerramienta:
    cat = catalogo_productos(ctx)
    lineas = [f"{p['codigo']} · {p['nombre']}: precio estándar {cop(p['normal'])} COP." for p in sorted(cat.values(), key=lambda x: x["codigo"])]
    ev = evidencia("precio", f"Catálogo de productos ({len(cat)})", "\n".join(lineas), "precios_clientes.csv", "productos distintos",
                   datos={"productos": sorted(cat)})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"n_productos": len(cat)})
