"""Herramienta de protocolos de entrega. Lee SOLO el protocolo del cliente indicado (aislamiento entre clientes)."""
from __future__ import annotations

from ..modelos import ResultadoHerramienta, Vigencia
from .base import Contexto, evidencia, herramienta

SECCIONES = {
    "objetivo": "Objetivo del protocolo",
    "alcance": "Alcance: sedes y entregas que cubre",
    "condiciones_entrega": "Horario de recepción/dispensación, punto de recepción, agendamiento, tiempo máximo de entrega y pedido mínimo",
    "documentacion": "Documentos que se deben llevar o presentar",
    "procedimiento": "Pasos del procedimiento de entrega o dispensación",
    "requisitos_tecnicos": "Vida útil mínima, lotes, empaque, medicamentos de control especial, cadena de frío",
    "devoluciones": "Devoluciones, novedades y no conformidades (plazos)",
    "penalidades": "Penalidades, multas e indicadores de cumplimiento",
    "contactos": "Contactos del cliente (rol, nombre, correo, extensión)",
}


@herramienta(
    "protocolo_consultar", "protocolos",
    "Consulta secciones del protocolo de entrega de UN cliente. Usar para horarios, documentos, procedimiento, "
    "requisitos del producto, devoluciones, penalidades y contactos del cliente. Los clientes sin protocolo se informan como tales.",
    {"cliente_id": {"tipo": "cliente", "requerido": True, "descripcion": "cliente consultado"},
     "secciones": {"tipo": "lista", "requerido": False, "enum": list(SECCIONES),
                   "descripcion": "ids de sección; si se omite se devuelven todas"}})
def protocolo_consultar(ctx: Contexto, cliente_id: str, secciones: list[str] | None = None) -> ResultadoHerramienta:
    nombre = ctx.clientes.nombre(cliente_id)
    proto = ctx.corpus.protocolo_de(cliente_id)
    if proto is None:
        return ResultadoHerramienta(
            estado="sin_informacion", datos={"tiene_protocolo": False, "cliente_id": cliente_id},
            mensaje=f"No tengo cargado el protocolo de {nombre} ({cliente_id}).",
            opciones=["Ver precios de convenio", "Ver ejecutivo de cuenta"])
    desde = proto["vigencia_documento"]
    if ctx.fecha_ref.isoformat() < desde:
        return ResultadoHerramienta(
            estado="sin_informacion", datos={"tiene_protocolo": True, "cliente_id": cliente_id},
            mensaje=(f"El protocolo cargado de {nombre} ({proto['codigo']} v{proto['encabezado']['version']}) rige desde {desde}; "
                     f"no hay una versión vigente cargada a {ctx.fecha_ref.isoformat()} (la versión anterior no está en los anexos)."))
    ids = secciones or list(SECCIONES)
    por_id = {s["id"]: s for s in proto["secciones"]}
    vig = Vigencia(desde=desde, nota=f"versión {proto['encabezado']['version']}")
    evs = []
    for sid in ids:
        s = por_id[sid]
        evs.append(evidencia(
            "protocolo", f"{proto['codigo']} §{s['numero']} {s['titulo']} ({nombre})", s["texto"], proto["archivo"],
            f"sección {s['numero']}", cliente_id=cliente_id, vigencia=vig,
            datos={"codigo": proto["codigo"], "seccion": sid}))
    return ResultadoHerramienta(estado="ok", evidencias=evs, datos={"tiene_protocolo": True, "cliente_id": cliente_id})
