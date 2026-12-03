"""Ingesta de los dos CSV (precios y logs) y construcción del registro de clientes."""
from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path

from .comun import RegistroDesplazamiento, desplazar_date
from .documentos import ErrorIngesta

COLUMNAS_PRECIOS = ["codigo_cliente", "nombre_cliente", "codigo_producto", "nombre_producto",
                    "precio_normal_cop", "precio_convenio_cop"]
COLUMNAS_LOGS = ["id_log", "fecha_hora", "servicio", "nivel", "tipo_evento", "operacion", "usuario",
                 "codigo_respuesta", "latencia_ms", "mensaje"]


def _leer(ruta: Path, columnas: list[str]) -> list[dict]:
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        if lector.fieldnames != columnas:
            raise ErrorIngesta(f"{ruta.name}: columnas {lector.fieldnames} != {columnas}")
        filas = list(lector)
    for n, fila in enumerate(filas, 2):
        if None in fila or any(v is None for v in fila.values()):
            raise ErrorIngesta(f"{ruta.name} línea {n}: número de campos distinto del encabezado")
    return filas


def _escribir(ruta: Path, columnas: list[str], filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def ingerir_precios(origen: Path, destino: Path) -> dict:
    filas = _leer(origen, COLUMNAS_PRECIOS)
    claves, normal_por_producto, nombre_producto = set(), {}, {}
    advertencias = []
    for n, f in enumerate(filas, 2):
        for campo in ("precio_normal_cop", "precio_convenio_cop"):
            if not re.fullmatch(r"\d+", f[campo]) or int(f[campo]) <= 0:
                raise ErrorIngesta(f"{origen.name} línea {n}: {campo} inválido: {f[campo]!r}")
        if not re.fullmatch(r"CLI-\d{3}", f["codigo_cliente"]) or not re.fullmatch(r"MED-\d{4}", f["codigo_producto"]):
            raise ErrorIngesta(f"{origen.name} línea {n}: código con formato inesperado")
        clave = (f["codigo_cliente"], f["codigo_producto"])
        if clave in claves:
            raise ErrorIngesta(f"{origen.name} línea {n}: convenio duplicado {clave}")
        claves.add(clave)
        prev = normal_por_producto.setdefault(f["codigo_producto"], f["precio_normal_cop"])
        if prev != f["precio_normal_cop"]:
            raise ErrorIngesta(f"{origen.name} línea {n}: precio normal distinto para {f['codigo_producto']}")
        if nombre_producto.setdefault(f["codigo_producto"], f["nombre_producto"]) != f["nombre_producto"]:
            raise ErrorIngesta(f"{origen.name} línea {n}: nombre distinto para {f['codigo_producto']}")
        if int(f["precio_convenio_cop"]) > int(f["precio_normal_cop"]):
            advertencias.append(f"línea {n}: el convenio supera el precio normal ({clave})")
    _escribir(destino, COLUMNAS_PRECIOS, filas)
    return {"filas": len(filas), "clientes": len({f["codigo_cliente"] for f in filas}),
            "productos": len(normal_por_producto), "advertencias": advertencias}


def ingerir_logs(origen: Path, destino: Path, registro: RegistroDesplazamiento) -> dict:
    filas = _leer(origen, COLUMNAS_LOGS)
    if not filas:
        raise ErrorIngesta("logs vacíos")
    ids, anterior = set(), None
    for n, f in enumerate(filas, 2):
        if f["id_log"] in ids:
            raise ErrorIngesta(f"{origen.name} línea {n}: id repetido {f['id_log']}")
        ids.add(f["id_log"])
        try:
            dt = datetime.strptime(f["fecha_hora"], "%Y-%m-%d %H:%M:%S")
        except ValueError as e:
            raise ErrorIngesta(f"{origen.name} línea {n}: fecha_hora inválida {f['fecha_hora']!r}") from e
        if anterior and dt < anterior:
            raise ErrorIngesta(f"{origen.name} línea {n}: el tiempo retrocede ({f['fecha_hora']})")
        anterior = dt
        f["_dt"] = dt
    primero, ultimo = filas[0]["fecha_hora"], filas[-1]["fecha_hora"]
    for f in filas:
        f["fecha_hora"] = f"{desplazar_date(f['_dt'].date()).isoformat()} {f['_dt'].strftime('%H:%M:%S')}"
        del f["_dt"]
    registro.resumen_columna(origen.name, "fecha_hora", len(filas), primero, ultimo,
                             filas[0]["fecha_hora"], filas[-1]["fecha_hora"])
    _escribir(destino, COLUMNAS_LOGS, filas)
    return {"filas": len(filas), "desde": filas[0]["fecha_hora"], "hasta": filas[-1]["fecha_hora"],
            "servicios": sorted({f["servicio"] for f in filas})}


_PREFIJOS = re.compile(r"^(Clínica|Hospital|Droguería|Aseguradora de Salud)\s+", re.IGNORECASE)


def construir_clientes(precios: Path, protocolos: dict[str, dict], tabla_ejecutivos: list[dict]) -> list[dict]:
    """Registro de clientes con lo que dicen las fuentes: nombres, id tributario, dominios de correo, protocolo.
    Los alias son los nombres que aparecen en las fuentes y su forma sin prefijo («San Rafael»); ninguno se inventa."""
    nombres: dict[str, set[str]] = {}
    for f in _leer(precios, COLUMNAS_PRECIOS):
        nombres.setdefault(f["codigo_cliente"], set()).add(f["nombre_cliente"])
    for fila in tabla_ejecutivos:
        cid = fila["Código cliente"]
        if cid not in nombres:
            raise ErrorIngesta(f"cliente {cid} de la circular de ejecutivos no está en precios")
        nombres[cid].add(fila["Cliente"])
    por_cliente = {p["cliente_id"]: p for p in protocolos.values()}
    clientes = []
    for cid in sorted(nombres):
        canon = sorted(nombres[cid], key=lambda n: (len(n), n))[-1]
        variantes = set(nombres[cid])
        p = por_cliente.get(cid)
        dominios: list[str] = []
        if p:
            variantes.add(p["cliente_nombre"])
            texto = " ".join(s["texto"] for s in p["secciones"])
            dominios = sorted({d.lower() for d in re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", texto)})
        alias = set(variantes)
        for v in variantes:
            sin = _PREFIJOS.sub("", v)
            if sin != v:
                alias.add(sin)
        clientes.append({
            "id": cid, "nombre": canon, "alias": sorted(alias, key=str.casefold),
            "id_tributario": p["id_tributario"] if p else None, "dominios_correo": dominios,
            "tiene_protocolo": p is not None, "protocolo": p["codigo"] if p else None})
    return clientes
