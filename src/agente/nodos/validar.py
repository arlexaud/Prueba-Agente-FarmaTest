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


def secciones_por_pregunta(pregunta: str) -> list[str]:
    """Secciones del protocolo cuya descripción comparte palabras (por raíz de 5 letras) con la pregunta."""
    from ..conocimiento.clientes import norm
    from ..herramientas.protocolos import SECCIONES
    vacias = {"de", "la", "el", "los", "las", "y", "o", "a", "en", "del", "al", "por", "para", "con", "que", "un", "una", "sus",
              "si", "se", "lo", "no", "es", "su"}

    def raices(t: str) -> set[str]:
        return {w[:5] for w in re.findall(r"[a-z0-9ñ]+", norm(t)) if w not in vacias and len(w) >= 4}
    rq = raices(pregunta)
    puntaje = {sid: len(rq & raices(f"{sid.replace('_', ' ')} {d}")) for sid, d in SECCIONES.items()}
    mejor = max(puntaje.values())
    return [sid for sid, p in puntaje.items() if p == mejor] if mejor > 0 else []


def validar_plan(plan: Plan, pregunta: str, ctx: Contexto, sesion: Sesion) -> Validacion:
    reg = ctx.clientes
    # Una aclaración del plan solo cuenta si es una pregunta de verdad. Observado con Qwen3-4B: «aclaracion»: "aclaracion"
    # junto a un paso correcto; mostrarla habría sido un mensaje sin sentido para la persona.
    # Además, si el plan trae pasos, la aclaración del LLM se ignora (la regla del prompt es «pasos vacíos y la pregunta en
    # aclaracion»): Qwen3-4B escribió como «aclaración» la misma pregunta de la persona junto a un paso correcto. Los datos
    # que de verdad faltan (cliente, producto, servicio…) los sigue preguntando el código.
    if (plan.aclaracion and not plan.pasos and plan.aclaracion.strip().endswith("?")
            and len(plan.aclaracion.split()) >= 3):
        return Validacion("aclaracion", plan.aclaracion)

    # 1. fechas: que existan en el calendario
    candidatas = ([plan.fecha] if plan.fecha else []) + [str(v) for p in plan.pasos for k, v in p.parametros.items()
                                                         if k in ("fecha", "desde", "hasta", "fecha_hora_pedido")]
    for c in candidatas:
        mala = _fecha_invalida(c)
        if mala:
            return Validacion("aclaracion", f"La fecha {mala} no existe en el calendario. ¿Cuál es la fecha correcta?")

    if not plan.pasos:
        return Validacion("sin_informacion", "Busqué y no encontré nada sobre eso en mis fuentes (protocolos de entrega, "
                                              "circulares, precios y logs). ¿Lo puedes decir de otra forma?")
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
        parecidos = reg.parecidos(desconocidas[0])
        if parecidos:
            # «Hospital del Norte» → ¿Hospital Universitario del Norte? Se sugiere; nunca se asume.
            sugeridos = [reg.etiqueta(c) for c in parecidos]
            pregunta_ = (f"No tengo un cliente que se llame exactamente «{desconocidas[0]}». ¿Te refieres a {sugeridos[0]}?"
                         if len(sugeridos) == 1 else
                         f"No tengo un cliente que se llame exactamente «{desconocidas[0]}». ¿Te refieres a alguno de estos?")
            return Validacion("aclaracion", pregunta_, opciones=sugeridos)
        return Validacion("sin_informacion",
                          f"No tengo un cliente que se llame «{desconocidas[0]}». Los clientes que manejo son: "
                          + ", ".join(_lista_clientes(ctx)) + ". ¿Es alguno de ellos?", opciones=_lista_clientes(ctx))

    notas: list[str] = []
    cliente_explicito = ids[0] if len(ids) == 1 else None
    if necesita_cliente:
        if not ids:
            if sesion.cliente_activo:
                ids = [sesion.cliente_activo]
                notas.append(f"Asumo que sigues hablando de {reg.etiqueta(sesion.cliente_activo)}, el cliente activo de la conversación.")
            else:
                parecidos = reg.parecidos(pregunta)
                if len(parecidos) == 1:        # «horario del hospital universitario», «santa maria»: se sugiere, no se asume
                    return Validacion("aclaracion", f"¿Te refieres a {reg.etiqueta(parecidos[0])}?",
                                      opciones=[reg.etiqueta(parecidos[0])] + [o for o in _lista_clientes(ctx)
                                                                               if o != reg.etiqueta(parecidos[0])])
                return Validacion("aclaracion", "¿De qué cliente me hablas? Cada uno tiene sus propias reglas y no quiero mezclarlas.",
                                  opciones=_lista_clientes(ctx))
        elif len(ids) > 1 and not plan.comparativa:
            return Validacion("aclaracion", "Nombraste varios clientes. ¿Te respondo para uno solo o quieres que los compare?",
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
    # Pregunta sobre UN cliente con protocolo y un plan que solo consulta circulares (reglas generales): falta el protocolo.
    # Observado con Qwen3-4B (corrida del 3-dic-2026, PRO-07 y PRO-08): «¿qué pasa con la facturación si no cumplimos el
    # indicador de oportunidad con Vida Plena?» se planificó solo con circulares y la respuesta fue «no hay información».
    # Las secciones se eligen por las palabras de la pregunta que aparecen en su descripción; si ninguna coincide, no se
    # agrega nada (el plan de circulares puede ser el correcto, por ejemplo los canales de atención a clientes).
    secciones = secciones_por_pregunta(pregunta) if cliente_explicito else []
    if (secciones and ctx.corpus.protocolo_de(cliente_explicito) is not None
            and all(p.herramienta in ("circular_vigente", "circular_historial") for p in resueltos)):
        resueltos.append(Paso(id=f"p{len(plan.pasos) + 1}", herramienta="protocolo_consultar",
                              parametros={"cliente_id": cliente_explicito, "secciones": secciones}))
        notas_internas = f"se agregó el protocolo de {cliente_explicito}: el plan solo consultaba circulares"
        descartados.setdefault("_agregado", []).append(notas_internas)
    v = Validacion("ok", pasos=resueltos, clientes=list(ids), cliente_explicito=cliente_explicito, notas=notas,
                   errores=[f"{pid}: {e}" for pid, es in descartados.items() for e in es])
    v.descartados = descartados
    return v
