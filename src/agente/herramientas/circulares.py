"""Herramientas de circulares (con vigencia) y de calendario hábil."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from ..conocimiento.clientes import norm
from ..conocimiento.corpus import Regla
from ..conocimiento.vigencia import ResultadoVigencia, temas, vigentes
from ..modelos import Evidencia, ResultadoHerramienta, Vigencia
from .base import Contexto, evidencia, herramienta

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

# Fila de la tabla de correos (CI-2025-003 §1) que corresponde a cada servicio de los logs. Solo se mapean los
# servicios que tienen una fila propia en la tabla; el resto usa el soporte técnico general y se declara.
TIPO_SOPORTE_POR_SERVICIO = {
    "facturacion": "Facturación electrónica",
    "erp": "ERP y WMS",
    "wms": "ERP y WMS",
    "cadena_frio": "Cadena de frío (data loggers y sensores)",
}
TIPO_GENERAL = "Soporte técnico general"


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"


def _fecha(ctx: Contexto, fecha: str | None) -> date:
    return date.fromisoformat(fecha) if fecha else ctx.fecha_ref


def _documento(ctx: Contexto, regla: Regla) -> dict:
    return ctx.corpus.circulares[regla.circular]


def lineas_regla(ctx: Contexto, regla: Regla) -> list[str]:
    """Texto de las secciones de la regla; si la regla trae `fragmento`, solo las líneas que lo contienen."""
    doc = _documento(ctx, regla)
    lineas = []
    for sid in regla.secciones:
        sec = next(s for s in doc["secciones"] if s["id"] == sid)
        lineas += sec["texto"].split("\n")
    if regla.fragmento:
        lineas = [l for l in lineas if re.search(regla.fragmento, l)]
    return lineas


def _evidencia_regla(ctx: Contexto, regla: Regla, lineas: list[str], nota: str | None = None) -> Evidencia:
    doc = _documento(ctx, regla)
    titulos = ", ".join(next(s for s in doc["secciones"] if s["id"] == sid)["titulo"].split(" (vigente")[0].strip()
                        for sid in regla.secciones)
    return evidencia("circular", f"{regla.circular} · {regla.descripcion} ({titulos})", "\n".join(lineas),
                     doc["archivo"], "secciones " + ", ".join(regla.secciones),
                     vigencia=Vigencia(desde=regla.desde, hasta=regla.hasta, circular=regla.circular, nota=nota),
                     datos={"tema": regla.tema, "circular": regla.circular, "regla": regla.id})


def explicar_descartadas(res: ResultadoVigencia) -> str:
    return "; ".join(f"la {d.regla.circular} {d.motivo}" for d in res.descartadas)


def _sin_vigente(ctx: Contexto, res: ResultadoVigencia) -> ResultadoHerramienta:
    evs = [_evidencia_regla(ctx, d.regla, [f"La {d.regla.circular} ({d.regla.descripcion}) {d.motivo}. "
                                           "No se muestra su contenido como vigente."],
                            nota=d.motivo) for d in res.descartadas]
    desc = res.descartadas[0].regla.descripcion if res.descartadas else res.tema
    return ResultadoHerramienta(
        estado="sin_informacion", evidencias=evs, datos={"estado_vigencia": "sin_vigente", "tema": res.tema},
        mensaje=f"No hay una circular vigente sobre «{desc}» al {res.fecha}: {explicar_descartadas(res)}.")


@herramienta(
    "circular_vigente", "circulares",
    "Devuelve lo que dice la circular interna VIGENTE (reglas generales de la empresa, no de un cliente) sobre un tema "
    "en la fecha de referencia (o en `fecha`). Si ninguna "
    "circular rige, lo informa y explica por qué (venció, aún no rige, fue reemplazada). Para `canales_soporte` se "
    "puede indicar `servicio` para obtener el correo de ese servicio.",
    {"tema": {"tipo": "texto", "requerido": True, "descripcion": "tema de vigencia"},
     "fecha": {"tipo": "fecha", "requerido": False, "descripcion": "AAAA-MM-DD; por defecto la fecha de referencia"},
     "servicio": {"tipo": "texto", "requerido": False, "descripcion": "servicio de los logs (facturacion, erp, wms, cadena_frio...)"}})
def circular_vigente(ctx: Contexto, tema: str, fecha: str | None = None, servicio: str | None = None) -> ResultadoHerramienta:
    if tema not in temas(ctx.corpus.reglas):
        return ResultadoHerramienta(estado="aclaracion", mensaje=f"No conozco el tema de circular «{tema}».",
                                    opciones=temas(ctx.corpus.reglas))
    if tema == "ejecutivos_cuenta":
        # la tabla trae a todos los clientes: solo se muestra la fila del cliente consultado (RF-02)
        return ResultadoHerramienta(estado="aclaracion", mensaje="Los ejecutivos de cuenta se consultan por cliente (herramienta ejecutivo_cuenta).")
    f = _fecha(ctx, fecha)
    res = vigentes(ctx.corpus.reglas, tema, f)
    if res.estado == "sin_vigente":
        return _sin_vigente(ctx, res)
    evs, notas, correo_nuevo = [], [], None
    for regla in res.reglas:
        lineas = lineas_regla(ctx, regla)
        if servicio and tema == "canales_soporte":
            tipo = TIPO_SOPORTE_POR_SERVICIO.get(servicio, TIPO_GENERAL)
            if servicio not in TIPO_SOPORTE_POR_SERVICIO:
                notas.append(f"La CI-2025-003 no tiene un correo propio para «{servicio}»; se muestra el soporte técnico general.")
            lineas = [l for l in lineas if not l.startswith("Tipo de soporte:") or l.startswith(f"Tipo de soporte: {tipo} |")]
            m = re.search(r"Correo nuevo: (\S+@\S+)", " ".join(lineas))
            if m:
                correo_nuevo = m.group(1)
        evs.append(_evidencia_regla(ctx, regla, lineas))
    if res.estado == "conflicto":
        notas.append("Hay más de una circular vigente sobre este tema; se muestran todas y no se decide entre ellas.")
    cambios = [d for d in res.descartadas if d.motivo.startswith("aún no rige")]
    for d in cambios:
        notas.append(f"Cambio próximo: la {d.regla.circular} {d.motivo}.")
    return ResultadoHerramienta(
        estado="ok", evidencias=evs, notas=notas,
        datos={"estado_vigencia": res.estado, "circulares": res.circulares, "tema": tema, "correo_nuevo": correo_nuevo,
               "descartadas": [{"circular": d.regla.circular, "motivo": d.motivo} for d in res.descartadas]})


@herramienta(
    "circular_historial", "circulares",
    "Historial de un tema de circulares: todas las reglas con sus fechas, qué las reemplazó y cuál rige en la fecha de referencia.",
    {"tema": {"tipo": "texto", "requerido": True, "descripcion": "tema de vigencia"}})
def circular_historial(ctx: Contexto, tema: str) -> ResultadoHerramienta:
    if tema not in temas(ctx.corpus.reglas):
        return ResultadoHerramienta(estado="aclaracion", mensaje=f"No conozco el tema de circular «{tema}».",
                                    opciones=temas(ctx.corpus.reglas))
    res = vigentes(ctx.corpus.reglas, tema, ctx.fecha_ref)
    filas = []
    for r in sorted((x for x in ctx.corpus.reglas if x.tema == tema), key=lambda x: x.desde):
        estado = "VIGENTE" if r in res.reglas else next(d.motivo for d in res.descartadas if d.regla == r)
        filas.append(f"{r.circular}: desde {r.desde}" + (f" hasta {r.hasta}" if r.hasta else ", sin fecha de fin")
                     + (f"; reemplazada por {r.reemplazada_por}" if r.reemplazada_por else "") + f" → {estado}")
    ev = evidencia("circular", f"Historial de «{res.reglas[0].descripcion if res.reglas else tema}»",
                   "\n".join(filas), "reglas_circulares.json", f"tema {tema}",
                   datos={"tema": tema, "estado_vigencia": res.estado})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"estado_vigencia": res.estado})


@herramienta(
    "ejecutivo_cuenta", "circulares",
    "Ejecutivo de cuenta de UN cliente según la circular vigente de asignación (la tabla trae a todos los clientes; "
    "solo se devuelve la fila del cliente consultado).",
    {"cliente_id": {"tipo": "cliente", "requerido": True, "descripcion": "cliente consultado"},
     "fecha": {"tipo": "fecha", "requerido": False, "descripcion": "AAAA-MM-DD"}})
def ejecutivo_cuenta(ctx: Contexto, cliente_id: str, fecha: str | None = None) -> ResultadoHerramienta:
    f = _fecha(ctx, fecha)
    res = vigentes(ctx.corpus.reglas, "ejecutivos_cuenta", f)
    if res.estado == "sin_vigente":
        return _sin_vigente(ctx, res)
    regla = res.reglas[0]
    doc = _documento(ctx, regla)
    sec = next(s for s in doc["secciones"] if s["id"] == "s4")
    fila = next((x for x in sec["tablas"][0]["filas"] if x["Código cliente"] == cliente_id), None)
    nombre = ctx.clientes.nombre(cliente_id)
    if fila is None:
        return ResultadoHerramienta(estado="sin_informacion",
                                    mensaje=f"La {regla.circular} no asigna ejecutivo de cuenta a {nombre} ({cliente_id}).")
    texto = (f"Ejecutivo de cuenta de {nombre} ({cliente_id}): {fila['Ejecutivo de cuenta']}, extensión {fila['Extensión']}.\n"
             "Las consultas sobre precios, tarifas y convenios de un cliente se escalan a su ejecutivo de cuenta.")
    ev = evidencia("circular", f"{regla.circular} · Ejecutivo de cuenta de {nombre}", texto, doc["archivo"], "sección 4",
                   cliente_id=cliente_id,
                   vigencia=Vigencia(desde=regla.desde, hasta=regla.hasta, circular=regla.circular),
                   datos={"ejecutivo": fila["Ejecutivo de cuenta"], "extension": fila["Extensión"], "circular": regla.circular})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"ejecutivo": fila["Ejecutivo de cuenta"],
                                                                      "extension": fila["Extensión"]})


# ------------------------------------------------------------------------------ calendario y despacho
@herramienta(
    "calendario_dia_habil", "circulares",
    "Calendario hábil de Colombia: si una fecha es día hábil, cuál es el siguiente día hábil o la fecha tras sumar N días hábiles.",
    {"fecha": {"tipo": "fecha", "requerido": True, "descripcion": "AAAA-MM-DD"},
     "operacion": {"tipo": "texto", "requerido": True, "enum": ["es_habil", "siguiente", "sumar"], "descripcion": "operación"},
     "dias": {"tipo": "entero", "requerido": False, "descripcion": "N días hábiles (solo con `sumar`)"}})
def calendario_dia_habil(ctx: Contexto, fecha: str, operacion: str, dias: int | None = None) -> ResultadoHerramienta:
    cal = ctx.calendario
    d = date.fromisoformat(fecha)
    if operacion == "es_habil":
        fest = cal.nombre_festivo(d)
        razon = f"es festivo ({fest})" if fest else ("es domingo" if d.weekday() == 6 else
                                                      "es sábado y el sábado no cuenta como hábil" if d.weekday() == 5 and not cal.sabado_es_habil
                                                      else "es un día hábil")
        texto = f"{fecha_larga(d).capitalize()} {razon}."
        resultado = cal.es_dia_habil(d)
    elif operacion == "siguiente":
        resultado = cal.siguiente_dia_habil(d)
        texto = f"El siguiente día hábil después del {fecha_larga(d)} es el {fecha_larga(resultado)}."
    else:
        if not dias or dias < 1:
            return ResultadoHerramienta(estado="aclaracion", mensaje="Indique cuántos días hábiles sumar.")
        resultado = cal.sumar_dias_habiles(d, dias)
        texto = f"Sumando {dias} días hábiles al {fecha_larga(d)} se llega al {fecha_larga(resultado)}."
    ev = evidencia("calendario", "Calendario hábil", texto, "holidays (calendario " + cal.pais + ")", operacion,
                   datos={"resultado": str(resultado)})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], notas=[cal.convencion()], datos={"resultado": str(resultado)})


def _hora_de_corte(lineas: list[str]) -> time | None:
    for l in lineas:
        m = re.search(r"a las (\d{1,2}):(\d{2}) ([ap])\.m\.", l)
        if m:
            h = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)
            return time(h, int(m.group(2)))
    return None


@herramienta(
    "calcular_despacho", "circulares",
    "Calcula cuándo se despacha un pedido hecho en una fecha y hora: aplica el corte de despacho de la circular vigente "
    "y el calendario hábil.",
    {"fecha_hora_pedido": {"tipo": "instante", "requerido": True, "descripcion": "AAAA-MM-DD HH:MM"}})
def calcular_despacho(ctx: Contexto, fecha_hora_pedido: str) -> ResultadoHerramienta:
    pedido = datetime.fromisoformat(fecha_hora_pedido)
    res = vigentes(ctx.corpus.reglas, "corte_despacho", pedido.date())
    if res.estado == "sin_vigente":
        return _sin_vigente(ctx, res)
    regla = res.reglas[0]
    lineas = lineas_regla(ctx, regla)
    corte = _hora_de_corte(lineas)
    if corte is None:
        return ResultadoHerramienta(estado="sin_informacion", mensaje="No pude leer la hora de corte en la circular vigente.")
    cal = ctx.calendario
    evs = [_evidencia_regla(ctx, regla, lineas)]
    if cal.es_dia_habil(pedido.date()) and pedido.time() <= corte:
        despacho, motivo = pedido.date(), "el pedido llegó antes del corte, en un día hábil"
    else:
        despacho = cal.siguiente_dia_habil(pedido.date())
        motivo = ("el pedido llegó después del corte" if cal.es_dia_habil(pedido.date())
                  else "el día del pedido no es hábil") + ", así que se despacha el día hábil siguiente"
        saltados = []
        x = pedido.date() + timedelta(days=1)
        while x < despacho:
            fest = cal.nombre_festivo(x)
            saltados.append(f"{fecha_larga(x)}: " + (f"festivo ({fest})" if fest else "no es día hábil"))
            x += timedelta(days=1)
        if saltados:
            evs.append(evidencia("calendario", "Días no hábiles entre el pedido y el despacho",
                                 "\n".join(saltados), "holidays (calendario " + cal.pais + ")", "festivos"))
    texto = (f"Pedido: {fecha_larga(pedido.date())} a las {pedido.strftime('%H:%M')}. Corte de despacho: "
             f"{corte.strftime('%H:%M')}. Despacho: {fecha_larga(despacho)} ({motivo}).")
    evs.append(evidencia("calendario", "Cálculo de despacho", texto, f"{regla.circular} + calendario", "cálculo",
                         datos={"despacho": despacho.isoformat(), "corte": corte.strftime("%H:%M")}))
    return ResultadoHerramienta(estado="ok", evidencias=evs, notas=[cal.convencion()],
                                datos={"despacho": despacho.isoformat(), "corte": corte.strftime("%H:%M")})
