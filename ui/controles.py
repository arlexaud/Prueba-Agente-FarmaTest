"""Envoltura Python del componente propio `componentes/controles/index.html` (ver el motivo en ese archivo).

Cada envío trae un id único; Streamlit conserva el último valor entre ejecuciones, así que quien llama descarta los ids
ya procesados (`nuevo`)."""
from __future__ import annotations

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

_componente = components.declare_component("controles_faro", path=str(Path(__file__).resolve().parent / "componentes" / "controles"))


def nuevo(valor: dict | None, clave: str) -> dict | None:
    """Devuelve el valor solo la primera vez que se ve su id."""
    if not valor or not isinstance(valor, dict) or "id" not in valor:
        return None
    vistos = st.session_state.setdefault("_ids_vistos", set())
    if valor["id"] in vistos:
        return None
    vistos.add(valor["id"])
    return valor


def chat(*, placeholder: str, nota: str, maximo: int, disabled: bool, mensajes_usuario: int = 0, key: str = "c_chat") -> dict | None:
    """`mensajes_usuario`: cuántas preguntas hay en la conversación; cuando aumenta, la página baja hasta la última."""
    return nuevo(_componente(modo="chat", placeholder=placeholder, nota=nota, maximo=maximo, disabled=disabled,
                             mensajes_usuario=mensajes_usuario, key=key, default=None), key)


def fecha(*, valor: str, ayuda: str, key: str = "c_fecha") -> dict | None:
    return nuevo(_componente(modo="fecha", valor=valor, ayuda=ayuda, key=key, default=None), key)


def ticket(*, titulo: str, para: str, cuerpo: str, key: str) -> dict | None:
    return nuevo(_componente(modo="ticket", titulo=titulo, para=para, cuerpo=cuerpo, key=key, default=None), key)
