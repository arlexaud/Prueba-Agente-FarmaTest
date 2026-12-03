"""Nodo «validar plan»: el código —no el LLM— resuelve clientes, fechas y parámetros, y decide si hay que preguntar.

Regla de oro: un cliente se resuelve por registro, nunca por inferencia del LLM. Si no se puede resolver, se pregunta.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from ..herramientas.base import REGISTRO, Contexto, validar_parametros
from ..modelos import Paso, Plan
from ..sesion import Sesion

REF = re.compile(r"^@(p\d+)\.([A-Za-z_]\w*)$")


@dataclass
class Validacion:
    tipo: Literal["ok", "aclaracion", "sin_informacion", "invalido"]
    mensaje: str | None = None
    opciones: list[str] = field(default_factory=list)
    pasos: list[Paso] = field(default_factory=list)
    clientes: list[str] = field(default_factory=list)          # clientes que participan en la consulta
    cliente_explicito: str | None = None                       # cliente nombrado en esta pregunta (si es solo uno)
    notas: list[str] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)
    descartados: dict[str, list[str]] = field(default_factory=dict)   # pasos del plan que se omitieron y por qué


def _lista_clientes(ctx: Contexto) -> list[str]:
    return [ctx.clientes.etiqueta(c) for c in sorted(ctx.corpus.clientes)]


def _coaccionar(spec_tipo: str, valor: str):
    if spec_tipo == "entero":
        return int(valor)
    if spec_tipo == "lista":
        return [x.strip() for x in valor.split(",") if x.strip()]
    if spec_tipo == "booleano":
        return valor.strip().lower() in ("true", "1", "si", "sí")
    return valor


def _fecha_invalida(valor: str) -> str | None:
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", valor)
    if not m:
        return None
    try:
        date.fromisoformat(m.group(1))
        return None
    except ValueError:
        return m.group(1)


def validar_plan(plan: Plan, pregunta: str, ctx: Contexto, sesion: Sesion) -> Validacion:
    reg = ctx.clientes
    if plan.aclaracion:
        return Validacion("aclaracion", plan.aclaracion)

    # 1. fechas: que existan en el calendario
    candidatas = ([plan.fecha] if plan.fecha else []) + [str(v) for p in plan.pasos for k, v in p.parametros.items()
                                                         if k in ("fecha", "desde", "hasta", "fecha_hora_pedido")]
    for c in candidatas:
        mala = _fecha_invalida(c)
        if mala:
            return Validacion("aclaracion", f"La fecha {mala} no existe en el calendario. ¿Puedes indicarme una fecha válida?")

    if not plan.pasos:
        return Validacion("sin_informacion", "No encontré información sobre eso en las fuentes que consulto "
                                              "(protocolos de entrega, circulares, precios y logs).")
    if len(plan.pasos) > ctx.config.max_pasos:
        return Validacion("invalido", errores=[f"el plan tiene {len(plan.pasos)} pasos y el máximo es {ctx.config.max_pasos}"])

    # 2. clientes del texto del plan y de la pregunta
    textos = list(plan.clientes_texto) + ([plan.cliente_texto] if plan.cliente_texto else [])
    ids: list[str] = []
    for t in textos:
        for cid in reg.resolver(t):
            if cid not in ids:
                ids.append(cid)
    for m in reg.menciones(pregunta):                       # el código también lee la pregunta: no depende solo del LLM
        if m.cliente_id not in ids:
            ids.append(m.cliente_id)

    # Pasos con herramienta conocida e id único. Un paso malo NO invalida el plan entero: se descarta y se sigue con los
    # válidos (medido con Qwen3-4B: un plan con un paso correcto y otro con un tema inventado se rechazaba completo, la
    # replanificación tampoco lo arreglaba y la respuesta correcta se perdía). Solo si no queda ningún paso válido se
    # devuelve «invalido» para replanificar. Lo descartado queda en `descartados` (traza).
    descartados: dict[str, list[str]] = {}
    vistos: set[str] = set()
    conocidos: list[Paso] = []
    for p in plan.pasos:
        if p.id in vistos:
            descartados.setdefault(p.id, []).append(f"id de paso repetido: {p.id}")
            continue
        vistos.add(p.id)
        if p.herramienta not in REGISTRO:
            descartados.setdefault(p.id, []).append(f"herramienta desconocida: {p.herramienta}")
            continue
        conocidos.append(p)
    if not conocidos:
        return Validacion("invalido", errores=[e for es in descartados.values() for e in es])

    necesita_cliente = any("cliente_id" in REGISTRO[p.herramienta].parametros and REGISTRO[p.herramienta].parametros["cliente_id"].get("requerido")
                           for p in conocidos)
    desconocidas = reg.entidades_desconocidas(pregunta)
    if desconocidas and not ids:
        return Validacion("sin_informacion",
                          f"No encuentro un cliente llamado «{desconocidas[0]}». Los clientes registrados son: "
                          + ", ".join(_lista_clientes(ctx)) + ".", opciones=_lista_clientes(ctx))

    notas: list[str] = []
    cliente_explicito = ids[0] if len(ids) == 1 else None
    if necesita_cliente:
        if not ids:
            if sesion.cliente_activo:
                ids = [sesion.cliente_activo]
                notas.append(f"Asumo que sigues hablando de {reg.etiqueta(sesion.cliente_activo)}, el cliente activo de la conversación.")
            else:
                return Validacion("aclaracion", "¿Para qué cliente? Esta consulta depende del cliente y no quiero mezclar reglas de uno con otro.",
                                  opciones=_lista_clientes(ctx))
        elif len(ids) > 1 and not plan.comparativa:
            return Validacion("aclaracion", "Mencionas varios clientes. ¿Quieres que los compare o que responda solo para uno? ¿Cuál?",
                              opciones=[reg.etiqueta(c) for c in ids])

    # 3. resolver parámetros paso a paso y expandir por cliente cuando es una comparación
    temas_validos = {r.tema for r in ctx.corpus.reglas}
    orden = {p.id: i for i, p in enumerate(plan.pasos)}
    resueltos: list[Paso] = []
    for p in conocidos:
        h = REGISTRO[p.herramienta]
        crudos = dict(p.parametros)
        errs: list[str] = []
        usa_cliente = "cliente_id" in h.parametros
        clientes_paso = ids if (usa_cliente and (h.parametros["cliente_id"].get("requerido") or crudos.get("cliente_id"))) else [None]
        if usa_cliente and not clientes_paso:
            clientes_paso = [None]
        nuevos: list[Paso] = []
        for cid in clientes_paso:
            par: dict = {}
            for k, v in crudos.items():
                if k == "cliente_id":
                    continue                      # el cliente lo decide el código (arriba), nunca el plan
                if k not in h.parametros:
                    errs.append(f"{p.herramienta}: parámetro desconocido «{k}»")
                    continue
                if isinstance(v, str) and (m := REF.match(v)):
                    ref = m.group(1)
                    if ref not in orden or orden[ref] >= orden[p.id]:
                        errs.append(f"{p.id}: la referencia «{v}» apunta a un paso inexistente o posterior")
                    elif ref in descartados:
                        errs.append(f"{p.id}: depende del paso {ref}, que se descartó")
                    else:
                        par[k] = v
                    continue
                try:
                    par[k] = _coaccionar(h.parametros[k]["tipo"], str(v))
                except ValueError:
                    errs.append(f"{p.herramienta}: «{k}» debe ser {h.parametros[k]['tipo']}")
            if cid:
                par["cliente_id"] = cid
            # valores fuera de lo permitido (sección o tema inexistente)
            for k, v in par.items():
                spec = h.parametros.get(k, {})
                if isinstance(v, str) and v.startswith("@"):
                    continue
                if spec.get("enum"):
                    malos = [x for x in (v if isinstance(v, list) else [v]) if x not in spec["enum"]]
                    if malos:
                        errs.append(f"{p.herramienta}: «{k}» tiene valores no permitidos {malos}; permitidos: {spec['enum']}")
                if k == "tema" and v not in temas_validos:
                    errs.append(f"{p.herramienta}: el tema «{v}» no existe; temas válidos: {sorted(temas_validos)}")
            # un parámetro obligatorio que falta NO descarta el paso: la herramienta responde con una aclaración específica
            nuevos.append(Paso(id=p.id if len(clientes_paso) == 1 else f"{p.id}_{cid}", herramienta=p.herramienta, parametros=par))
        if errs:
            descartados[p.id] = list(dict.fromkeys(errs))
            continue
        resueltos += nuevos
    if not resueltos:
        return Validacion("invalido", errores=[e for es in descartados.values() for e in es])
    v = Validacion("ok", pasos=resueltos, clientes=list(ids), cliente_explicito=cliente_explicito, notas=notas,
                   errores=[f"{pid}: {e}" for pid, es in descartados.items() for e in es])
    v.descartados = descartados
    return v
