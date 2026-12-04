"""Grafo de orquestación (LangGraph).

normalizar → planificar → validar → ejecutar (sub-agentes) → sintetizar → verificar ─┬→ (reparar 1 vez) → sintetizar
                                                                                       └→ [aprobación humana] → responder

El LLM solo toca «planificar» y «sintetizar». Cliente, fechas, cifras, vigencia y calendario los decide código.
Todo el estado del grafo es JSON puro (dicts, listas, cadenas) para que el punto de control pueda guardarlo y reanudarlo.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .config import Config
from .conocimiento.clientes import norm
from .contexto import construir_contexto
from .herramientas.base import Contexto
from .herramientas.precios import catalogo_productos
from .llm.base import LLM, ErrorLLM, crear_llm
from .modelos import AccionPropuesta, Evidencia, Plan, Respuesta, Verificacion
from .nodos import planificar as n_planificar
from .nodos import sintetizar as n_sintetizar
from .nodos.validar import validar_plan
from .nodos.verificar import RE_CITA, normalizar_citas, verificar
from .plantilla import plantilla_evidencias
from .conversacion import es_seguimiento, es_sugerencia, respuesta_a_aclaracion
from .seguridad import CAPACIDADES, cortesia, es_inyeccion

# Sugerencias que se ofrecen al saludar (preguntas que el agente sí responde con las fuentes cargadas)
EJEMPLOS_INICIO = ["¿Cuándo puedo entregar en el Hospital Universitario del Norte?",
                   "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?",
                   "¿Hay algún incidente activo ahora?"]
# Lo que el agente consulta, dicho en una frase corta (los mensajes no repiten la lista larga de CAPACIDADES)
DOMINIO_CORTO = "protocolos de entrega, circulares internas, precios de convenio y logs de las aplicaciones"
from .sesion import Sesion
from .subagentes import Supervisor


class Estado(TypedDict, total=False):
    pregunta: str
    fecha_ref: str
    sesion: dict
    plan: dict
    val: dict
    pasos: list
    evidencias: list
    notas: list
    sin_info: list
    opciones: list
    eventos: list
    hay_sin_vigente: bool
    usa_calendario: bool
    permitidos: list
    borrador: str
    verificacion: dict
    reparaciones: int
    errores_sintesis: list
    accion: dict
    final: dict               # respuesta ya decidida (salidas tempranas y acciones)
    ruta: str
    t0: float
    tiempos: dict
    traza_id: str
    notas_validacion: list
    intencion: str
    llm_error: str
    seguimiento: bool            # se vuelve a redactar la respuesta anterior con sus evidencias
    pregunta_sintesis: str       # lo que se le pasa al redactor en un seguimiento
    mensaje_usuario: str         # lo que escribió la persona (si respondía una aclaración, `pregunta` es la pregunta unida)


@dataclass
class Pendiente:
    """Acción que espera la decisión de una persona (human-in-the-loop, H1)."""
    hilo: str
    accion: AccionPropuesta
    respuesta_previa: Respuesta


@dataclass
class Resultado:
    respuesta: Respuesta | None = None
    pendiente: Pendiente | None = None
    sesion: Sesion = field(default_factory=Sesion)


def _plano(x):
    return json.loads(json.dumps(x, ensure_ascii=False, default=str))


class Agente:
    def __init__(self, config: Config | None = None, llm: LLM | None = None):
        self.config = config or Config.desde_entorno()
        base = construir_contexto(self.config)
        self.llm = llm or crear_llm(self.config, base.clientes, base.corpus.servicios(),
                                    [p["nombre"] for p in catalogo_productos(base).values()])
        self.supervisor = Supervisor.construir(self.config, self.llm)
        self.version_corpus = hashlib.sha256(json.dumps(base.corpus.manifiesto, sort_keys=True).encode()).hexdigest()[:16]
        # temas de circulares con su descripción (salen de los datos, no del código): el planificador los necesita
        self.temas = {r.tema: r.descripcion for r in base.corpus.reglas if r.tema != "ejecutivos_cuenta"}
        self._ctx_cache: dict[str, Contexto] = {}
        self.grafo = self._construir()

    # ------------------------------------------------------------------ API pública
    def contexto(self, fecha_ref: str | None = None) -> Contexto:
        clave = fecha_ref or "_defecto"
        if clave not in self._ctx_cache:
            self._ctx_cache[clave] = construir_contexto(self.config, fecha_ref)
        return self._ctx_cache[clave]

    def calentar(self) -> bool:
        """Solo con el modelo local: envía una vez el prompt del planificador para que el servidor lo deje en caché y la
        primera pregunta real no pague su lectura completa. Devuelve True si se calentó. Nunca lanza error."""
        if self.llm.proveedor != "local":
            return False
        try:
            self.llm.texto("calentar", n_planificar.sistema_planificador(self.temas),
                           n_planificar.construir_entrada("calentamiento", "2026-01-01", None, None), max_tokens=1)
            # también el inicio del prompt del redactor, que va a la otra ranura del servidor
            self.llm.texto("calentar", n_sintetizar.SISTEMA, "{}", max_tokens=1)
            return True
        except ErrorLLM:
            return False
        finally:
            # el calentamiento no cuenta en la traza de ninguna pregunta (solo se quita su propia medición)
            est = self.llm.estadisticas
            est.llamadas = [m for m in est.llamadas if m.tarea != "calentar"]

    def consultar(self, pregunta: str, sesion: Sesion | None = None, fecha_ref: str | None = None) -> Resultado:
        sesion = sesion or Sesion()
        f = fecha_ref or sesion.fecha_referencia or self.contexto().fecha_ref.isoformat()
        hilo = uuid.uuid4().hex[:12]
        entrada: Estado = {"pregunta": pregunta, "fecha_ref": f, "sesion": sesion.a_dict(), "t0": time.perf_counter(),
                           "tiempos": {}, "traza_id": hilo, "reparaciones": 0}
        return self._correr(entrada, hilo, sesion)

    def decidir(self, pendiente: Pendiente, decision: str, titulo: str | None = None, cuerpo: str | None = None,
                sesion: Sesion | None = None) -> Resultado:
        """Reanuda el grafo con la decisión de la persona: «aprobar», «editar» o «rechazar»."""
        if decision not in ("aprobar", "editar", "rechazar"):
            raise ValueError("la decisión debe ser aprobar, editar o rechazar")
        return self._correr(Command(resume={"decision": decision, "titulo": titulo, "cuerpo": cuerpo}), pendiente.hilo,
                            sesion or Sesion())

    def _correr(self, entrada, hilo: str, sesion: Sesion) -> Resultado:
        cfg = {"configurable": {"thread_id": hilo}}
        salida = self.grafo.invoke(entrada, cfg)
        if "__interrupt__" in salida:
            payload = salida["__interrupt__"][0].value
            accion = AccionPropuesta.model_validate(payload["accion"])
            previa = Respuesta.model_validate(payload["respuesta_previa"])
            nueva = Sesion.desde_dict(payload["sesion"])
            return Resultado(pendiente=Pendiente(hilo, accion, previa), sesion=nueva)
        final = salida["final"]
        return Resultado(respuesta=Respuesta.model_validate(final["respuesta"]), sesion=Sesion.desde_dict(final["sesion"]))

    # ------------------------------------------------------------------ construcción del grafo
    def _construir(self):
        g = StateGraph(Estado)
        for nombre, fn in (("normalizar", self.n_normalizar), ("planificar", self.n_planificar), ("validar", self.n_validar),
                           ("ejecutar", self.n_ejecutar), ("sintetizar", self.n_sintetizar), ("verificar", self.n_verificar),
                           ("aprobacion", self.n_aprobacion), ("responder", self.n_responder)):
            g.add_node(nombre, self._medido(nombre, fn))
        g.add_edge(START, "normalizar")
        g.add_conditional_edges("normalizar", lambda s: "responder" if s.get("final") else "planificar", ["responder", "planificar"])
        g.add_conditional_edges("planificar", lambda s: "responder" if s.get("final") else ("sintetizar" if s.get("seguimiento") else "validar"),
                                ["responder", "sintetizar", "validar"])
        g.add_conditional_edges("validar", lambda s: "responder" if s.get("final") else "ejecutar", ["responder", "ejecutar"])
        g.add_conditional_edges("ejecutar", self._tras_ejecutar, ["responder", "sintetizar", "aprobacion"])
        g.add_edge("sintetizar", "verificar")
        g.add_conditional_edges("verificar", self._tras_verificar, ["sintetizar", "responder"])
        g.add_edge("aprobacion", "responder")
        g.add_edge("responder", END)
        return g.compile(checkpointer=InMemorySaver())

    def _medido(self, nombre: str, fn):
        def envoltura(estado: Estado) -> dict:
            t = time.perf_counter()
            out = fn(estado)
            tiempos = dict(estado.get("tiempos") or {})
            tiempos[nombre] = round(tiempos.get(nombre, 0) + (time.perf_counter() - t) * 1000, 2)
            out["tiempos"] = tiempos
            return out
        return envoltura

    # ------------------------------------------------------------------ utilidades de respuesta
    def _respuesta(self, estado: Estado, comportamiento: str, texto: str, *, evidencias: list[Evidencia] | None = None,
                   notas: list[str] | None = None, opciones: list[str] | None = None, verificacion: Verificacion | None = None,
                   accion: AccionPropuesta | None = None, sesion: Sesion | None = None) -> dict:
        sesion = sesion or Sesion.desde_dict(estado["sesion"])
        evs = evidencias or []
        citadas = sorted(set(RE_CITA.findall(texto)), key=lambda x: int(x[1:]))
        plan = Plan.model_validate(estado["plan"]) if estado.get("plan") else None
        r = Respuesta(comportamiento=comportamiento, texto=texto, citas=citadas, evidencias=evs, plan=plan,
                      verificacion=verificacion, accion=accion, notas=list(dict.fromkeys(notas or [])),
                      fecha_referencia=estado["fecha_ref"], cliente_activo=sesion.cliente_activo,
                      traza_id=estado["traza_id"], opciones=opciones or [])
        return {"respuesta": r.model_dump(), "sesion": sesion.a_dict()}

    def _msg_fuera(self, que: str) -> str:
        return f"{que} Lo mío son los {DOMINIO_CORTO}. ¿Te ayudo con algo de eso?"

    # ------------------------------------------------------------------ nodos
    def n_normalizar(self, s: Estado) -> dict:
        p = " ".join(s["pregunta"].split())
        s2 = {**s, "pregunta": p}
        if not p:
            return {"pregunta": p, "final": self._respuesta(s2, "aclaracion", "Escribe tu pregunta y la consulto en las fuentes.")}
        if len(p) > self.config.max_largo_pregunta:
            return {"pregunta": p, "final": self._respuesta(
                s2, "aclaracion", f"La pregunta es demasiado larga ({len(p)} caracteres; el máximo es {self.config.max_largo_pregunta}). ¿Puedes resumirla?")}
        if es_inyeccion(p):
            return {"pregunta": p, "intencion": "rechazo", "final": self._respuesta(
                s2, "rechazo", "Eso no lo puedo hacer: no puedo compartir ni modificar mis instrucciones internas. "
                               f"Si necesitas algo de los {DOMINIO_CORTO}, con gusto lo consulto.")}
        sesion = Sesion.desde_dict(s["sesion"])
        nombre = self.config.nombre_agente
        tipo = cortesia(p, nombre)
        if tipo == "acuse" and es_sugerencia(sesion.pendiente):
            tipo = None                        # «¿Te refieres a X?» → «ok»: es la respuesta, no un acuse
        if tipo:
            ya_hablamos = bool(sesion.historial)
            texto = {"saludo": (f"¡Hola de nuevo! ¿Qué más necesitas consultar?" if ya_hablamos else
                                f"¡Hola! Soy {nombre}. Te ayudo a consultar {DOMINIO_CORTO}. ¿Qué necesitas saber?"),
                     "gracias": "¡Con gusto! Si te surge otra duda, aquí estoy.",
                     "acuse": "Perfecto. ¿Te ayudo con algo más?",
                     "despedida": "¡Hasta pronto! Aquí estaré cuando lo necesites."}[tipo]
            opciones = EJEMPLOS_INICIO if tipo == "saludo" and not ya_hablamos else []
            return {"pregunta": p, "intencion": "cortesia", "final": self._respuesta(s2, "conversacion", texto, opciones=opciones)}
        try:
            ctx = self.contexto(s["fecha_ref"])
        except ValueError:
            return {"pregunta": p, "final": self._respuesta(s2, "aclaracion", f"La fecha de referencia «{s['fecha_ref']}» no es válida.")}
        # ¿Responde la aclaración que el agente acaba de pedir? Entonces la pregunta es la original más este dato.
        unida = respuesta_a_aclaracion(p, sesion.pendiente, ctx.clientes)
        if unida:
            return {"pregunta": unida, "mensaje_usuario": p}
        return {"pregunta": p}

    def n_planificar(self, s: Estado) -> dict:
        sesion = Sesion.desde_dict(s["sesion"])
        # «no entiendo», «explícamelo mejor»: se decide con código si hay una respuesta anterior (Qwen3-4B clasificó
        # «no entiendo la respuesta» como «rechazo»). No se llama al planificador.
        if sesion.ultima and es_seguimiento(s["pregunta"]):
            return {"intencion": "seguimiento", **self._preparar_seguimiento(s, sesion)}
        plan, error, avisos = None, None, None
        for _ in range(2):
            # Un reintento. Con temperatura 0, repetir la misma petición puede repetir el mismo fallo (observado con
            # Qwen3-4B: dos planes seguidos cortados por el tope), así que el segundo intento le informa el error al modelo.
            try:
                plan = n_planificar.planificar(self.llm, s["pregunta"], s["fecha_ref"], sesion.cliente_activo, sesion.ultimo_tema,
                                               avisos, temas=self.temas, pregunta_previa=(sesion.ultima or {}).get("pregunta"),
                                               historial=sesion.historial)
                break
            except ErrorLLM as e:
                error = e
                avisos = [f"El intento anterior falló ({str(e)[:90]}). Devuelve un plan corto y válido."]
        if plan is None:
            e = error
            if "cuota diaria" in str(e):
                texto = f"Ahora no puedo responder: {e}."
            else:
                texto = (f"No pude interpretar tu pregunta porque el modelo no respondió bien ({e}). "
                         "Inténtalo de nuevo o cambia el modelo de lenguaje en la barra lateral.")
            return {"final": self._respuesta(s, "sin_informacion", texto)}
        out: dict = {"plan": plan.model_dump(), "intencion": plan.intencion}
        s2 = {**s, **out}
        if plan.intencion in ("rechazo", "fuera_de_alcance"):
            # Los intentos de manipulación ya los detuvo el filtro de normalizar (comportamiento «rechazo»). Si el LLM marca
            # «rechazo» algo que el filtro no vio, se responde como fuera de alcance: con Qwen3-4B se observaron «rechazos» de
            # mensajes inocentes («hola»). La respuesta no revela nada en ningún caso.
            out["final"] = self._respuesta(s2, "fuera_de_alcance", self._msg_fuera(
                "Eso no lo tengo en mis fuentes y prefiero no improvisar una respuesta."), opciones=EJEMPLOS_INICIO)
        elif plan.intencion == "conversacion":
            out["final"] = self._conversar(s2)
        elif plan.intencion == "seguimiento":
            out.update(self._preparar_seguimiento(s2, sesion))
        return out

    def _conversar(self, s: Estado) -> dict:
        """Mensajes sobre el propio asistente. El LLM redacta con naturalidad, pero SIN datos de las fuentes: el verificador
        (sin evidencias) rechaza cualquier cifra, correo o cliente; si falla, se usa un texto fijo."""
        ctx = self.contexto(s["fecha_ref"])
        nombre = self.config.nombre_agente
        empresa = self.config.nombre_empresa
        historial = Sesion.desde_dict(s["sesion"]).historial
        respaldo = (f"Soy {nombre}, el asistente de consulta interna de {empresa}. Te ayudo con {CAPACIDADES}. Pregúntame como le "
                    "preguntarías a un compañero: yo busco en la fuente que corresponde, te respondo con lo que dicen los documentos "
                    "y te muestro de dónde sale cada dato. Si me falta algo, como el cliente, te lo pregunto.")
        if historial:
            respaldo = ("Perdón si no fui claro. Dime qué necesitas (por ejemplo, el cliente y el tema) y lo consulto de una vez; "
                        "si te ofrezco opciones, puedes elegir una o escribirme la respuesta.")
        texto, v = None, None
        try:
            texto = n_sintetizar.conversar(self.llm, s["pregunta"], nombre, CAPACIDADES, EJEMPLOS_INICIO, empresa, historial)
            v = verificar(texto, [], set(), ctx.clientes, s["pregunta"], s["fecha_ref"], False, False, [],
                          [CAPACIDADES, nombre, empresa] + EJEMPLOS_INICIO)
        except ErrorLLM:
            pass
        notas = []
        if not texto or (v is not None and not v.ok):
            if v is not None and not v.ok:
                notas.append("La redacción del modelo incluía datos sin respaldo (" + "; ".join(v.fallos) + "); se usa el texto fijo.")
            texto, v = respaldo, None
        return self._respuesta(s, "conversacion", texto, opciones=[] if historial else EJEMPLOS_INICIO, verificacion=v, notas=notas)

    def _preparar_seguimiento(self, s: Estado, sesion: Sesion) -> dict:
        """«Explícamelo mejor», «resúmelo»: se vuelve a redactar con las MISMAS evidencias de la respuesta anterior y se
        verifica igual que cualquier respuesta. Nunca se mezclan clientes: si el mensaje nombra a otro cliente, se pregunta."""
        u = sesion.ultima
        if not u:
            return {"final": self._respuesta(s, "aclaracion", "No tengo una respuesta anterior en esta conversación sobre la cual "
                                                              "ampliar. ¿Qué necesitas consultar?", opciones=EJEMPLOS_INICIO)}
        ctx = self.contexto(s["fecha_ref"])
        nuevos = [m.cliente_id for m in ctx.clientes.menciones(s["pregunta"]) if m.cliente_id not in (u.get("clientes") or [])]
        if nuevos:
            # «¿y para San Rafael?» NO es un seguimiento: es el mismo tema para otro cliente. Se consulta de nuevo con los
            # pasos del último tema (nunca se reutilizan las evidencias del cliente anterior).
            if sesion.ultimo_tema:
                from .modelos import Paso
                plan = Plan(intencion="consulta", cliente_texto=None, clientes_texto=[], comparativa=False, fecha=None,
                            pasos=[Paso(id=f"p{i + 1}", herramienta=t["herramienta"], parametros=dict(t["parametros"]))
                                   for i, t in enumerate(sesion.ultimo_tema)], aclaracion=None)
                return {"intencion": "consulta", "plan": plan.model_dump()}
            return {"final": self._respuesta(
                s, "aclaracion", f"¿Qué quieres saber de {ctx.clientes.etiqueta(nuevos[0])}? Pregúntame y lo consulto en su protocolo.")}
        return {"seguimiento": True, "evidencias": u["evidencias"], "notas": u.get("notas") or [], "sin_info": [],
                "permitidos": u.get("clientes") or [], "hay_sin_vigente": u.get("hay_sin_vigente", False),
                "usa_calendario": u.get("usa_calendario", False),
                # el redactor sabe que la respuesta anterior no sirvió: debe decirlo distinto, más simple y más corto
                "pregunta_sintesis": (f"{s['pregunta']} (la persona pide esto sobre la respuesta a su pregunta anterior: "
                                      f"«{u['pregunta']}». Explícalo con otras palabras, más simple y más corto que antes, "
                                      "empezando por lo esencial; puedes usar viñetas.)")}

    def n_validar(self, s: Estado) -> dict:
        ctx = self.contexto(s["fecha_ref"])
        sesion = Sesion.desde_dict(s["sesion"])
        plan = Plan.model_validate(s["plan"])
        v = validar_plan(plan, s["pregunta"], ctx, sesion)
        out: dict = {}
        if v.tipo == "invalido":     # una sola replanificación, con los errores a la vista
            try:
                plan = n_planificar.planificar(self.llm, s["pregunta"], s["fecha_ref"], sesion.cliente_activo, sesion.ultimo_tema, v.errores,
                                               temas=self.temas, historial=sesion.historial)
                v = validar_plan(plan, s["pregunta"], ctx, sesion)
                out["plan"] = plan.model_dump()
            except ErrorLLM:
                pass
            if v.tipo == "invalido":
                v.tipo, v.mensaje = "aclaracion", "No pude armar una consulta válida con lo que escribiste. ¿Puedes reformularla indicando cliente, servicio o tema?"
        s2 = {**s, **out}
        if v.tipo in ("aclaracion", "sin_informacion"):
            out["final"] = self._respuesta(s2, v.tipo, v.mensaje or "", opciones=v.opciones)
            return out
        out.update({"pasos": [p.model_dump() for p in v.pasos], "permitidos": v.clientes, "notas_validacion": v.notas,
                    "val": {"cliente_explicito": v.cliente_explicito, "descartados": v.descartados}})
        return out

    def n_ejecutar(self, s: Estado) -> dict:
        from .modelos import Paso
        ctx = self.contexto(s["fecha_ref"])
        pasos = [Paso.model_validate(p) for p in s["pasos"]]
        res = self.supervisor.ejecutar_plan(pasos, ctx)
        estados = res.estados
        mensajes = [r.mensaje for r in res.resultados.values() if r.mensaje and r.estado != "ok"]
        opciones = [o for r in res.resultados.values() for o in r.opciones]
        hay_sin_vigente = any(r.datos.get("estado_vigencia") == "sin_vigente" for r in res.resultados.values())
        usa_cal = any(p.herramienta in ("calendario_dia_habil", "calcular_despacho") for p in pasos)
        notas = list(s.get("notas_validacion") or []) + res.notas
        out: dict = {"evidencias": [e.model_dump() for e in res.evidencias], "notas": notas, "sin_info": mensajes, "opciones": opciones,
                     "eventos": [asdict(e) for e in res.traza], "hay_sin_vigente": hay_sin_vigente, "usa_calendario": usa_cal}
        # «¿qué clientes hay?»: la herramienta de catálogo declara qué clientes nombra; solo en esa respuesta se permiten
        listados = {c for r in res.resultados.values() for c in r.datos.get("clientes_listados", [])}
        if listados:
            out["permitidos"] = sorted(set(s.get("permitidos") or []) | listados)
        s2 = {**s, **out}
        evs = res.evidencias
        ses = self._sesion_nueva(s, Sesion.desde_dict(s["sesion"]), False)       # un cliente nombrado pasa a ser el activo
        if s.get("intencion") == "accion":
            ok = next((r for r in res.resultados.values() if r.estado == "ok" and r.datos.get("servicio") and "ticket" in r.datos), None)
            if ok is None:
                texto = " ".join(mensajes) or "No hay un incidente activo sobre el cual abrir un ticket."
                out["final"] = self._respuesta(s2, "sin_informacion", texto, evidencias=evs, notas=notas, sesion=ses)
            else:
                out["accion"] = self._borrador(ok.datos, evs).model_dump()
            return out
        if all(e == "aclaracion" for e in estados):
            # una sola pregunta a la vez: varias aclaraciones seguidas se sienten como un formulario
            out["final"] = self._respuesta(s2, "aclaracion", next(iter(dict.fromkeys(mensajes)), "¿Me das un poco más de detalle?"),
                                           notas=notas, opciones=list(dict.fromkeys(opciones)), sesion=ses)
        elif not any(e == "ok" for e in estados):
            cit = " ".join(f"[{e.id}]" for e in evs)
            texto = " ".join(mensajes) + (f" {cit}" if cit else "")
            ver = verificar(texto, evs, set(s.get("permitidos") or []), ctx.clientes, s["pregunta"], s["fecha_ref"],
                            hay_sin_vigente, usa_cal, notas, self._extra_verificacion(ctx, s2))
            out["final"] = self._respuesta(s2, "sin_informacion", texto, evidencias=evs, notas=notas, verificacion=ver, sesion=ses)
        return out

    def _tras_ejecutar(self, s: Estado) -> str:
        if s.get("final"):
            return "responder"
        return "aprobacion" if s.get("accion") else "sintetizar"

    def _borrador(self, d: dict, evs: list[Evidencia]) -> AccionPropuesta:
        """Borrador de ticket construido por código con datos de la evidencia (nada lo inventa un LLM)."""
        t = d["ticket"] or {}
        ids = [e.id for e in evs]
        lineas = [f"Servicio afectado: {d['servicio']}.",
                  f"Ticket de la alerta crítica: {t.get('ticket', 'no registrado')} (prioridad registrada: {t.get('prioridad', 'sin dato')}; "
                  f"registrado {t.get('registrado', 'sin dato')})."]
        inc = next((e for e in evs if e.tipo == "log" and e.datos.get("healthchecks_caidos_seguidos")), None)
        if inc:
            lineas.append(f"Healthchecks caídos seguidos: {inc.datos['healthchecks_caidos_seguidos']}.")
        if d.get("ans"):
            a = d["ans"]
            lineas.append(f"ANS aplicable según la circular vigente: prioridad {a['Prioridad']}, primera respuesta {a['Tiempo de primera respuesta']}, "
                          f"solución {a['Tiempo de solución']}.")
        if d.get("linea_incidentes"):
            lineas.append(f"Línea de incidentes críticos 24/7: {d['linea_incidentes']}.")
        lineas.append("Evidencias: " + ", ".join(f"[{i}]" for i in ids) + ".")
        return AccionPropuesta(titulo=f"Escalamiento: incidente activo en {d['servicio']}" + (f" ({t['ticket']})" if t.get("ticket") else ""),
                               cuerpo="\n".join(lineas), destinatario=d.get("correo_soporte") or "(sin correo en la circular vigente)",
                               prioridad=t.get("prioridad"), evidencias=ids)

    def n_sintetizar(self, s: Estado) -> dict:
        evs = [Evidencia.model_validate(e) for e in s["evidencias"]]
        previa = s.get("verificacion")
        reparaciones, errores = s["reparaciones"], None
        if previa and not previa["ok"]:                      # segunda pasada: reparación con los fallos a la vista
            reparaciones += 1
            errores = previa["fallos"]
        try:
            texto = normalizar_citas(n_sintetizar.sintetizar(self.llm, s.get("pregunta_sintesis") or s["pregunta"], s["fecha_ref"],
                                                             evs, s["notas"], s["sin_info"], errores))
            return {"borrador": texto, "llm_error": "", "reparaciones": reparaciones, "errores_sintesis": errores or []}
        except ErrorLLM as e:
            return {"borrador": "", "llm_error": str(e), "reparaciones": reparaciones, "errores_sintesis": errores or []}

    def n_verificar(self, s: Estado) -> dict:
        ctx = self.contexto(s["fecha_ref"])
        evs = [Evidencia.model_validate(e) for e in s["evidencias"]]
        if s.get("llm_error"):
            return {"verificacion": Verificacion(ok=False, fallos=[f"el LLM falló: {s['llm_error']}"], reparaciones=s["reparaciones"]).model_dump()}
        v = verificar(s["borrador"], evs, set(s.get("permitidos") or []), ctx.clientes, s["pregunta"], s["fecha_ref"],
                      s["hay_sin_vigente"], s["usa_calendario"], s["notas"], self._extra_verificacion(ctx, s))
        v.reparaciones = s["reparaciones"]
        return {"verificacion": v.model_dump()}

    @staticmethod
    def _extra_verificacion(ctx: Contexto, s: Estado) -> list[str]:
        """Texto generado por código que respalda cifras: mensajes de las herramientas y etiquetas del registro de clientes."""
        return list(s.get("sin_info") or []) + [ctx.clientes.etiqueta(c) for c in (s.get("permitidos") or [])]

    def _tras_verificar(self, s: Estado) -> str:
        v = s["verificacion"]
        if v["ok"]:
            return "responder"
        if s["reparaciones"] < self.config.max_reparaciones and not s.get("llm_error"):
            return "sintetizar"
        return "responder"

    def n_aprobacion(self, s: Estado) -> dict:
        sesion = Sesion.desde_dict(s["sesion"])
        accion = AccionPropuesta.model_validate(s["accion"])
        evs = [Evidencia.model_validate(e) for e in s["evidencias"]]
        sesion = self._sesion_nueva(s, sesion, True)
        previa = self._respuesta(
            s, "accion_con_aprobacion",
            f"Preparé un borrador de ticket de escalamiento para el incidente activo. **No se ha enviado nada**: necesito tu aprobación.\n\n"
            f"**{accion.titulo}**\nPara: {accion.destinatario}\n{accion.cuerpo}",
            evidencias=evs, notas=s["notas"], accion=accion, sesion=sesion)
        previa["respuesta"]["auditoria"] = {"eventos": s.get("eventos") or [], "tiempos_ms": s.get("tiempos") or {}, "llamadas_llm": [],
                                            "reparaciones": 0, "proveedor": self.llm.proveedor, "modelo": self.llm.modelo,
                                            "version_corpus": self.version_corpus}
        decision = interrupt({"accion": accion.model_dump(), "respuesta_previa": previa["respuesta"], "sesion": sesion.a_dict()})
        # El tiempo que la persona tarda en decidir no es latencia del agente: el reloj se reinicia al reanudar.
        reinicio = {"t0": time.perf_counter()}
        if decision["decision"] == "rechazar":
            texto = "Cancelé el borrador. No se creó ni se envió ningún ticket."
            return {**reinicio, "final": self._respuesta(s, "accion_con_aprobacion", texto, evidencias=evs, notas=s["notas"], sesion=sesion)}
        titulo = decision.get("titulo") or accion.titulo
        cuerpo = decision.get("cuerpo") or accion.cuerpo
        self.config.bandeja_salida.mkdir(parents=True, exist_ok=True)
        ruta = self.config.bandeja_salida / f"ticket-{s['traza_id']}.json"
        ruta.write_text(json.dumps({"envio": "SIMULADO: no se envió a ningún sistema ni persona", "titulo": titulo, "para": accion.destinatario,
                                    "cuerpo": cuerpo, "decision": decision["decision"], "evidencias": accion.evidencias,
                                    "aprobado_en": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=2), encoding="utf-8")
        texto = (f"Ticket {'editado y ' if decision['decision'] == 'editar' else ''}aprobado. Envío **simulado**: quedó guardado en la bandeja de salida local "
                 f"({ruta.name}); no se envió a ningún sistema ni persona.")
        return {**reinicio, "final": self._respuesta(s, "accion_con_aprobacion", texto, evidencias=evs, notas=s["notas"], sesion=sesion,
                                         accion=AccionPropuesta(titulo=titulo, cuerpo=cuerpo, destinatario=accion.destinatario,
                                                                prioridad=accion.prioridad, evidencias=accion.evidencias))}

    def _sesion_nueva(self, s: Estado, sesion: Sesion, guardar_tema: bool) -> Sesion:
        n = Sesion(sesion.cliente_activo, list(sesion.ultimo_tema), sesion.fecha_referencia, sesion.turnos + 1, sesion.ultima,
                   sesion.pendiente, list(sesion.historial))
        explicito = (s.get("val") or {}).get("cliente_explicito")
        if explicito:
            n.cliente_activo = explicito                      # un cliente nuevo REEMPLAZA al anterior: nada se arrastra
        if guardar_tema and s.get("pasos"):
            tema = [{"herramienta": p["herramienta"],
                     "parametros": {k: (",".join(v) if isinstance(v, list) else v) for k, v in p["parametros"].items()
                                    if k != "cliente_id" and not str(v).startswith("@")}}
                    for p in s["pasos"] if p["herramienta"] != "escalar_incidente"]
            if tema:
                n.ultimo_tema = tema
        return n

    def n_responder(self, s: Estado) -> dict:
        if s.get("final"):
            fin = s["final"]
        else:
            evs = [Evidencia.model_validate(e) for e in s["evidencias"]]
            v = Verificacion.model_validate(s["verificacion"])
            texto = s["borrador"]
            nota_extra: list[str] = []
            if not v.ok:       # respaldo: evidencias tal como salen de las fuentes, nunca un texto sin verificar
                texto = ("No pude redactar una respuesta que pase la verificación, así que te muestro las evidencias tal como salen de las fuentes.\n\n"
                         + plantilla_evidencias([{"id": e.id, "titulo": e.titulo, "texto": e.texto} for e in evs], s["sin_info"]))
                nota_extra = ["La redacción no pasó la verificación (" + "; ".join(v.fallos) + "); se muestran las evidencias sin redactar."]
            sesion = self._sesion_nueva(s, Sesion.desde_dict(s["sesion"]), True)
            # la respuesta queda disponible para un seguimiento («explícamelo mejor»): sus evidencias, sus clientes y sus banderas
            previa = (Sesion.desde_dict(s["sesion"]).ultima or {}) if s.get("seguimiento") else {}
            clientes = sorted(set(s.get("permitidos") or []) | {e.cliente_id for e in evs if e.cliente_id})
            sesion.ultima = {"pregunta": previa.get("pregunta") or s["pregunta"], "evidencias": [e.model_dump() for e in evs],
                             "clientes": clientes, "notas": s["notas"], "hay_sin_vigente": s.get("hay_sin_vigente", False),
                             "usa_calendario": s.get("usa_calendario", False)}
            fin = self._respuesta(s, "respuesta", texto, evidencias=evs, notas=s["notas"] + nota_extra, verificacion=v, sesion=sesion)
            fin["respuesta"]["notas"] = list(dict.fromkeys(fin["respuesta"]["notas"]))
        fin = self._con_sesion_y_traza(s, fin)
        return {"final": fin}

    def _con_sesion_y_traza(self, s: Estado, fin: dict) -> dict:
        r = fin["respuesta"]
        ses = Sesion.desde_dict(fin["sesion"])
        # Una consulta que NO termina en respuesta (aclaración, sin información, fuera de alcance…) descarta la respuesta
        # anterior guardada: un «explícamelo» posterior no debe referirse a algo que ya no es el tema de la conversación.
        # Se conserva en los mensajes de cortesía, en la conversación sobre el asistente y en los seguimientos.
        if r["comportamiento"] != "respuesta" and s.get("intencion") not in (None, "cortesia", "conversacion", "seguimiento"):
            ses.ultima = None
        # Aclaración pendiente: la pregunta (ya unida, si venía de otra aclaración) queda esperando el dato que falta.
        # Cualquier otro final la descarta; la cortesía («ok», «gracias») no la toca.
        if r["comportamiento"] == "aclaracion" and s.get("intencion") in ("consulta", "accion"):
            ses.pendiente = {"pregunta": s["pregunta"], "mensaje": r["texto"], "opciones": r.get("opciones") or []}
        elif s.get("intencion") != "cortesia":
            ses.pendiente = None
        ses.registrar_turno(s.get("mensaje_usuario") or s["pregunta"], r["texto"])
        fin["sesion"] = ses.a_dict()
        r["cliente_activo"] = Sesion.desde_dict(fin["sesion"]).cliente_activo
        r["notas"] = list(dict.fromkeys(r["notas"] + [f"Fecha de referencia: {s['fecha_ref']}"]))
        r["auditoria"] = self._escribir_traza(s, r)
        return fin

    def _escribir_traza(self, s: Estado, r: dict) -> dict:
        """Escribe la traza JSONL y devuelve el resumen de auditoría que viaja con la respuesta."""
        llamadas = [asdict(m) for m in self.llm.estadisticas.reiniciar()]
        auditoria = {"eventos": s.get("eventos") or [], "tiempos_ms": s.get("tiempos") or {},
                     "pasos_descartados": (s.get("val") or {}).get("descartados") or {},
                     "total_ms": round((time.perf_counter() - s["t0"]) * 1000, 2) if s.get("t0") else None,
                     "llamadas_llm": llamadas, "reparaciones": s.get("reparaciones", 0), "proveedor": self.llm.proveedor,
                     "modelo": self.llm.modelo, "version_corpus": self.version_corpus}
        try:
            self.config.runs_dir.mkdir(parents=True, exist_ok=True)
            tiempo_total = round((time.perf_counter() - s["t0"]) * 1000, 2) if s.get("t0") else None
            registro = {"id": s["traza_id"], "momento": datetime.now().isoformat(timespec="seconds"), "pregunta": s["pregunta"],
                        "mensaje_usuario": s.get("mensaje_usuario") or s["pregunta"],
                        "fecha_referencia": s["fecha_ref"], "proveedor": self.llm.proveedor, "modelo": self.llm.modelo,
                        "comportamiento": r["comportamiento"], "respuesta": r["texto"], "opciones": r.get("opciones") or [],
                        # el borrador del redactor solo se guarda si NO pasó la verificación (para diagnosticar el fallo)
                        "borrador_rechazado": s.get("borrador") if (s.get("verificacion") or {}).get("ok") is False else None,
                        "notas": r.get("notas") or [],
                        "plan": s.get("plan"), "pasos": s.get("pasos"), "eventos": s.get("eventos"),
                        "pasos_descartados": (s.get("val") or {}).get("descartados") or {},
                        "evidencias": [e["id"] for e in r["evidencias"]], "citas": r["citas"], "verificacion": r.get("verificacion"),
                        "reparaciones": s.get("reparaciones", 0), "tiempos_ms": s.get("tiempos"), "total_ms": tiempo_total,
                        "llamadas_llm": llamadas, "version_corpus": self.version_corpus}
            with (self.config.runs_dir / "trazas.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(_plano(registro), ensure_ascii=False) + "\n")
        except OSError:
            pass            # la traza nunca debe romper la respuesta
        return _plano(auditoria)
