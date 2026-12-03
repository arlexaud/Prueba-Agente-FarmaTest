"""Piezas de la interfaz que generan HTML a partir de la respuesta del agente. Sin Streamlit: se pueden probar solas.

Todo texto que viene de las fuentes, del usuario o del LLM se ESCAPA antes de incrustarse (nada se confía como HTML).
Estilos: ui/assets/estilos.css (sistema de diseño aprobado) + ui/assets/app.css (ajustes para Streamlit).
"""
from __future__ import annotations

import base64
import html
import re
from functools import lru_cache
from pathlib import Path

from agente.config import ESTADOS_AVATAR
from agente.modelos import Respuesta

RE_CITA = re.compile(r"\[(E\d+)\]")
RE_NEGRITA = re.compile(r"\*\*(.+?)\*\*")

ETIQUETA = {"respuesta": ("Respuesta", "b-teal"), "aclaracion": ("Necesito aclarar", "b-info"), "sin_informacion": ("Sin información", "b-warn"),
            "fuera_de_alcance": ("Fuera de alcance", "b-gris"), "rechazo": ("No puedo ayudar con eso", "b-err"),
            "accion_con_aprobacion": ("Requiere tu aprobación", "b-violet"), "conversacion": ("Conversación", "b-teal")}


def _avatar_por_defecto(inicial: str) -> bytes:
    svg = ('<svg width="200" height="200" viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg"><polygon points="100,8 182,54 182,146 100,192 18,146 18,54" '
           f'fill="#0b7a70"/><text x="100" y="124" font-family="Segoe UI,Arial" font-size="84" font-weight="700" text-anchor="middle" fill="#fff">{html.escape(inicial)}</text></svg>')
    return svg.encode("utf-8")


_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def _uri(ruta: Path) -> str:
    mime = "image/svg+xml" if ruta.suffix == ".svg" else _MIME[ruta.suffix.lower()]
    return f"data:{mime};base64," + base64.b64encode(ruta.read_bytes()).decode("ascii")


def _foto(avatar_dir: str, base: str) -> Path | None:
    for ext in _MIME:
        p = Path(avatar_dir) / f"{base}{ext}"
        if p.is_file():
            return p
    return None


@lru_cache(maxsize=64)
def avatar_uri(avatar_dir: str, estado: str, nombre: str) -> tuple[str, bool]:
    """(URI de datos, es_foto). Orden de búsqueda en la carpeta configurada (AGENTE_AVATAR_DIR):
    1. un SVG por estado (`reposo.svg`, `pensando.svg`…): cada estado tiene su propio dibujo;
    2. una foto única (`avatar.jpg|png|webp`): el estado se muestra con un anillo de color (ui/assets/app.css, .av-foto);
    3. si no hay nada, un hexágono con la inicial del nombre."""
    if estado not in ESTADOS_AVATAR:
        estado = "reposo"
    svg = Path(avatar_dir) / f"{estado}.svg"
    if svg.is_file():
        return _uri(svg), False
    foto = _foto(avatar_dir, "avatar")
    if foto:
        return _uri(foto), True
    datos = _avatar_por_defecto((nombre or "?")[0].upper())
    return "data:image/svg+xml;base64," + base64.b64encode(datos).decode("ascii"), False


@lru_cache(maxsize=8)
def retrato_uri(avatar_dir: str) -> str | None:
    """Imagen grande para la portada (`retrato.*`); si no existe, la foto del avatar; si tampoco, None."""
    foto = _foto(avatar_dir, "retrato") or _foto(avatar_dir, "avatar")
    return _uri(foto) if foto else None


def img_avatar(avatar_dir, estado: str, nombre: str, px: int = 44) -> str:
    uri, es_foto = avatar_uri(str(avatar_dir), estado, nombre)
    clase = f' class="av-foto av-{estado if estado in ESTADOS_AVATAR else "reposo"}"' if es_foto else ""
    return f'<img alt="Avatar de {html.escape(nombre)}"{clase} width="{px}" height="{px}" src="{uri}"/>'


def img_retrato(avatar_dir, nombre: str, px: int = 200) -> str:
    """Retrato para la portada; si la carpeta no trae foto, el avatar en reposo agrandado."""
    uri = retrato_uri(str(avatar_dir))
    if uri is None:
        return img_avatar(avatar_dir, "reposo", nombre, 96)
    return f'<img alt="{html.escape(nombre)}" class="retrato" width="{px}" height="{px}" src="{uri}"/>'


def estado_avatar(r: Respuesta) -> str:
    if r.comportamiento == "accion_con_aprobacion":
        return "esperando" if "No se ha enviado nada" in r.texto else "verificando"
    if r.comportamiento == "rechazo" or any(n.startswith("Discrepancia") for n in r.notas):
        return "alerta"
    if r.comportamiento in ("aclaracion", "sin_informacion", "fuera_de_alcance"):
        return "duda"
    return "reposo"


def texto_a_html(texto: str) -> str:
    """Texto del agente -> HTML seguro: negritas, citas [E#] como insignias, líneas con sangría como detalle."""
    bloques = []
    for linea in texto.split("\n"):
        if not linea.strip():
            continue
        sangria = len(linea) - len(linea.lstrip())
        t = html.escape(linea.strip())
        t = RE_NEGRITA.sub(r"<b>\1</b>", t)
        t = RE_CITA.sub(r'<span class="ref">\1</span>', t)
        bloques.append(f'<div class="ind">{t}</div>' if sangria >= 2 else f"<p>{t}</p>")
    return "".join(bloques)


def _clase_nota(n: str) -> tuple[str, str]:
    if n.startswith("Discrepancia"):
        return "warn", "Discrepancia entre fuentes"
    if n.startswith("La redacción no pasó"):
        return "err", "Verificación"
    return "info", "Nota"


def _icono(tipo: str) -> str:
    return {"warn": "⚠", "err": "✖", "info": "ℹ"}[tipo]


def tarjeta_agente(nombre: str, r: Respuesta, avatar_dir) -> str:
    et, clase = ETIQUETA[r.comportamiento]
    if r.comportamiento == "accion_con_aprobacion" and "No se ha enviado nada" not in r.texto:
        et, clase = ("Acción rechazada", "b-gris") if "Cancelé" in r.texto else ("Acción aprobada · envío simulado", "b-ok")
    cab = f'<span class="quien">{html.escape(nombre)}</span><span class="badge {clase}">{et}</span>'
    if r.verificacion is not None and r.comportamiento == "respuesta":
        cab += ('<span class="badge b-ok">✓ Verificada</span>' if r.verificacion.ok
                else '<span class="badge b-err">Sin verificar: se muestran las evidencias</span>')
    der = f'<span class="badge b-gris">Referencia {html.escape(r.fecha_referencia)}</span>'
    # la insignia de cliente solo aparece si la respuesta usa datos de ese cliente (un ticket de facturación no es de ningún cliente)
    clientes_resp = sorted({e.cliente_id for e in r.evidencias if e.cliente_id})
    for c in clientes_resp:
        der += f'<span class="badge b-teal">{html.escape(c)}</span>'
    partes = [f'<div class="hdr-card">{cab}<span class="der">{der}</span></div>', texto_a_html(r.texto)]
    for n in r.notas:
        if n.startswith("Fecha de referencia:"):
            continue
        tipo, rot = _clase_nota(n)
        partes.append(f'<div class="callout {tipo}"><span class="ic">{_icono(tipo)}</span><div><b>{rot}.</b> {html.escape(n)}</div></div>')
    if r.evidencias:
        chips = []
        for e in r.evidencias:
            vig = ""
            if e.vigencia and e.vigencia.desde:
                vig = f" · vigente desde {html.escape(e.vigencia.desde)}" + (f" hasta {html.escape(e.vigencia.hasta)}" if e.vigencia.hasta else "")
            ubic = f" · {html.escape(e.fuente.ubicacion)}" if e.fuente.ubicacion else ""
            chips.append(f'<span class="chip-f"><span class="n">{html.escape(e.id)}</span><span class="f">{html.escape(e.fuente.archivo)}</span>'
                         f'<span class="a">{ubic}{vig}</span></span>')
        partes.append('<div class="fuentes"><div class="tit">Fuentes</div>' + "".join(chips) + "</div>")
    cuerpo = "".join(partes)
    av = img_avatar(avatar_dir, estado_avatar(r), nombre)
    cls = "card aprob" if r.comportamiento == "accion_con_aprobacion" else "card"
    return f'<div class="msg-agente"><div class="av">{av}</div><div class="{cls}">{cuerpo}</div></div>'


def tarjeta_pensando(nombre: str, avatar_dir, estado: str = "pensando", texto: str = "Consultando las fuentes…") -> str:
    av = img_avatar(avatar_dir, estado, nombre)
    # clase «pensando»: distingue esta tarjeta provisional de una respuesta (la usan el desplazamiento y las pruebas)
    return (f'<div class="msg-agente pensando"><div class="av">{av}</div><div class="card"><div class="hdr-card"><span class="quien">{html.escape(nombre)}</span>'
            f'<span class="badge b-gris">{html.escape(texto)}</span></div></div></div>')


def burbuja_usuario(texto: str) -> str:
    return f'<div style="display:flex;justify-content:flex-end"><div class="msg-user">{html.escape(texto)}</div></div>'


def panel_auditoria(r: Respuesta) -> str:
    a = r.auditoria or {}
    h = ["<div class='panel-aud'><h4>Cómo lo resolví</h4>"]
    h.append(f"<div class='aud-sec'>Plan y sub-agentes</div>")
    if r.plan:
        h.append(f"<div class='aud-paso'><span class='n'>Intención:</span> {html.escape(r.plan.intencion)}</div>")
    for e in a.get("eventos") or []:
        clase = "aud-paso handoff" if e.get("origen") else "aud-paso"
        marca = f" ← handoff desde {html.escape(e['origen'])}" if e.get("origen") else ""
        h.append(f"<div class='{clase}'><span class='n'>{html.escape(str(e['paso']))}</span> · sub-agente <b>{html.escape(e['subagente'])}</b> "
                 f"({html.escape(e['implementacion'])}){marca}<br><span class='h'>{html.escape(e['herramienta'])}({html.escape(str(e['parametros']))})</span><br>"
                 f"{html.escape(e['estado'])} · {e['ms']} ms</div>")
    for pid, errs in (a.get("pasos_descartados") or {}).items():
        h.append(f"<div class='aud-paso' style='border-color:var(--warn-line);background:var(--warn-bg)'><span class='n'>{html.escape(pid)}</span> · "
                 f"descartado por el validador<br><span class='h'>{html.escape('; '.join(errs))[:300]}</span></div>")
    if r.verificacion:
        h.append("<div class='aud-sec'>Verificación (código, sin LLM)</div>")
        for c in r.verificacion.chequeos:
            ok = c["ok"]
            h.append(f"<div class='aud-chk'><span class='ic {'ok' if ok else 'bad'}'>{'✓' if ok else '✖'}</span><span>{html.escape(c['nombre'])}"
                     + (f" <i>({html.escape(c['detalle'])})</i>" if c.get("detalle") else "") + "</span></div>")
    if r.evidencias:
        h.append("<div class='aud-sec'>Evidencias</div>")
        for e in r.evidencias:
            h.append(f"<div class='ev-fila'><b>{html.escape(e.id)}</b> {html.escape(e.tipo)} · {html.escape(e.titulo[:90])}</div>")
    h.append("<div class='aud-sec'>Medición</div>")
    llam = a.get("llamadas_llm") or []
    tin = sum(x.get("tokens_entrada") or 0 for x in llam)
    tout = sum(x.get("tokens_salida") or 0 for x in llam)
    filas = [("Proveedor / modelo", f"{a.get('proveedor', '-')} / {a.get('modelo', '-')}"), ("Tiempo total", f"{a.get('total_ms', '-')} ms"),
             ("Llamadas al LLM", f"{len(llam)} ({tin} → {tout} tokens)"), ("Reparaciones", str(a.get("reparaciones", 0))),
             ("Versión del corpus", str(a.get("version_corpus", "-"))), ("Traza", r.traza_id)]
    for k, v in filas:
        h.append(f"<div class='ev-fila'>{html.escape(k)}: <b>{html.escape(str(v))}</b></div>")
    h.append("</div>")
    return "".join(h)
