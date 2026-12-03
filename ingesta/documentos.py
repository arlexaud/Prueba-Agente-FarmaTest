"""Extracción y estructuración de protocolos y circulares.

Entrada: PDF (pypdf en modo `layout`, que conserva las columnas de las tablas) y TXT.
Salida: dict por documento con encabezado, secciones (texto, viñetas, pasos, tablas) SIN desplazar fechas.
El desplazamiento se aplica después, sobre la estructura completa (ver ejecutar.py), para poder leer las
fechas originales de las que salen las reglas de vigencia.

Todo falla de forma explícita: si el documento no se parece a lo esperado, se lanza ErrorIngesta.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader

from .comun import normalizar


class ErrorIngesta(Exception):
    pass


# --------------------------------------------------------------------------- utilidades
def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


_CLAVES_ENCABEZADO = {
    "numero": "numero", "fecha de emision": "fecha_emision", "fecha de entrada en vigor": "fecha_entrada_vigor",
    "vigente hasta": "vigente_hasta", "emitida por": "emitida_por", "dirigida a": "dirigida_a",
    "modifica": "modifica", "asunto": "asunto",
    "codigo del documento": "codigo", "cliente": "cliente", "version": "version",
    "fecha de vigencia": "fecha_vigencia", "reemplaza a": "reemplaza_a", "responsable": "responsable",
}


def _clave(etiqueta: str) -> str:
    k = _sin_tildes(normalizar(etiqueta).rstrip(":")).lower()
    if k not in _CLAVES_ENCABEZADO:
        raise ErrorIngesta(f"etiqueta de encabezado desconocida: {etiqueta!r}")
    return _CLAVES_ENCABEZADO[k]


# --------------------------------------------------------------------------- líneas de PDF
def lineas_pdf(ruta: Path) -> list[str]:
    """Líneas en modo `layout`, sin el pie de página («... Documento ficticio para prueba técnica | Página n»)."""
    lector = PdfReader(str(ruta))
    if lector.is_encrypted:
        raise ErrorIngesta(f"PDF cifrado: {ruta.name}")
    lineas: list[str] = []
    for pagina in lector.pages:
        for linea in (pagina.extract_text(extraction_mode="layout") or "").split("\n"):
            linea = unicodedata.normalize("NFC", linea.rstrip())
            if "Documento ficticio para prueba técnica" in linea:
                continue
            lineas.append(linea)
    if not any(l.strip() for l in lineas):
        raise ErrorIngesta(f"PDF sin texto extraíble: {ruta.name}")
    return lineas


_VINETA = re.compile(r"^ \x7f\s+(\S.*)$")
_PASO = re.compile(r"^ (\d{1,2}) {2}(\S.*)$")
_TITULO_NUM = re.compile(r"^ (\d{1,2})\. (\S.*)$")


def _celdas(linea: str) -> list[tuple[int, str]]:
    """Celdas de una línea de tabla: palabras separadas por <=2 espacios forman una celda."""
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: {1,2}\S+)*", linea)]


def _es_linea_tabla_nueva(linea: str) -> bool:
    return (len(linea) - len(linea.lstrip()) >= 3 and "\x7f" not in linea and len(_celdas(linea)) >= 2)


def _col(cols: list[int], offset: int) -> int:
    """Columna a la que pertenece una celda: la mayor columna cuyo inicio está a <=2 caracteres a la derecha."""
    idx = [i for i, c in enumerate(cols) if c <= offset + 2]
    if not idx:
        raise ErrorIngesta(f"celda fuera de columnas (offset {offset}, columnas {cols})")
    return idx[-1]


def _leer_tabla(lineas: list[str], i: int) -> tuple[dict, int]:
    """Lee una tabla que empieza en lineas[i]. Devuelve ({columnas, filas}, índice de la primera línea no tabla)."""
    cabecera = _celdas(lineas[i])
    cols = [o for o, _ in cabecera]
    n = len(cols)
    encabezado = [t for _, t in cabecera]
    filas: list[list[str]] = []
    j = i + 1
    ultimo_no_vacio = j
    while j < len(lineas):
        linea = lineas[j]
        if not linea.strip():
            j += 1
            continue
        sangria = len(linea) - len(linea.lstrip())
        if sangria < 3 or "\x7f" in linea:
            break
        celdas = _celdas(linea)
        asignadas = [_col(cols, o) for o, _ in celdas]
        if asignadas == list(range(n)):
            filas.append([t for _, t in celdas])
        else:  # continuación de una celda partida en varias líneas
            if len(set(asignadas)) != len(asignadas):
                raise ErrorIngesta(f"continuación ambigua en tabla: {linea!r}")
            destino = filas[-1] if filas else encabezado
            for (_, t), c in zip(celdas, asignadas):
                destino[c] = f"{destino[c]} {t}"
        j += 1
        ultimo_no_vacio = j
    if not filas:
        raise ErrorIngesta(f"tabla sin filas cerca de {lineas[i]!r}")
    columnas = [normalizar(c) for c in encabezado]
    filas_dic = [{c: normalizar(v) for c, v in zip(columnas, fila)} for fila in filas]
    return {"columnas": columnas, "filas": filas_dic}, ultimo_no_vacio


# --------------------------------------------------------------------------- secciones
def _nueva_seccion(sid: str, numero: int | None, titulo: str) -> dict:
    return {"id": sid, "numero": numero, "titulo": normalizar(titulo), "_bloques": []}


def _cerrar_parrafo(sec: dict, buffer: list[str]) -> None:
    if buffer:
        sec["_bloques"].append(("p", normalizar(" ".join(buffer))))
        buffer.clear()


def _finalizar_seccion(sec: dict) -> dict:
    """Convierte los bloques en texto legible + listas estructuradas."""
    partes, vinetas, pasos, tablas = [], [], [], []
    for b in sec.pop("_bloques"):
        if b[0] == "p":
            partes.append(b[1])
        elif b[0] == "v":
            vinetas.append(b[1])
            partes.append(f"- {b[1]}")
        elif b[0] == "n":
            pasos.append({"numero": b[1], "texto": b[2]})
            partes.append(f"{b[1]}. {b[2]}")
        else:
            tabla = b[1]
            tablas.append(tabla)
            for fila in tabla["filas"]:
                valores = list(fila.items())
                if len(valores) == 2:
                    partes.append(f"{valores[0][1]}: {valores[1][1]}")
                else:
                    partes.append(" | ".join(f"{k}: {v}" for k, v in valores))
    sec.update({"texto": "\n".join(partes), "vinetas": vinetas, "pasos": pasos, "tablas": tablas})
    return sec


def _secciones_pdf(lineas: list[str], titulos_sin_numero: dict[str, str]) -> list[dict]:
    por_titulo = {v: k for k, v in titulos_sin_numero.items()}
    secciones: list[dict] = []
    actual: dict | None = None
    parrafo: list[str] = []
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        if not linea.strip():
            if actual is not None:
                _cerrar_parrafo(actual, parrafo)
            i += 1
            continue
        sangria = len(linea) - len(linea.lstrip())
        texto = linea.strip()
        m = _TITULO_NUM.match(linea)
        if m or (sangria <= 1 and texto in por_titulo):
            if actual is not None:
                _cerrar_parrafo(actual, parrafo)
                secciones.append(_finalizar_seccion(actual))
            if m:
                actual = _nueva_seccion(f"s{int(m[1])}", int(m[1]), m[2])
            else:
                actual = _nueva_seccion(por_titulo[texto], None, texto)
            i += 1
            continue
        if actual is None:
            raise ErrorIngesta(f"texto antes del primer encabezado de sección: {linea!r}")
        if _es_linea_tabla_nueva(linea):
            _cerrar_parrafo(actual, parrafo)
            tabla, i = _leer_tabla(lineas, i)
            actual["_bloques"].append(("t", tabla))
            continue
        mv, mp = _VINETA.match(linea), _PASO.match(linea)
        if mv or mp:
            _cerrar_parrafo(actual, parrafo)
            if mv:
                actual["_bloques"].append(("v", normalizar(mv[1])))
            else:
                actual["_bloques"].append(("n", int(mp[1]), normalizar(mp[2])))
            i += 1
            continue
        if sangria >= 3 and actual["_bloques"] and not parrafo and actual["_bloques"][-1][0] in ("v", "n"):
            # continuación de una viñeta o de un paso partido en dos líneas
            ult = actual["_bloques"].pop()
            if ult[0] == "v":
                actual["_bloques"].append(("v", normalizar(f"{ult[1]} {texto}")))
            else:
                actual["_bloques"].append(("n", ult[1], normalizar(f"{ult[2]} {texto}")))
            i += 1
            continue
        parrafo.append(texto)
        i += 1
    if actual is not None:
        _cerrar_parrafo(actual, parrafo)
        secciones.append(_finalizar_seccion(actual))
    return secciones


def _encabezado_pdf(lineas: list[str]) -> tuple[str, dict, int]:
    """Título y tabla Campo/Valor. Devuelve (título, campos, índice de la primera línea tras la tabla)."""
    for idx, l in enumerate(lineas):
        celdas = _celdas(l)
        if len(celdas) == 2 and [c[1] for c in celdas] == ["Campo", "Valor"]:
            break
    else:
        raise ErrorIngesta("no se encontró la tabla de encabezado «Campo / Valor»")
    titulo = normalizar(" ".join(x.strip() for x in lineas[:idx] if x.strip() and x.strip() != "FarmaTest S.A."))
    tabla, fin = _leer_tabla(lineas, idx)
    campos = {}
    for fila in tabla["filas"]:
        etiqueta, valor = fila["Campo"], fila["Valor"]
        campos[_clave(etiqueta)] = valor
    return titulo, campos, fin


def estructurar_pdf(ruta: Path, titulos_sin_numero: dict[str, str]) -> dict:
    lineas = lineas_pdf(ruta)
    titulo, campos, fin = _encabezado_pdf(lineas)
    secciones = _secciones_pdf(lineas[fin:], titulos_sin_numero)
    return {"archivo": ruta.name, "formato": "pdf", "titulo": titulo, "encabezado": campos, "secciones": secciones}


# --------------------------------------------------------------------------- TXT (CI-2025-010 y CI-2025-012)
def estructurar_txt(ruta: Path) -> dict:
    lineas = [unicodedata.normalize("NFC", l.rstrip()) for l in ruta.read_text(encoding="utf-8-sig").splitlines()]
    separadores = [i for i, l in enumerate(lineas) if re.fullmatch(r"=+", l)]
    if len(separadores) < 2:
        raise ErrorIngesta(f"{ruta.name}: se esperaban dos líneas «=====» que delimitan el encabezado")
    ini, fin = separadores[0], separadores[1]
    titulo = normalizar(" ".join(l for l in lineas[:ini] if l.strip()))
    campos: dict[str, str] = {}
    ultima = None
    for l in lineas[ini + 1:fin]:
        if not l.strip():
            continue
        m = re.match(r"^([^\s:][^:]*):\s+(\S.*)$", l)
        if m and not l.startswith(" "):
            ultima = _clave(m[1])
            campos[ultima] = normalizar(m[2])
        elif l.startswith(" ") and ultima:
            campos[ultima] = normalizar(f"{campos[ultima]} {l.strip()}")
        else:
            raise ErrorIngesta(f"{ruta.name}: línea de encabezado no reconocida: {l!r}")
    cuerpo = lineas[fin + 1:]
    firmante = None
    for k, l in enumerate(cuerpo):
        if l.startswith("Firmado,"):
            firmante = normalizar(" ".join(x for x in cuerpo[k + 1:] if x.strip()))
            cuerpo = cuerpo[:k]
            break
    secciones: list[dict] = []
    if "asunto" in campos:
        s = _nueva_seccion("asunto", None, "Asunto")
        s["_bloques"].append(("p", campos["asunto"]))
        secciones.append(_finalizar_seccion(s))
    actual = None
    parrafo: list[str] = []
    i = 0
    while i < len(cuerpo):
        l = cuerpo[i]
        if not l.strip():
            if actual:
                _cerrar_parrafo(actual, parrafo)
            i += 1
            continue
        m = re.match(r"^(\d{1,2})\. (\S.*)$", l)
        if m:
            if actual:
                _cerrar_parrafo(actual, parrafo)
                secciones.append(_finalizar_seccion(actual))
            actual = _nueva_seccion(f"s{int(m[1])}", int(m[1]), m[2])
            i += 1
            continue
        if actual is None:
            raise ErrorIngesta(f"{ruta.name}: texto antes del primer encabezado: {l!r}")
        if " | " in l:  # tabla separada por barras
            _cerrar_parrafo(actual, parrafo)
            filas = []
            while i < len(cuerpo) and " | " in cuerpo[i]:
                filas.append([normalizar(c) for c in cuerpo[i].split("|")])
                i += 1
            cols = filas[0]
            if any(len(f) != len(cols) for f in filas):
                raise ErrorIngesta(f"{ruta.name}: tabla con filas de distinto ancho")
            actual["_bloques"].append(("t", {"columnas": cols, "filas": [dict(zip(cols, f)) for f in filas[1:]]}))
            continue
        if l.startswith("- "):
            _cerrar_parrafo(actual, parrafo)
            texto = l[2:].strip()
            i += 1
            while i < len(cuerpo) and cuerpo[i].startswith("  ") and cuerpo[i].strip():
                texto += " " + cuerpo[i].strip()
                i += 1
            actual["_bloques"].append(("v", normalizar(texto)))
            continue
        parrafo.append(l.strip())
        i += 1
    if actual:
        _cerrar_parrafo(actual, parrafo)
        secciones.append(_finalizar_seccion(actual))
    doc = {"archivo": ruta.name, "formato": "txt", "titulo": titulo, "encabezado": campos, "secciones": secciones}
    if firmante:
        doc["firmante"] = firmante
    return doc


# --------------------------------------------------------------------------- validaciones por tipo
SECCIONES_PROTOCOLO = {  # número -> patrón del título (canónico = número; los títulos varían por cliente)
    1: ("objetivo", r"^Objetivo$"),
    2: ("alcance", r"^Alcance$"),
    3: ("condiciones_entrega", r"^(Ventanas y punto de recepción|Condiciones de servicio)$"),
    4: ("documentacion", r"^Documentación requerida"),
    5: ("procedimiento", r"^Procedimiento de "),
    6: ("requisitos_tecnicos", r"^Requisitos técnicos del producto$"),
    7: ("devoluciones", r"^Devoluciones y novedades$"),
    8: ("penalidades", r"^(Indicadores y )?[Pp]enalidades$"),
    9: ("contactos", r"^Contactos del cliente$"),
}


def validar_protocolo(doc: dict, codigo_esperado: str, cliente_esperado: str) -> dict:
    enc = doc["encabezado"]
    if enc.get("codigo") != codigo_esperado:
        raise ErrorIngesta(f"{doc['archivo']}: código {enc.get('codigo')!r} != {codigo_esperado!r}")
    m = re.fullmatch(r"(.+?) \((CLI-\d{3})\) - ID tributario (TX-\d+)", enc.get("cliente", ""))
    if not m:
        raise ErrorIngesta(f"{doc['archivo']}: no se pudo leer el cliente: {enc.get('cliente')!r}")
    if m[2] != cliente_esperado:
        raise ErrorIngesta(f"{doc['archivo']}: cliente {m[2]} != {cliente_esperado} del nombre de archivo")
    numeros = [s["numero"] for s in doc["secciones"]]
    if numeros != list(range(1, 10)):
        raise ErrorIngesta(f"{doc['archivo']}: secciones {numeros}, se esperaban 1..9")
    for s in doc["secciones"]:
        canonico, patron = SECCIONES_PROTOCOLO[s["numero"]]
        if not re.search(patron, s["titulo"]):
            raise ErrorIngesta(f"{doc['archivo']}: título de la sección {s['numero']} inesperado: {s['titulo']!r}")
        s["id"] = canonico
        if not s["texto"].strip():
            raise ErrorIngesta(f"{doc['archivo']}: sección {s['numero']} vacía")
    doc.update({"codigo": codigo_esperado, "cliente_id": m[2], "cliente_nombre": normalizar(m[1]), "id_tributario": m[3]})
    return doc


def validar_circular(doc: dict, codigo_esperado: str, titulos_sin_numero: dict[str, str]) -> dict:
    enc = doc["encabezado"]
    if enc.get("numero") != codigo_esperado:
        raise ErrorIngesta(f"{doc['archivo']}: número {enc.get('numero')!r} != {codigo_esperado!r}")
    esperados = set(titulos_sin_numero) - {"asunto"} if doc["formato"] == "txt" else set(titulos_sin_numero)
    ids = [s["id"] for s in doc["secciones"]]
    if len(ids) != len(set(ids)):
        raise ErrorIngesta(f"{doc['archivo']}: secciones repetidas {ids}")
    faltan = {x for x in esperados if x not in ids}
    if faltan:
        raise ErrorIngesta(f"{doc['archivo']}: faltan secciones sin número {sorted(faltan)}")
    numeradas = [s["numero"] for s in doc["secciones"] if s["numero"] is not None]
    if numeradas != list(range(1, len(numeradas) + 1)):
        raise ErrorIngesta(f"{doc['archivo']}: numeración no consecutiva {numeradas}")
    for s in doc["secciones"]:
        if not s["texto"].strip():
            raise ErrorIngesta(f"{doc['archivo']}: sección {s['id']} vacía")
    doc["codigo"] = codigo_esperado
    return doc
