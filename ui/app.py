"""Interfaz web (Streamlit) del agente. Ejecutar:  streamlit run ui/app.py

- El nombre y el avatar salen de la configuración (AGENTE_NOMBRE, AGENTE_AVATAR_DIR), nunca del código.
- Las entradas de texto y fecha usan un componente propio (ui/componentes/controles): en este equipo el antivirus
  bloquea módulos que cargan los widgets nativos de texto, fecha y selección, y los argumentos `help=`.
"""
from __future__ import annotations

import html
import re
import sys
import threading
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
for p in (RAIZ / "src", RAIZ / "ui"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import streamlit as st  # noqa: E402

import controles  # noqa: E402
import vista  # noqa: E402
from agente.config import Config  # noqa: E402
from agente.grafo import Agente  # noqa: E402
from agente.modelos import Respuesta  # noqa: E402
from agente.sesion import Sesion  # noqa: E402

ASSETS = Path(__file__).resolve().parent / "assets"
EJEMPLOS = [
    ("Protocolos de entrega", "¿Cuándo puedo entregar en el Hospital Universitario del Norte?"),
    ("Circulares vigentes", "¿Hasta qué hora atiende la Mesa de Ayuda los sábados?"),
    ("Precios y convenios", "¿Cuál es el precio de convenio de la Enoxaparina 40 mg para la Clínica San Rafael?"),
    ("Logs de aplicaciones", "¿Hay algún incidente activo ahora?"),
    ("Cruce de fuentes", "Se cayó facturación, ¿a quién escalo y en cuánto tiempo responden?"),
    ("Despacho y festivos", "Hice un pedido hoy lunes 7 de diciembre de 2026 a las 11:00 a.m. ¿Cuándo se despacha?"),
]

_CFG_PAGINA = Config.desde_entorno()
st.set_page_config(page_title=f"{_CFG_PAGINA.nombre_agente} · {_CFG_PAGINA.nombre_empresa}", page_icon="🧭", layout="wide",
                   initial_sidebar_state="expanded")


PROVEEDORES_UI = [("local", "Local · Qwen3-4B (llama.cpp)", "Qwen3-4B en este equipo (llama.cpp)"),
                  ("gemini", "Gemini", "API de Google"), ("simulado", "Simulado (sin LLM)", "sin LLM")]


@st.cache_resource(show_spinner="Cargando datos y verificando su integridad…")
def cargar_agente(proveedor: str) -> Agente:
    """Un agente por proveedor, creado una sola vez por proceso. Cambiar de proveedor en la interfaz no recarga los datos
    del otro ni pierde la caché del modelo local."""
    agente = Agente(Config.desde_entorno().para_proveedor(proveedor))
    # Con el modelo local, el prompt del planificador se deja en la caché del servidor en segundo plano: la interfaz
    # aparece de inmediato y la primera pregunta no paga la lectura completa del prompt. Sin efecto con otros proveedores.
    threading.Thread(target=agente.calentar, daemon=True, name="calentar-llm").start()
    return agente


def selector_proveedor(cfg: Config) -> None:
    """Botones para elegir el LLM. Se usan botones y no un `selectbox`: el antivirus de este equipo bloquea ese widget.
    La conversación se conserva al cambiar; cada respuesta indica en su auditoría qué proveedor la produjo."""
    ss = st.session_state
    st.markdown('<div class="campo" style="margin-top:8px;margin-bottom:4px"><div class="et">Modelo de lenguaje</div></div>',
                unsafe_allow_html=True)
    # uno debajo del otro: en tres columnas la barra lateral cortaba las etiquetas («Ge…», «Sim…»)
    estados = {p: cfg.disponibilidad(p) for p, _, _ in PROVEEDORES_UI}
    for p, etiqueta, _ in PROVEEDORES_UI:
        with st.container():
            activo = ss.proveedor == p
            # con un ticket esperando aprobación no se cambia: la pausa vive en el grafo del agente que la creó
            bloqueado = ss.get("pendiente") is not None
            # el tema de la barra lateral no distingue bien el botón primario: el activo lleva ✓ y el no disponible lo dice
            rotulo = f"✓ {etiqueta}" if activo else (etiqueta if estados[p][0] else f"{etiqueta} · no disponible")
            if st.button(rotulo, key=f"prov_{p}", use_container_width=True, type="primary" if activo else "secondary",
                         disabled=((not estados[p][0]) or bloqueado) and not activo):
                if not activo:
                    ss.proveedor = p
                    st.rerun()
    desc = next(d for p, _, d in PROVEEDORES_UI if p == ss.proveedor)
    ok, motivo = estados[ss.proveedor]
    no_disponibles = [f"{e}: {estados[p][1]}" for p, e, _ in PROVEEDORES_UI if not estados[p][0]]
    st.markdown(f'<div class="pie-side" style="margin-top:2px"><div>{html.escape(desc)} · '
                f'{"✓ " if ok else "⚠ "}{html.escape(motivo)}</div>'
                + "".join(f"<div>{html.escape(n)}</div>" for n in no_disponibles) + "</div>", unsafe_allow_html=True)


def css() -> None:
    texto = (ASSETS / "estilos.css").read_text(encoding="utf-8") + (ASSETS / "app.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{texto}</style>", unsafe_allow_html=True)


def iniciar_estado(agente: Agente) -> None:
    ss = st.session_state
    ss.setdefault("mensajes", [])
    ss.setdefault("sesion", Sesion(fecha_referencia=agente.contexto().fecha_ref.isoformat()))
    ss.setdefault("pendiente", None)
    ss.setdefault("ultima_pregunta", "")
    ss.setdefault("cola", None)
    ss.setdefault("auditoria", True)
    ss.setdefault("conversacion", 0)


def barra_lateral(agente: Agente) -> None:
    cfg, ss = agente.config, st.session_state
    corpus = agente.contexto().corpus
    with st.sidebar:
        av = vista.img_avatar(cfg.avatar_dir, "reposo", cfg.nombre_agente, 48)
        st.markdown(f'<div class="brand">{av}<div><div class="nombre">{html.escape(cfg.nombre_agente)}</div>'
                    f'<div class="sub">Asistente de consulta · {html.escape(cfg.nombre_empresa)}</div></div></div>', unsafe_allow_html=True)
        if st.button("＋  Nueva conversación", use_container_width=True, key="nueva"):
            ss.mensajes, ss.pendiente, ss.cola = [], None, None
            ss.sesion = Sesion(fecha_referencia=ss.sesion.fecha_referencia)
            ss.conversacion += 1
            st.rerun()
        st.markdown('<div class="sec" style="margin-top:14px">Contexto</div>', unsafe_allow_html=True)
        envio = controles.fecha(valor=ss.sesion.fecha_referencia or "",
                                ayuda="Define qué circular está vigente. Por defecto, el día del último registro de logs.")
        if envio:
            try:
                date.fromisoformat(envio["fecha"])
                ss.sesion.fecha_referencia = envio["fecha"]
                st.rerun()
            except ValueError:
                st.error("Fecha no válida.")
        cli = ss.sesion.cliente_activo
        nombre_cli = agente.contexto().clientes.etiqueta(cli) if cli else "Ninguno (pregunto si hace falta)"
        st.markdown(f'<div class="campo" style="margin-top:8px"><div class="et">Cliente activo</div><div class="val">{html.escape(nombre_cli)}</div></div>',
                    unsafe_allow_html=True)
        selector_proveedor(cfg)
        st.markdown(f'<div class="campo"><div class="et">Modelo en uso</div><div class="val">{html.escape(agente.llm.proveedor)} '
                    f'<small>{html.escape(str(agente.llm.modelo))}</small></div></div>', unsafe_allow_html=True)
        etiqueta = "Ocultar cómo lo resolví" if ss.auditoria else "Mostrar cómo lo resolví"
        if st.button(etiqueta, use_container_width=True, key="aud"):
            ss.auditoria = not ss.auditoria
            st.rerun()
        st.markdown('<div class="sec" style="margin-top:14px">Fuentes</div>', unsafe_allow_html=True)
        fuentes = [("Protocolos de entrega", f"{len(corpus.protocolos)} clientes con protocolo"), ("Circulares internas", f"{len(corpus.circulares)} circulares"),
                   ("Precios y convenios", f"{len(corpus.precios)} registros"), ("Logs de aplicaciones", f"{len(corpus.logs):,} eventos".replace(",", "."))]
        st.markdown("".join(f'<div class="fuente"><div class="ico">●</div><div><div class="t">{t}</div><div class="d">{d}</div></div><div class="punto"></div></div>'
                            for t, d in fuentes), unsafe_allow_html=True)
        rev = corpus.estado_revision_reglas
        aviso = "Reglas de vigencia: revisión humana pendiente" if rev != "aprobada" else "Reglas de vigencia: aprobadas"
        st.markdown(f'<div class="pie-side"><div>{html.escape(aviso)}</div>'
                    f'<div>Fechas de los anexos desplazadas +{corpus.desplazamiento_dias} días.</div><div>Datos verificados contra el manifiesto.</div></div>',
                    unsafe_allow_html=True)


def inicio(agente: Agente) -> None:
    cfg = agente.config
    av = vista.img_retrato(cfg.avatar_dir, cfg.nombre_agente, 190)
    st.markdown(f'<div class="hero">{av}<h2>Hola, soy {html.escape(cfg.nombre_agente)}</h2>'
                f'<div class="lead">Soy el asistente de consulta interna de {html.escape(cfg.nombre_empresa)}. Pregúntame como le '
                'preguntarías a un compañero: por un protocolo de entrega, una circular, un precio o un incidente. Yo busco en la fuente '
                'que corresponde y te muestro de dónde sale cada dato.</div></div>', unsafe_allow_html=True)
    cols = st.columns(3)
    for i, (cat, q) in enumerate(EJEMPLOS):
        with cols[i % 3]:
            if st.button(f"**{cat}**  \n{q}", key=f"ej{i}", use_container_width=True):
                st.session_state.cola = q
                st.rerun()


def opciones(r: Respuesta, m: dict, indice: int) -> None:
    st.markdown('<div class="opciones-lbl">Elige una opción:</div>', unsafe_allow_html=True)
    cols = st.columns(min(3, len(r.opciones)))
    for j, op in enumerate(r.opciones[:6]):
        with cols[j % len(cols)]:
            if st.button(op, key=f"op{st.session_state.conversacion}_{indice}_{j}", use_container_width=True):
                limpia = re.sub(r"\s*\((CLI-\d{3}|MED-\d{4})\)$", "", op)
                # Se envía solo la opción, como si la persona la hubiera escrito. El agente sabe qué aclaración quedó
                # pendiente y la une a la pregunta original (agente/conversacion.py), igual que una respuesta escrita.
                st.session_state.cola = op if op.rstrip().endswith("?") else limpia
                st.rerun()


def aprobacion(agente: Agente) -> None:
    ss = st.session_state
    p = ss.pendiente
    if p is None:
        return
    a = p.accion
    st.markdown('<div style="margin:-6px 0 6px 58px"><span class="sello">Envío simulado: nada sale hacia ningún sistema ni persona</span></div>',
                unsafe_allow_html=True)
    _, col = st.columns([0.05, 0.95])
    with col:
        envio = controles.ticket(titulo=a.titulo, para=a.destinatario, cuerpo=a.cuerpo, key=f"ticket_{p.hilo}")
    if envio:
        editado = envio["titulo"] != a.titulo or envio["cuerpo"] != a.cuerpo
        decision = "rechazar" if envio["decision"] == "rechazar" else ("editar" if editado else "aprobar")
        res = agente.decidir(p, decision, titulo=envio["titulo"], cuerpo=envio["cuerpo"], sesion=ss.sesion)
        ss.mensajes.append({"rol": "agente", "respuesta": res.respuesta.model_dump(), "pregunta": ss.ultima_pregunta})
        ss.sesion, ss.pendiente = res.sesion, None
        st.rerun()


def procesar(agente: Agente, pregunta: str) -> None:
    ss = st.session_state
    ss.mensajes.append({"rol": "user", "texto": pregunta})
    ss.ultima_pregunta = pregunta
    marcador = st.empty()
    marcador.html(vista.burbuja_usuario(pregunta) + vista.tarjeta_pensando(agente.config.nombre_agente, agente.config.avatar_dir))
    res = agente.consultar(pregunta, ss.sesion)
    ss.sesion = res.sesion
    if res.pendiente is not None:
        ss.pendiente = res.pendiente
        ss.mensajes.append({"rol": "agente", "respuesta": res.pendiente.respuesta_previa.model_dump(), "pregunta": pregunta})
    else:
        ss.mensajes.append({"rol": "agente", "respuesta": res.respuesta.model_dump(), "pregunta": pregunta})
    marcador.empty()
    st.rerun()


def main() -> None:
    css()
    ss = st.session_state
    if "proveedor" not in ss:
        # abre con el de LLM_PROVIDER si está disponible; si no (p. ej. servidor local apagado), con el primero que lo esté
        preferidos = [_CFG_PAGINA.llm_proveedor] + [p for p, _, _ in PROVEEDORES_UI if p != _CFG_PAGINA.llm_proveedor]
        ss.proveedor = next(p for p in preferidos if p == "simulado" or _CFG_PAGINA.disponibilidad(p)[0])
    try:
        agente = cargar_agente(ss.proveedor)
    except Exception as e:        # p. ej. Gemini sin clave: se avisa y se vuelve al simulado, nunca se cae la interfaz
        st.error(f"No se pudo usar el proveedor «{ss.proveedor}»: {e}. Se usa el simulado.")
        ss.proveedor = "simulado"
        agente = cargar_agente("simulado")
    iniciar_estado(agente)
    barra_lateral(agente)
    ss = st.session_state
    st.markdown(f'<div class="top-app"><h1>Consulta</h1><div style="display:flex;gap:8px">'
                f'<span class="badge b-gris">Referencia {html.escape(ss.sesion.fecha_referencia or "")}</span>'
                f'<span class="badge b-teal">{html.escape(agente.llm.proveedor)}</span></div></div>', unsafe_allow_html=True)
    # Estructura FIJA: la posición del componente de chat en el árbol de Streamlit no debe depender de cuántos mensajes
    # hay. Si cambia, Streamlit recrea su iframe y a veces no le envía el «render» (caja oculta; verificado con
    # ui/captura.py en la 3.ª pregunta). Por eso: columnas siempre iguales, un contenedor para todo lo variable y el chat
    # después de ese contenedor.
    izq, der = st.columns([3, 1.35], gap="medium") if ss.auditoria else (st.container(), None)
    ultima: Respuesta | None = None
    with izq:
        zona = st.container()
        with st.container(key="caja_chat"):          # fija abajo por CSS (ui/assets/app.css, .st-key-caja_chat)
            envio = controles.chat(placeholder=f"Escribe tu pregunta para {agente.config.nombre_agente}…",
                                   nota="Respondo solo con las fuentes cargadas y cito cada dato. Las acciones requieren tu aprobación.",
                                   maximo=agente.config.max_largo_pregunta, disabled=ss.pendiente is not None,
                                   mensajes=len(ss.mensajes), key="chat")
    pregunta = (envio or {}).get("texto") or ss.cola
    ss.cola = None
    with zona:
        if not ss.mensajes and not pregunta:
            st.markdown('<div style="height:10px"></div>', unsafe_allow_html=True)
            inicio(agente)
        else:
            # La conversación es un panel con desplazamiento propio y ANCLADO AL FINAL (ui/assets/app.css: flex column-reverse
            # en .st-key-conversacion con un único hijo, .st-key-hilo). Lo último —la tarjeta de espera o la respuesta— queda
            # siempre a la vista junto a la caja, sin JavaScript; si la persona sube a leer, el navegador conserva su posición.
            with st.container(key="conversacion"):
                with st.container(key="hilo"):
                    for i, m in enumerate(ss.mensajes):
                        if m["rol"] == "user":
                            st.html(vista.burbuja_usuario(m["texto"]))
                            continue
                        r = Respuesta.model_validate(m["respuesta"])
                        st.html(vista.tarjeta_agente(agente.config.nombre_agente, r, agente.config.avatar_dir))
                        ultima = r
                        if r.opciones and i == len(ss.mensajes) - 1 and ss.pendiente is None:
                            opciones(r, m, i)
                    aprobacion(agente)
                    if pregunta and ss.pendiente is None:
                        procesar(agente, pregunta)
    if der is not None:
        with der:
            if ultima is not None:
                st.html(vista.panel_auditoria(ultima))
            else:
                st.html("<div class='panel-aud'><h4>Cómo lo resolví</h4><div class='ev-fila'>Aquí verás el plan, los sub-agentes, "
                        "la verificación y las evidencias de cada respuesta.</div></div>")


main()
