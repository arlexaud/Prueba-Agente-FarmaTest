"""Genera las maquetas de alta fidelidad de la interfaz como HTML y las renderiza a PNG con Edge (Playwright).

Uso:  <python con playwright> ui/diseno/generar_maquetas.py
Salida: docs/diseno/*.png y ui/diseno/avatar/*.svg

Los datos de dominio (horas, correos, tickets, fechas, vigencias) son REALES y salen de los anexos ya desplazados.
Los tiempos de respuesta y el nombre del agente son ilustrativos: se indican en cada maqueta.
"""
from __future__ import annotations

import itertools
from pathlib import Path

from playwright.sync_api import sync_playwright

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
SALIDA = RAIZ / "docs" / "diseno"
CSS = (AQUI / "estilos.css").read_text(encoding="utf-8")
NOMBRE = "Faro"  # nombre del agente (en la app es configurable con AGENTE_NOMBRE)
EMPRESA = "Audifarma"  # empresa del enunciado; los anexos ficticios dicen «FarmaTest S.A.»
_ids = itertools.count(1)


# ------------------------------------------------------------------ contraste (WCAG 2.1)
def _lum(hex_: str) -> float:
    h = hex_.lstrip("#")
    canales = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canales]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contraste(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


PARES = [  # (descripción, texto, fondo)
    ("Texto principal sobre fondo de la app", "#0f2233", "#f3f6f9"),
    ("Texto principal sobre tarjeta", "#0f2233", "#ffffff"),
    ("Texto secundario sobre tarjeta", "#52657a", "#ffffff"),
    ("Texto tenue (fecha, ayudas) sobre tarjeta", "#5f7185", "#ffffff"),
    ("Texto tenue sobre fondo de la app", "#5f7185", "#f3f6f9"),
    ("Texto tenue sobre sugerencia (gris claro)", "#5f7185", "#f3f6f9"),
    ("Número de fuente «E1» (blanco sobre teal 700)", "#ffffff", "#0b7a70"),
    ("Blanco sobre botón primario (teal 700)", "#ffffff", "#0b7a70"),
    ("Blanco sobre mensaje del usuario (navy 800)", "#ffffff", "#10304f"),
    ("Texto de barra lateral (secundario)", "#9fb6c9", "#0b1f33"),
    ("Títulos de sección de la barra lateral", "#8fa8bd", "#0b1f33"),
    ("Insignia «vigente»", "#166534", "#e6f6ec"),
    ("Insignia «aviso»", "#8a4b08", "#fff3dc"),
    ("Insignia «error»", "#991b1b", "#fdecec"),
    ("Insignia «información»", "#1e40af", "#e8effe"),
    ("Insignia «aprobación humana»", "#5b21b6", "#f1e9fe"),
    ("Referencia [E1] en el texto sobre fondo menta", "#0a6f65", "#d9f3ef"),
    ("Insignia «teal» (herramientas)", "#0b7a70", "#eefaf8"),
]


# ------------------------------------------------------------------ iconos (trazo, 24x24)
_ICONOS = {
    "doc": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h8"/>',
    "campana": '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
    "etiqueta": '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><circle cx="7" cy="7" r="1.2"/>',
    "actividad": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    "calendario": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    "usuario": '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v4M15 1v4M9 19v4M15 19v4M1 9h4M1 15h4M19 9h4M19 15h4"/>',
    "check": '<path d="M20 6L9 17l-5-5"/>',
    "alerta": '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
    "enviar": '<path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4 20-7z"/>',
    "escudo": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "reloj": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "correo": '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M22 6l-10 7L2 6"/>',
    "mas": '<path d="M12 5v14M5 12h14"/>',
    "copiar": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "ojo": '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    "enlace": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "pausa": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "cruce": '<path d="M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
}


def ico(nombre: str, tam: int = 18, grosor: float = 2) -> str:
    return (f'<svg width="{tam}" height="{tam}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="{grosor}" stroke-linecap="round" stroke-linejoin="round">{_ICONOS[nombre]}</svg>')


# ------------------------------------------------------------------ avatar
ESTADOS = {  # nombre: (color1, color2, etiqueta, descripción)
    "reposo": ("#19b5a5", "#2563eb", "En reposo", "Listo para consultar"),
    "pensando": ("#19b5a5", "#2563eb", "Pensando", "Planificando y consultando"),
    "verificando": ("#10b981", "#0e7490", "Verificando", "Comprobando citas y cifras"),
    "alerta": ("#f59e0b", "#d97706", "Aviso", "Diferencia entre fuentes"),
    "esperando": ("#8b5cf6", "#6d28d9", "Esperando", "Aprobación humana"),
    "duda": ("#64748b", "#475569", "Necesita aclarar", "Falta un dato o no hay fuente"),
}


def nexo(estado: str = "reposo", tam: int = 48, solo_def: bool = False) -> str:
    c1, c2, *_ = ESTADOS[estado]
    k = next(_ids)
    g = f"g{k}"
    sat = [(55, 55), (145, 55), (55, 145), (145, 145)]
    lineas = "".join(f'<line x1="100" y1="100" x2="{x}" y2="{y}" stroke="#fff" stroke-width="5" opacity=".92"/>' for x, y in sat)
    nodos = "".join(f'<circle cx="{x}" cy="{y}" r="15" fill="{"#fde68a" if estado == "alerta" else "#cfe3ff"}" stroke="#fff" stroke-width="4"/>' for x, y in sat)
    anillo = f'<circle cx="100" cy="100" r="97" fill="none" stroke="{c1}" stroke-width="3" stroke-dasharray="5 9" opacity=".7"/>' if estado == "pensando" else ""
    ojos = (f'<circle cx="91" cy="96" r="3.4" fill="#0f2233"/><circle cx="109" cy="96" r="3.4" fill="#0f2233"/>'
            f'<path d="M90,107 Q100,117 110,107" fill="none" stroke="#0f2233" stroke-width="3.2" stroke-linecap="round"/>')
    centro = {
        "reposo": ojos,
        "pensando": ('<circle cx="91" cy="92" r="3.4" fill="#0f2233"/><circle cx="109" cy="92" r="3.4" fill="#0f2233"/>'
                     '<circle cx="90" cy="108" r="2.6" fill="#0f2233"/><circle cx="100" cy="108" r="2.6" fill="#0f2233"/><circle cx="110" cy="108" r="2.6" fill="#0f2233"/>'),
        "verificando": '<path d="M85,101 L96,112 L117,89" fill="none" stroke="#059669" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>',
        "alerta": '<rect x="96.5" y="80" width="7" height="24" rx="3.5" fill="#b45309"/><circle cx="100" cy="115" r="4.6" fill="#b45309"/>',
        "esperando": '<rect x="88" y="85" width="8" height="30" rx="2.5" fill="#6d28d9"/><rect x="104" y="85" width="8" height="30" rx="2.5" fill="#6d28d9"/>',
        "duda": ('<circle cx="91" cy="97" r="3.4" fill="#0f2233"/><circle cx="109" cy="97" r="3.4" fill="#0f2233"/>'
                 '<path d="M103,88 L115,84" fill="none" stroke="#0f2233" stroke-width="3" stroke-linecap="round"/>'
                 '<path d="M92,110 L108,110" fill="none" stroke="#0f2233" stroke-width="3.2" stroke-linecap="round"/>'),
    }[estado]
    return (f'<svg width="{tam}" height="{tam}" viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg">'
            f'<defs><linearGradient id="{g}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>'
            f'{anillo}<polygon points="100,8 182,54 182,146 100,192 18,146 18,54" fill="url(#{g})"/>'
            f'{lineas}{nodos}<circle cx="100" cy="100" r="31" fill="#fff"/>{centro}</svg>')


# ------------------------------------------------------------------ piezas comunes
def barra_lateral(estado_av: str = "reposo", cliente: str | None = None, modelo: str = "Gemini") -> str:
    cli = (f'<div class="val"><span>{cliente}</span><small>cambiar</small></div>' if cliente
           else '<div class="val"><span style="color:#9fb6c9;font-weight:500">Sin cliente activo</span></div>')
    seg = "".join(f'<span class="{"on" if m == modelo else ""}">{m}</span>' for m in ("Gemini", "Local", "Simulado"))
    fuentes = [("doc", "Protocolos", "3 clientes · 9 secciones"), ("campana", "Circulares", "5 · con vigencia por sección"),
               ("etiqueta", "Precios y convenios", "39 registros · 5 clientes"), ("actividad", "Logs de servicios", "2.211 eventos · 7 servicios")]
    filas = "".join(f'<div class="fuente"><div class="ico">{ico(i, 17)}</div><div><div class="t">{t}</div><div class="d">{d}</div></div><div class="punto"></div></div>'
                    for i, t, d in fuentes)
    return f'''<aside class="side">
  <div class="brand">{nexo(estado_av, 50)}<div><div class="nombre">{NOMBRE}</div><div class="sub">Asistente de consulta · {EMPRESA}</div></div></div>
  <div class="btn-nuevo">{ico("mas", 17)} Nueva conversación</div>
  <div>
    <div class="sec">Contexto de la consulta</div>
    <div class="campo"><div class="et">Fecha de referencia</div><div class="val"><span>Mié 2 dic 2026</span><span style="opacity:.8">{ico("calendario", 17)}</span></div></div>
    <div class="campo"><div class="et">Cliente activo</div>{cli}</div>
    <div class="campo" style="padding-bottom:10px"><div class="et" style="margin-bottom:6px">Modelo de lenguaje</div><div class="seg">{seg}</div></div>
  </div>
  <div><div class="sec">Fuentes conectadas</div>{filas}</div>
  <div class="pie-side"><div>{ico("escudo", 15)} <b>Corpus verificado</b> · 10 de 10 archivos (SHA-256)</div><div>Datos de prueba ficticios · FarmaTest S.A.</div></div>
</aside>'''


def barra_superior(titulo: str = "Consulta", extra: str = "") -> str:
    return (f'<div class="top"><h1>{titulo}</h1><div class="der">{extra}'
            f'<span class="badge b-warn">{ico("alerta", 14)} Datos de prueba</span>'
            f'<span class="badge b-ok">{ico("check", 14)} Fuentes en línea</span></div></div>')


def entrada(texto: str = "Pregunta por protocolos, circulares, precios o logs…", apagada: bool = False, nota: str = "") -> str:
    nota = nota or f"{NOMBRE} cita sus fuentes y muestra la vigencia · Enter para enviar"
    return (f'<div class="entrada"><div class="caja {"off" if apagada else ""}"><span class="ph">{texto}</span>'
            f'<div class="envio {"off" if apagada else ""}">{ico("enviar", 20)}</div></div><div class="nota">{nota}</div></div>')


def pagina(app: str) -> str:
    return f'<!doctype html><html lang="es"><head><meta charset="utf-8"><style>{CSS}</style></head><body>{app}</body></html>'


def app(lateral: str, centro: str, panel: str = "") -> str:
    return f'<div class="app {"con-panel" if panel else ""}">{lateral}<main class="main">{centro}</main>{panel}</div>'


def chip_f(n: str, titulo: str, aux: str, estado: str = "") -> str:
    ins = f' <span class="badge b-ok" style="padding:1px 8px">{ico("check", 12)} Vigente</span>' if estado == "vigente" else ""
    return f'<span class="chip-f"><span class="n">{n}</span><span><b>{titulo}</b> <span class="a">{aux}</span>{ins}</span></span>'


# ------------------------------------------------------------------ páginas
def p_inicio() -> str:
    cats = [
        ("doc", "Protocolos por cliente", ["¿En qué horario recibe mercancía la Clínica San Rafael?", "¿Qué multa hay por retrasarse con el Hospital Universitario del Norte?"]),
        ("campana", "Circulares vigentes", ["¿Hasta qué hora atiende la Mesa de Ayuda los sábados?", "¿Quién es el analista N2 de ERP y WMS?"]),
        ("etiqueta", "Precios y convenios", ["¿Qué descuento tiene el Acetaminofén para la Droguería La Esperanza?", "¿Qué productos tiene en convenio la Clínica Santa María del Lago?"]),
        ("actividad", "Logs y servicios", ["¿Hay algún incidente activo ahora?", "¿Cómo estuvo el ERP en las últimas 24 horas?"]),
    ]
    tarjetas = "".join(f'<div class="cat"><div class="cab"><div class="ico">{ico(i, 18)}</div>{t}</div>' + "".join(f'<span class="sug">{q}</span>' for q in qs) + "</div>" for i, t, qs in cats)
    centro = (barra_superior("Nueva conversación") +
              f'<div class="hero"><div style="filter:drop-shadow(0 14px 22px rgba(14,143,131,.28))">{nexo("reposo", 112)}</div>'
              f'<h2>Hola, soy {NOMBRE}</h2><p class="lead">Consulto los protocolos por cliente, las circulares vigentes, los precios con convenio y el estado de los servicios. '
              f'Siempre te muestro de dónde sale cada dato y si sigue vigente.</p>'
              f'<div class="cats">{tarjetas}</div>'
              f'<div class="cruce"><div class="ico">{ico("cruce", 20)}</div><div><div class="t">También cruzo fuentes</div>'
              f'<div class="q">«Se cayó facturación, ¿a quién escalo y en cuánto tiempo responden?»</div></div></div></div>' + entrada())
    return pagina(app(barra_lateral("reposo"), centro))


def p_respuesta() -> str:
    tarjeta = f'''<div class="card">
  <div class="hdr-card"><span class="quien">{NOMBRE}</span><span class="cuando">cruzó 2 fuentes</span>
    <div class="der"><span class="badge b-info">{ico("actividad", 13)} Logs</span><span class="badge b-info">{ico("campana", 13)} Circulares</span></div></div>
  <p><b>Facturación está caída desde las 17:10.</b> Los últimos 5 chequeos de salud (17:10 a 17:50) respondieron 503<span class="ref">E1</span> y ya existe el ticket <b>MA-2025-0412</b><span class="ref">E1</span>.</p>
  <ul class="lista">
    <li><span class="vineta">{ico("correo", 13)}</span><span><b>A quién escalar:</b> soporte.facturacion@farmatest.example o la línea de incidentes críticos 24/7, 555-0400<span class="ref">E2</span></span></li>
    <li><span class="vineta">{ico("reloj", 13)}</span><span><b>Tiempos del ANS</b> para «usuario no puede facturar» (prioridad Alta): primera respuesta en 1 hora y solución en 8 horas<span class="ref">E3</span></span></li>
  </ul>
  <div class="callout warn"><span class="ic">{ico("alerta", 20)}</span><div><b>Las fuentes no coinciden.</b> El ticket se registró con prioridad <b>Crítica</b><span class="ref">E1</span>, pero la tabla del ANS clasifica «usuario no puede facturar» como <b>Alta</b><span class="ref">E3</span>. Para prioridad Crítica el ANS fija 15 minutos y 4 horas<span class="ref">E3</span>. No puedo decidir cuál aplica; confírmalo con la Mesa de Ayuda.</div></div>
  <div class="fuentes"><div class="tit">Fuentes citadas</div>
    {chip_f("E1", "Logs de aplicaciones", "· facturación · 2026-12-02 17:10–17:50")}
    {chip_f("E2", "CI-2025-003", "· Canales de atención", "vigente")}
    {chip_f("E3", "CI-2025-003", "· Tiempos de respuesta (ANS)", "vigente")}
  </div>
  <div class="acciones"><span class="btn peq">{ico("copiar", 15)} Copiar</span><span class="btn peq">{ico("ojo", 15)} Ver auditoría completa</span>
    <span class="btn primario peq" style="margin-left:auto">{ico("correo", 15)} Preparar ticket de escalamiento</span></div>
</div>'''
    hilo = (f'<div class="hilo"><div class="msg-user">Se cayó facturación, ¿a quién escalo y en cuánto tiempo responden?</div>'
            f'<div class="msg-agente"><div class="av">{nexo("alerta", 40)}</div>{tarjeta}</div></div>')
    panel = f'''<aside class="panel"><h4>Cómo lo resolví</h4><div class="sub">Cada paso es verificable. Los pasos en naranja usan el modelo de lenguaje.</div>
  <div class="linea">
    <div class="paso"><div class="num cod">1</div><div><div class="t">Fijé el contexto</div><div class="d">Fecha de referencia 2026-12-02 · «ahora» = 17:59:34</div></div></div>
    <div class="paso"><div class="num llm">2</div><div><div class="t">Planifiqué 3 pasos</div><div class="d">Logs → canales de soporte → ANS</div><span class="mini">modelo de lenguaje</span></div></div>
    <div class="paso"><div class="num cod">3</div><div><div class="t">Sub-agente Logs e Incidentes</div><div class="d">Incidente activo: <b>facturación</b></div><span class="mini">handoff → Circulares</span></div></div>
    <div class="paso"><div class="num cod">4</div><div><div class="t">Sub-agente Circulares</div><div class="d">Canales y ANS vigentes el 2026-12-02: CI-2025-003</div></div></div>
    <div class="paso"><div class="num llm">5</div><div><div class="t">Redacté con 3 evidencias</div><div class="d">Solo con lo que encontré; cada afirmación lleva su cita</div><span class="mini">modelo de lenguaje</span></div></div>
    <div class="paso"><div class="num ok">{ico("check", 15, 2.6)}</div><div><div class="t">Verifiqué la respuesta</div><div class="d">Citas válidas · horas, correo y teléfono presentes en la evidencia · discrepancia expuesta</div></div></div>
  </div>
  <div class="kv"><span>Modelo</span><span>Gemini (nube)</span><span>Evidencias</span><span>3</span><span>Reparaciones</span><span>0</span><span>Tiempo total</span><span>6,4 s (ilustrativo)</span></div>
</aside>'''
    return pagina(app(barra_lateral("alerta"), barra_superior("Consulta") + hilo + entrada(), panel))


def p_aprobacion() -> str:
    tarjeta = f'''<div class="card aprob">
  <div class="hdr-card"><span class="quien">Borrador de ticket de escalamiento</span><div class="der"><span class="badge b-violet">{ico("pausa", 13)} Esperando tu aprobación</span></div></div>
  <div class="form-f">
    <div class="et">Para</div><div class="in">soporte.facturacion@farmatest.example</div>
    <div class="et">Asunto</div><div class="in">Incidente activo: facturación sin respuesta (ticket MA-2025-0412)</div>
    <div class="et">Prioridad</div><div class="in">Crítica <span style="color:var(--faint)">· la registrada en el ticket MA-2025-0412</span></div>
    <div class="et">Mensaje</div><div class="in largo">Facturación no responde desde las 17:10 del 2026-12-02: los chequeos de salud de las 17:10, 17:20, 17:30, 17:40 y 17:50 devolvieron 503. El ticket MA-2025-0412 ya fue registrado con prioridad Crítica. Se solicita atención.</div>
  </div>
  <div class="fuentes" style="border-top:0;padding-top:0;margin-bottom:10px">{chip_f("E1", "Logs de aplicaciones", "· facturación")}{chip_f("E2", "CI-2025-003", "· Canales de atención", "vigente")}</div>
  <div style="margin-bottom:12px"><span class="sello">{ico("alerta", 16)} Envío simulado: se guarda en la bandeja de salida local; no sale ningún correo real</span></div>
  <div class="acciones" style="margin-top:0"><span class="btn primario">{ico("check", 17)} Aprobar y enviar (simulado)</span><span class="btn">Editar</span><span class="btn peligro">Rechazar</span></div>
</div>'''
    hilo = (f'<div class="hilo"><div class="msg-user">Abre un ticket de escalamiento para el incidente de facturación.</div>'
            f'<div class="msg-agente"><div class="av">{nexo("esperando", 40)}</div><div style="flex:1;min-width:0">'
            f'<p style="margin:0 0 12px;font-size:14.5px">Preparé este borrador a partir de lo que encontré. <b>No se enviará hasta que lo apruebes.</b> Puedes editar cualquier campo.</p>{tarjeta}</div></div></div>')
    return pagina(app(barra_lateral("esperando"), barra_superior("Consulta", f'<span class="badge b-violet">{ico("pausa", 13)} Requiere aprobación</span>') +
                      hilo + entrada("Responde a la aprobación para continuar…", True, "La conversación está en pausa hasta que apruebes, edites o rechaces el borrador"), ""))


def p_auditoria() -> str:
    dag = f'''<div class="card"><h3>Plan y pasos</h3><div class="dag">
  <div class="nodo llm"><div class="h"><span class="badge b-gris">Planificador</span> 3 pasos, máximo permitido 4</div><div class="c">p1 → p2 (usa el servicio de p1) · p3 independiente</div></div>
  <div class="flecha-v"></div>
  <div class="nodo"><div class="h"><span class="badge b-info">p1</span> Sub-agente Logs e Incidentes</div><div class="c">logs_incidentes_activos(ahora="2026-12-02 17:59:34") → ["facturacion"]</div></div>
  <div class="flecha-v"></div>
  <div class="nodo"><div class="h"><span class="badge b-info">p2</span> Sub-agente Circulares <span class="badge b-violet" style="padding:1px 8px">handoff</span></div><div class="c">circular_vigente("canales_soporte", servicio=@p1, 2026-12-02) → CI-2025-003</div></div>
  <div class="nodo"><div class="h"><span class="badge b-info">p3</span> Sub-agente Circulares</div><div class="c">circular_vigente("ans", 2026-12-02) → CI-2025-003</div></div>
  <div class="flecha-v"></div>
  <div class="nodo llm"><div class="h"><span class="badge b-gris">Sintetizador</span> redacta con E1, E2 y E3</div></div>
</div></div>'''
    evid = f'''<div class="card"><h3>Evidencias</h3><table class="evid"><thead><tr><th>ID</th><th>Fuente y vigencia</th><th>Qué aporta</th></tr></thead><tbody>
  <tr><td class="id">E1</td><td>logs_aplicaciones.csv<br><span style="color:var(--faint)">facturación</span><br><span class="badge b-gris" style="margin-top:4px">Dato operativo, sin vigencia</span></td><td>503 en 5 chequeos (17:10–17:50) · ticket MA-2025-0412, prioridad Crítica</td></tr>
  <tr><td class="id">E2</td><td>CI-2025-003<br><span style="color:var(--faint)">Canales de atención</span><br><span class="badge b-ok" style="margin-top:4px">Vigente 2026-09-07 → 2027-08-04</span></td><td>soporte.facturacion@farmatest.example · línea 24/7 555-0400</td></tr>
  <tr><td class="id">E3</td><td>CI-2025-003<br><span style="color:var(--faint)">Tiempos de respuesta</span><br><span class="badge b-ok" style="margin-top:4px">Vigente 2026-09-07 → 2027-08-04</span></td><td>Alta: 1 h y 8 h · Crítica: 15 min y 4 h</td></tr>
</tbody></table></div>'''
    verif = f'''<div class="card"><h3>Verificación de la respuesta</h3>
  <div class="chk"><span class="ic ok">{ico("check", 14, 2.8)}</span><div><b>Citas válidas</b><div class="d">E1, E2 y E3 existen y respaldan lo que se afirma</div></div></div>
  <div class="chk"><span class="ic ok">{ico("check", 14, 2.8)}</span><div><b>Cifras respaldadas</b><div class="d">Horas, correo, teléfono y número de ticket aparecen en la evidencia</div></div></div>
  <div class="chk"><span class="ic ok">{ico("check", 14, 2.8)}</span><div><b>Vigencia declarada</b><div class="d">La circular citada se muestra con sus fechas de vigencia</div></div></div>
  <div class="chk"><span class="ic ok">{ico("check", 14, 2.8)}</span><div><b>Sin datos de otro cliente</b><div class="d">La consulta no pertenece a un cliente: no se mezcló ninguno</div></div></div>
  <div class="chk"><span class="ic ok">{ico("check", 14, 2.8)}</span><div><b>Discrepancia expuesta</b><div class="d">Ticket Crítica frente a ANS Alta: se mostró, no se conciliaron</div></div></div></div>'''
    modelo = '''<div class="card"><h3>Modelo y corpus</h3><div class="kv" style="background:#fff;border:0;padding:0">
  <span>Proveedor</span><span>Gemini (nube)</span><span>Llamadas al modelo</span><span>2 (planificar y redactar)</span><span>Reparaciones del verificador</span><span>0</span>
  <span>Corpus</span><span>10 de 10 archivos (SHA-256)</span><span>Desplazamiento de fechas</span><span>+581 días (83 semanas)</span><span>Calendario de festivos</span><span>Colombia</span><span>Latencia total</span><span>6,4 s (ilustrativo)</span></div></div>'''
    datos = [("Proveedor", "Gemini (nube)"), ("Llamadas al modelo", "2 (planificar y redactar)"), ("Reparaciones del verificador", "0"),
             ("Latencia total", "6,4 s (ilustrativo)"), ("Corpus", "10 de 10 archivos (SHA-256)"), ("Desplazamiento de fechas", "+581 días (83 semanas)"),
             ("Calendario de festivos", "Colombia"), ("Fecha de referencia", "2026-12-02")]
    franja = ('<div class="card franja"><h3>Modelo y corpus</h3><div class="stats">' +
              "".join(f'<div class="stat"><div class="et">{k}</div><div class="v">{v}</div></div>' for k, v in datos) + "</div></div>")
    tabs = '<div class="tabs"><span class="on">Resumen</span><span>Plan</span><span>Evidencias</span><span>Verificación</span><span>Modelo y corpus</span></div>'
    centro = (barra_superior("Auditoría de la respuesta", f'<span class="badge b-info">{ico("ojo", 13)} Solo lectura</span>') + tabs +
              f'<div class="rejilla"><div class="col">{dag}</div><div class="col">{evid}{verif}</div>{franja}</div>')
    return pagina(app(barra_lateral("verificando"), centro))


def p_estados() -> str:
    def msg(rot, av, cuerpo, usuario=""):
        u = f'<div class="msg-user" style="align-self:flex-end;margin-bottom:10px;font-size:13.5px;padding:9px 14px">{usuario}</div>' if usuario else ""
        return f'<div><div class="rot">{rot}</div><div style="display:flex;flex-direction:column">{u}<div class="msg-agente"><div class="av">{nexo(av, 36)}</div><div class="card" style="padding:16px 18px">{cuerpo}</div></div></div></div>'
    a = msg("Aclaración", "duda",
            f'<p><b>¿De qué cliente necesitas el horario de recepción?</b> Cada cliente tiene reglas distintas y no quiero mezclarlas.</p>'
            f'<div class="opciones"><span class="opcion">Clínica San Rafael · CLI-001</span><span class="opcion">Aseguradora Vida Plena · CLI-002</span><span class="opcion">Hospital Universitario del Norte · CLI-003</span></div>'
            f'<p style="margin:10px 0 0;color:var(--muted);font-size:12.5px">Droguería La Esperanza (CLI-004) y Clínica Santa María del Lago (CLI-005) no tienen protocolo cargado.</p>',
            "¿Cuál es el horario de recepción?")
    b = msg("Sin circular vigente", "duda",
            f'<div class="hdr-card" style="margin-bottom:8px"><span class="badge b-gris">{ico("calendario", 13)} Fecha de referencia 2027-03-01</span></div>'
            f'<p><b>No hay una circular vigente que asigne ejecutivos de cuenta en esa fecha.</b> La CI-2025-010 venció el 2027-02-01 y no hay una posterior.</p>'
            f'<div class="fuentes" style="border:0;padding-top:0">{chip_f("E1", "CI-2025-010", "· Ejecutivos de cuenta")} <span class="badge b-gris">Venció 2027-02-01</span></div>',
            "¿Quién es el ejecutivo de cuenta de la Clínica Santa María del Lago?")
    c = msg("Sin información útil para esa pregunta", "reposo",
            f'<p><b>No tengo cargado el protocolo de la Droguería La Esperanza (CLI-004)</b>, así que no puedo darte su horario de recepción.</p>'
            f'<p style="margin-bottom:10px">Lo que sí tengo de este cliente: <b>4 productos en convenio</b> y su <b>ejecutivo de cuenta</b>.</p>'
            f'<div class="acciones" style="margin-top:0"><span class="btn peq">{ico("etiqueta", 14)} Ver precios de convenio</span><span class="btn peq">{ico("usuario", 14)} Ver ejecutivo de cuenta</span></div>',
            "¿Cuál es el horario de recepción de la Droguería La Esperanza?")
    d = msg("Fuera de alcance", "reposo",
            f'<p><b>Eso está fuera de lo que puedo consultar.</b> Puedo ayudarte con:</p>'
            f'<div class="opciones"><span class="badge b-teal">{ico("doc", 13)} Protocolos por cliente</span><span class="badge b-teal">{ico("campana", 13)} Circulares vigentes</span>'
            f'<span class="badge b-teal">{ico("etiqueta", 13)} Precios y convenios</span><span class="badge b-teal">{ico("actividad", 13)} Logs de servicios</span></div>',
            "¿Cuál es la capital de Francia?")
    return pagina(app(barra_lateral("duda"), barra_superior("Cuando falta información") + f'<div class="estados">{a}{b}{c}{d}</div>' + entrada()))


def p_sistema() -> str:
    colores = [("Navy 900", "#0b1f33", "Barra lateral, títulos"), ("Navy 800", "#10304f", "Mensaje del usuario"), ("Teal 700", "#0b7a70", "Acción principal"),
               ("Teal 500", "#14a89a", "Acentos del avatar"), ("Menta 100", "#d9f3ef", "Referencias [E#]"), ("Fondo", "#f3f6f9", "Fondo de la app"),
               ("Vigente", "#166534", "Fuente vigente, verificado"), ("Aviso", "#8a4b08", "Diferencia entre fuentes"), ("Error", "#991b1b", "Rechazo, peligro"),
               ("Información", "#1e40af", "Pasos de código"), ("Aprobación", "#5b21b6", "Humano en el ciclo"), ("Texto", "#0f2233", "Texto principal")]
    sw = "".join(f'<div class="c"><div class="col" style="background:{h}"></div><div class="info"><b>{n}</b><span class="r">{h}</span><br><span class="r">{u}</span></div></div>' for n, h, u in colores)
    filas = ""
    for desc, t, f in PARES:
        r = contraste(t, f)
        filas += (f'<tr><td style="padding:5px 10px 5px 0">{desc}</td><td style="padding:5px 10px"><span style="background:{f};color:{t};padding:3px 12px;border-radius:8px;font-weight:600">Aa Texto</span></td>'
                  f'<td style="padding:5px 10px;font-weight:700">{r}:1</td><td style="padding:5px 0"><span class="badge {"b-ok" if r >= 4.5 else "b-err"}">{"AA" if r >= 4.5 else "No cumple AA"}{" · AAA" if r >= 7 else ""}</span></td></tr>')
    av = "".join(f'<div class="c">{nexo(k, 78)}<b>{v[2]}</b><span>{v[3]}</span></div>' for k, v in ESTADOS.items())
    cuerpo = f'''<div class="hoja">
  <h2>Sistema de diseño · {NOMBRE}</h2>
  <div class="intro">Interfaz del agente conversacional de {EMPRESA}. Principios: <b>transparencia</b> (cada dato con su fuente y vigencia), <b>sobriedad clínica</b> (colores calmados, jerarquía clara), <b>confianza</b> (lo que no se sabe se dice) y <b>control humano</b> (nada se envía sin aprobación).</div>
  <h3>Paleta</h3><div class="sw">{sw}</div>
  <h3>Accesibilidad: contraste de color calculado (WCAG 2.1, mínimo AA = 4,5:1 para texto normal)</h3>
  <table style="border-collapse:collapse;font-size:13px">{filas}</table>
  <h3>Avatar · seis estados (el avatar es un nodo que conecta las cuatro fuentes)</h3><div class="estados-av">{av}</div>
  <h3>Componentes</h3>
  <div class="fila" style="margin-bottom:14px"><span class="btn primario">Acción principal</span><span class="btn">Secundaria</span><span class="btn peligro">Rechazar</span><span class="btn ghost">Discreta</span>
    <span class="badge b-ok">{ico("check", 13)} Vigente</span><span class="badge b-warn">Aviso</span><span class="badge b-err">Error</span><span class="badge b-info">Código</span><span class="badge b-violet">Aprobación</span><span class="badge b-gris">No vigente</span></div>
  <div class="fila" style="margin-bottom:14px">{chip_f("E1", "CI-2025-003", "· Canales de atención", "vigente")}{chip_f("E2", "Logs de aplicaciones", "· facturación")}<span class="ref" style="margin:0">E1</span><span class="sello">{ico("alerta", 15)} Envío simulado</span></div>
  <div class="callout warn" style="max-width:640px"><span class="ic">{ico("alerta", 20)}</span><div><b>Las fuentes no coinciden.</b> Se muestran ambas y no se concilian por cuenta propia.</div></div>
  <h3>Tipografía (Segoe UI, instalada en Windows; alternativa: Arial)</h3>
  <div class="tipo"><div class="l"><small>Título 30 / 700</small><span style="font-size:30px;font-weight:700">Hola, soy {NOMBRE}</span></div><div class="l"><small>Subtítulo 17 / 700</small><span style="font-size:17px;font-weight:700">Cómo lo resolví</span></div>
  <div class="l"><small>Texto 14,5 / 400</small><span style="font-size:14.5px">Facturación está caída desde las 17:10 y ya existe el ticket MA-2025-0412.</span></div><div class="l"><small>Etiqueta 12 / 700</small><span style="font-size:12px;font-weight:700;letter-spacing:1px;text-transform:uppercase;color:var(--faint)">Fuentes citadas</span></div>
  <div class="l"><small>Código 12,5 / Consolas</small><span style="font-family:Consolas,monospace;font-size:12.5px">circular_vigente("ans", 2026-12-02) → CI-2025-003</span></div></div>
  <h3>Nota sobre estas maquetas</h3><div class="intro" style="margin:0">Los datos de dominio (horas, correos, tickets, fechas y vigencias) son reales y están desplazados +581 días. Los tiempos de respuesta, las cantidades de llamadas y el nombre del agente son ilustrativos.</div>
</div>'''
    return pagina(cuerpo)


PAGINAS = {"00_sistema_de_diseno": (p_sistema, True), "01_inicio": (p_inicio, False), "02_respuesta_con_fuentes": (p_respuesta, False),
           "03_aprobacion_humana": (p_aprobacion, False), "04_auditoria": (p_auditoria, False), "05_estados_sin_informacion": (p_estados, False)}

if __name__ == "__main__":
    SALIDA.mkdir(parents=True, exist_ok=True)
    (AQUI / "avatar").mkdir(exist_ok=True)
    for estado in ESTADOS:
        (AQUI / "avatar" / f"{NOMBRE.lower()}_{estado}.svg").write_text(nexo(estado, 200), encoding="utf-8")
    print("contraste (texto/fondo):")
    for desc, t, f in PARES:
        r = contraste(t, f)
        print(f"  {r:>5}:1  {'OK ' if r >= 4.5 else 'FALLA'}  {desc}")
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge")
        for nombre, (fn, completa) in PAGINAS.items():
            html = fn()
            (AQUI / f"{nombre}.html").write_text(html, encoding="utf-8")
            pag = nav.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            pag.set_content(html)
            pag.wait_for_timeout(250)
            pag.screenshot(path=str(SALIDA / f"{nombre}.png"), full_page=completa)
            pag.close()
        nav.close()
    print("listo:", sorted(f.name for f in SALIDA.glob("*.png")))
