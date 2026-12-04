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
    "devoluciones": "Devoluciones, novedades y no conformidades: plazos para reportarlas, para devolver y para reponer el producto",
    "penalidades": "Penalidades, multas, indicadores de cumplimiento (oportunidad, nivel de servicio) y sus consecuencias "
                   "(descuentos en la facturación, suspensión de órdenes)",
    "contactos": "Contactos del cliente (rol, nombre, correo, extensión)",
}


@herramienta(
    "protocolo_consultar", "protocolos",
    "Consulta secciones del protocolo de entrega de UN cliente. Usar para horarios, documentos, procedimiento, "
    "requisitos del producto, devoluciones, penalidades y contactos del cliente. Los clientes sin protocolo se informan como tales.",
    {"cliente_id": {"tipo": "cliente", "requerido": True, "descripcion": "cliente consultado"},
     "secciones": {"tipo": "lista", "requerido": False, "enum": list(SECCIONES),
                   "descripcion": "ids de las secciones que responden la pregunta (elige solo las necesarias); si se omite se devuelven todas"}})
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
    evs_int, notas = _complementos_internos(ctx, ids)
    return ResultadoHerramienta(estado="ok", evidencias=evs + evs_int, notas=notas,
                                datos={"tiene_protocolo": True, "cliente_id": cliente_id})


# Secciones del protocolo que las directrices internas complementan, con el tema de circular y las líneas que aplican.
# Vínculo semántico declarado a mano (como las reglas de vigencia, pendiente de la revisión humana H3). Motivo: la
# CI-2025-007 dice que sus directrices «complementan, y no reemplazan, los protocolos» y que «ante cualquier diferencia,
# prevalece el requisito más exigente»; sin este vínculo, «¿cuánto tiempo tengo para cargar el acta en San Rafael?» se
# respondía solo con las 4 horas del protocolo, omitiendo el plazo interno de 2 horas (auditoría del 3-dic-2026).
# Solo el procedimiento: los tres protocolos fijan cómo y cuándo se registra o carga el acta, y la CI-2025-007 §1 fija un
# plazo interno para el mismo registro. La cadena de frío NO se agrega a «requisitos técnicos»: esa sección trata sobre
# todo de vida útil, lotes y empaque, y la evidencia extra solo agregaba ruido (se probó y se descartó).
COMPLEMENTOS_INTERNOS = {
    "procedimiento": ("registro_entregas_cadena_frio", r"TrazaTest|plazo de 2 horas|planilla"),
}
NOTA_PRECEDENCIA = ("Las directrices internas complementan el protocolo del cliente: ante cualquier diferencia prevalece el "
                    "requisito más exigente.")


def _complementos_internos(ctx: Contexto, secciones: list[str]):
    """Evidencias de las directrices internas VIGENTES que complementan las secciones pedidas (solo las líneas que aplican)."""
    import re

    from .circulares import _evidencia_regla, lineas_regla
    from ..conocimiento.vigencia import vigentes
    evs, vistos = [], set()
    for sid in secciones:
        if sid not in COMPLEMENTOS_INTERNOS:
            continue
        tema, patron = COMPLEMENTOS_INTERNOS[sid]
        res = vigentes(ctx.corpus.reglas, tema, ctx.fecha_ref)
        for regla in res.reglas:
            lineas = [l for l in lineas_regla(ctx, regla) if re.search(patron, l)]
            clave = (regla.id, tuple(lineas))
            if lineas and clave not in vistos:
                vistos.add(clave)
                evs.append(_evidencia_regla(ctx, regla, lineas, nota="complementa el protocolo del cliente"))
    if not evs:
        return [], []
    prec = vigentes(ctx.corpus.reglas, "precedencia_requisito_mas_exigente", ctx.fecha_ref)
    for regla in prec.reglas:
        # solo las oraciones de la regla (el asunto es un párrafo con otros datos)
        oraciones = [o.strip() for l in lineas_regla(ctx, regla) for o in re.split(r"(?<=\.)\s+", l)
                     if re.search(r"complementan|prevalece", o)]
        if oraciones:
            evs.append(_evidencia_regla(ctx, regla, oraciones))
    return evs, [NOTA_PRECEDENCIA]
