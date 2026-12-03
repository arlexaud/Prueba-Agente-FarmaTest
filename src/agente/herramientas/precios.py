"""Herramientas de precios y convenios."""
from __future__ import annotations

import re

from ..conocimiento.clientes import norm
from ..modelos import ResultadoHerramienta
from .base import Contexto, cop, evidencia, herramienta, pct

ARCHIVO = "precios_clientes.csv"
_RUIDO = {"de", "del", "la", "el", "los", "las", "para", "precio", "convenio", "pactado", "x", "mg", "ml", "ui", "por", "un", "una"}


def catalogo_productos(ctx: Contexto) -> dict[str, dict]:
    cat: dict[str, dict] = {}
    for r in ctx.corpus.precios:
        cat.setdefault(r["codigo_producto"], {"codigo": r["codigo_producto"], "nombre": r["nombre_producto"],
                                              "normal": r["precio_normal_cop"]})
    return cat


def resolver_producto(ctx: Contexto, texto: str) -> list[dict]:
    """Productos del catálogo que coinciden con el texto (código o todas las palabras significativas)."""
    cat = catalogo_productos(ctx)
    m = re.search(r"\bmed-\d{4}\b", texto, re.IGNORECASE)
    if m:
        return [cat[m.group(0).upper()]] if m.group(0).upper() in cat else []
    palabras = [w for w in re.findall(r"[a-z0-9]+", norm(texto)) if w not in _RUIDO]
    if not palabras:
        return []
    return [p for p in cat.values() if all(w in norm(p["nombre"]) for w in palabras)]


def _fila(ctx: Contexto, cliente_id: str, codigo: str) -> tuple[dict, int] | None:
    for i, r in enumerate(ctx.corpus.precios):
        if r["codigo_cliente"] == cliente_id and r["codigo_producto"] == codigo:
            return r, i + 2
    return None


def _texto_precio(nombre_cliente: str, p: dict, convenio: int) -> tuple[str, dict]:
    dif = p["normal"] - convenio
    porc = round(100 * dif / p["normal"], 2)
    texto = (f"{p['nombre']} ({p['codigo']}) para {nombre_cliente}: precio estándar {cop(p['normal'])} COP; "
             f"precio de convenio {cop(convenio)} COP; diferencia {cop(dif)} COP ({pct(porc)} menos que el estándar).")
    return texto, {"producto": p["codigo"], "precio_normal_cop": p["normal"], "precio_convenio_cop": convenio,
                   "diferencia_cop": dif, "descuento_pct": porc}


@herramienta(
    "precio_consultar", "precios",
    "Precio estándar y precio de convenio de UN producto para UN cliente, con la diferencia en COP y en %. "
    "El producto se indica por nombre o código (MED-0001).",
    {"cliente_id": {"tipo": "cliente", "requerido": True, "descripcion": "cliente consultado"},
     "producto": {"tipo": "texto", "requerido": True, "descripcion": "nombre o código del producto"}})
def precio_consultar(ctx: Contexto, cliente_id: str, producto: str) -> ResultadoHerramienta:
    nombre = ctx.clientes.nombre(cliente_id)
    cands = resolver_producto(ctx, producto)
    if not cands:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No encuentro el producto «{producto}» en el catálogo de precios.")
    if len(cands) > 1:
        return ResultadoHerramienta(estado="aclaracion", mensaje=f"«{producto}» coincide con varios productos: ¿cuál necesitas?",
                                    opciones=[f"{c['nombre']} ({c['codigo']})" for c in cands])
    p = cands[0]
    hallado = _fila(ctx, cliente_id, p["codigo"])
    if hallado is None:
        ev = evidencia("precio", f"Precio estándar de {p['nombre']}",
                       f"{p['nombre']} ({p['codigo']}): precio estándar {cop(p['normal'])} COP.", ARCHIVO,
                       f"producto {p['codigo']}", datos={"producto": p["codigo"], "precio_normal_cop": p["normal"]})
        return ResultadoHerramienta(
            estado="sin_informacion", evidencias=[ev], datos={"tiene_convenio": False},
            mensaje=f"No hay un convenio registrado de {nombre} ({cliente_id}) para {p['nombre']} ({p['codigo']}).")
    fila, linea = hallado
    texto, datos = _texto_precio(nombre, p, fila["precio_convenio_cop"])
    ev = evidencia("precio", f"Convenio de {nombre}: {p['nombre']}", texto, ARCHIVO, f"línea {linea}",
                   cliente_id=cliente_id, datos=datos)
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"tiene_convenio": True, **datos})


@herramienta(
    "precio_listar", "precios",
    "Lista todos los productos con convenio de UN cliente con su precio estándar y de convenio.",
    {"cliente_id": {"tipo": "cliente", "requerido": True, "descripcion": "cliente consultado"}})
def precio_listar(ctx: Contexto, cliente_id: str) -> ResultadoHerramienta:
    nombre = ctx.clientes.nombre(cliente_id)
    cat = catalogo_productos(ctx)
    filas = [(r, i + 2) for i, r in enumerate(ctx.corpus.precios) if r["codigo_cliente"] == cliente_id]
    if not filas:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"{nombre} ({cliente_id}) no tiene productos en convenio.")
    lineas, datos = [], []
    for r, _ in filas:
        t, d = _texto_precio(nombre, cat[r["codigo_producto"]], r["precio_convenio_cop"])
        lineas.append(t)
        datos.append(d)
    ev = evidencia("precio", f"Convenio de {nombre} ({len(filas)} productos)", "\n".join(lineas), ARCHIVO,
                   f"líneas {filas[0][1]}–{filas[-1][1]}", cliente_id=cliente_id, datos={"productos": datos})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"n_productos": len(filas)})
