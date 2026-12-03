"""Cálculos de referencia sobre los datos del reto.

Sirven para dos cosas:
1. Verificar que los valores esperados de `casos_aceptacion.yaml` salen de los datos y no de la opinión de nadie.
2. Más adelante, como oráculo independiente para contrastar las herramientas del agente.

No usan LLM. Todas las fechas y horas de entrada/salida están en el calendario DESPLAZADO (+581 días);
internamente se convierten a las fechas originales de los archivos.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ORIGINAL = RAIZ / "data" / "original"
DESPLAZAMIENTO_DIAS = 581  # 83 semanas exactas: conserva el día de la semana

MESES = {m: i for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}
ARCHIVO_PRECIOS = ORIGINAL / "estructurada" / "precios_clientes.csv"
ARCHIVO_LOGS = ORIGINAL / "estructurada" / "logs_aplicaciones.csv"


# ------------------------------------------------------------------ fechas
def desplazar_fecha(texto: str) -> str:
    """'05/05/2025' o '5 de mayo de 2025' -> fecha ISO desplazada."""
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto.strip())
    if m:
        d = date(int(m[3]), int(m[2]), int(m[1]))
    else:
        m = re.fullmatch(r"(\d{1,2}) de ([a-záéíóú]+) de (\d{4})", texto.strip().lower())
        if not m:
            raise ValueError(f"formato de fecha no reconocido: {texto}")
        d = date(int(m[3]), MESES[m[2]], int(m[1]))
    return (d + timedelta(days=DESPLAZAMIENTO_DIAS)).isoformat()


def _a_original(texto: str) -> datetime:
    """'2026-12-02 11:00[:00]' (calendario desplazado) -> datetime del archivo original."""
    texto = texto.strip()
    fmt = "%Y-%m-%d %H:%M:%S" if texto.count(":") == 2 else "%Y-%m-%d %H:%M"
    return datetime.strptime(texto, fmt) - timedelta(days=DESPLAZAMIENTO_DIAS)


def _a_desplazado(dt: datetime) -> str:
    return (dt + timedelta(days=DESPLAZAMIENTO_DIAS)).strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ precios
@lru_cache(maxsize=1)
def _precios() -> list[dict]:
    with ARCHIVO_PRECIOS.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def precio_normal(producto: str) -> int:
    valores = {int(r["precio_normal_cop"]) for r in _precios() if r["codigo_producto"] == producto}
    assert len(valores) == 1, f"precio normal no único para {producto}: {valores}"
    return valores.pop()


def tiene_convenio(cliente: str, producto: str) -> bool:
    return any(r["codigo_cliente"] == cliente and r["codigo_producto"] == producto for r in _precios())


def precio_convenio(cliente: str, producto: str) -> int:
    filas = [r for r in _precios() if r["codigo_cliente"] == cliente and r["codigo_producto"] == producto]
    assert len(filas) == 1, f"convenio no único o inexistente: {cliente} {producto}"
    return int(filas[0]["precio_convenio_cop"])


def diferencia(cliente: str, producto: str) -> int:
    return precio_normal(producto) - precio_convenio(cliente, producto)


def porcentaje_descuento(cliente: str, producto: str) -> float:
    return round(100 * diferencia(cliente, producto) / precio_normal(producto), 2)


def n_productos(cliente: str) -> int:
    return sum(1 for r in _precios() if r["codigo_cliente"] == cliente)


def productos_cliente(cliente: str) -> list[str]:
    return sorted(r["codigo_producto"] for r in _precios() if r["codigo_cliente"] == cliente)


def productos_por_nombre(fragmento: str) -> list[str]:
    nombres = {r["codigo_producto"]: r["nombre_producto"] for r in _precios()}
    return sorted(c for c, n in nombres.items() if fragmento.casefold() in n.casefold())


def clientes_con_producto(producto: str) -> list[str]:
    return sorted(r["codigo_cliente"] for r in _precios() if r["codigo_producto"] == producto)


# ------------------------------------------------------------------ logs
@lru_cache(maxsize=1)
def _logs() -> list[dict]:
    with ARCHIVO_LOGS.open(encoding="utf-8-sig", newline="") as f:
        filas = list(csv.DictReader(f))
    for r in filas:
        r["_dt"] = datetime.strptime(r["fecha_hora"], "%Y-%m-%d %H:%M:%S")
    return filas


def _clase_healthcheck(r: dict) -> str:
    """ok = 200 con INFO; degradado = 200 con WARN; caido = cualquier otro código."""
    if r["codigo_respuesta"] != "200":
        return "caido"
    return "degradado" if r["nivel"] == "WARN" else "ok"


def healthchecks(servicio: str) -> dict:
    cuenta = {"ok": 0, "degradado": 0, "caido": 0}
    for r in _logs():
        if r["servicio"] == servicio and r["tipo_evento"] == "HEALTHCHECK":
            cuenta[_clase_healthcheck(r)] += 1
    cuenta["total"] = sum(cuenta.values())
    return cuenta


def disponibilidad_pct(servicio: str, solo_ok: bool = False) -> float:
    h = healthchecks(servicio)
    buenos = h["ok"] if solo_ok else h["ok"] + h["degradado"]
    return round(100 * buenos / h["total"], 2)


def errores_5xx(servicio: str, desde: str, hasta: str) -> int:
    d, h = _a_original(desde), _a_original(hasta)
    return sum(1 for r in _logs() if r["servicio"] == servicio and d <= r["_dt"] <= h and r["codigo_respuesta"].startswith("5"))


def latencia_maxima(servicio: str) -> int:
    return max(int(r["latencia_ms"]) for r in _logs() if r["servicio"] == servicio and r["latencia_ms"])


def eventos_usuario(usuario: str) -> int:
    return sum(1 for r in _logs() if r["usuario"] == usuario)


def ultimo_healthcheck(servicio: str) -> dict:
    r = [x for x in _logs() if x["servicio"] == servicio and x["tipo_evento"] == "HEALTHCHECK"][-1]
    return {"fecha_hora": _a_desplazado(r["_dt"]), "codigo": r["codigo_respuesta"], "clase": _clase_healthcheck(r)}


def servicios() -> list[str]:
    return sorted({r["servicio"] for r in _logs()})


def incidentes_activos() -> list[str]:
    """Servicio cuyo último healthcheck está caído y sin evento de restablecimiento posterior."""
    activos = []
    for s in servicios():
        hcs = [x for x in _logs() if x["servicio"] == s and x["tipo_evento"] == "HEALTHCHECK"]
        ultimo = hcs[-1]
        if _clase_healthcheck(ultimo) != "caido":
            continue
        restablecido = any(x["servicio"] == s and x["tipo_evento"] == "SISTEMA" and x["_dt"] > ultimo["_dt"]
                           and "restablecid" in x["mensaje"].casefold() for x in _logs())
        if not restablecido:
            activos.append(s)
    return activos


def mensaje_existe(servicio: str, fragmento: str) -> str | None:
    """Devuelve la fecha_hora desplazada del primer evento del servicio cuyo mensaje contiene el fragmento."""
    for r in _logs():
        if r["servicio"] == servicio and fragmento.casefold() in r["mensaje"].casefold():
            return _a_desplazado(r["_dt"])
    return None


def rango_logs() -> tuple[str, str]:
    d = _logs()
    return _a_desplazado(d[0]["_dt"]), _a_desplazado(d[-1]["_dt"])


def lecturas_sensor_despues(sensor: str, desde: str) -> int:
    d = _a_original(desde)
    return sum(1 for r in _logs() if r["operacion"] == "leer_temperatura" and sensor in r["mensaje"] and r["_dt"] > d)


# ------------------------------------------------------------------ calendario
def siguiente_dia_habil(fecha_iso: str, sabado_habil: bool = False) -> str:
    import holidays  # librería `holidays`; Colombia
    co = holidays.country_holidays("CO", years=range(2026, 2029))
    d = date.fromisoformat(fecha_iso) + timedelta(days=1)
    while d.weekday() == 6 or (d.weekday() == 5 and not sabado_habil) or d in co:
        d += timedelta(days=1)
    return d.isoformat()


def es_festivo(fecha_iso: str) -> bool:
    import holidays
    return date.fromisoformat(fecha_iso) in holidays.country_holidays("CO", years=range(2026, 2029))


# ------------------------------------------------------------------ oráculo de vigencia de circulares
# Reglas escritas a mano desde los documentos (fechas ORIGINALES). Es un oráculo independiente: más adelante
# se usa para contrastar el motor de vigencia del agente, que se construye por su cuenta.
# (tema, circular, desde, hasta|None, reemplazada_por: circular|None)
_REGLAS = [
    ("canales_soporte", "CI-2024-015", "2024-12-01", None, "CI-2025-003"),
    ("canales_soporte", "CI-2025-003", "2025-02-03", "2025-12-31", None),
    ("horario_mesa_ayuda", "CI-2025-003", "2025-02-03", "2025-12-31", "CI-2025-012"),
    ("horario_mesa_ayuda", "CI-2025-012", "2025-05-05", None, None),
    ("analista_n2_erp_wms", "CI-2024-015", "2024-12-01", None, "CI-2025-012"),
    ("analista_n2_erp_wms", "CI-2025-012", "2025-04-21", None, None),
    ("seguridad_acceso", "CI-2025-012", "2025-04-21", None, None),
    ("corte_despacho", "CI-2025-007", "2025-03-17", "2025-09-30", None),
    ("registro_entregas_cadena_frio", "CI-2025-007", "2025-03-17", "2025-09-30", None),
    ("ejecutivos_cuenta", "CI-2025-010", "2025-04-01", "2025-06-30", None),
    ("canales_clientes", "CI-2025-010", "2025-04-01", "2025-06-30", None),
    ("farmacovigilancia", "CI-2025-010", "2025-04-01", "2025-06-30", None),
    ("ans", "CI-2025-003", "2025-02-03", "2025-12-31", None),
    ("linea_incidentes_criticos", "CI-2025-003", "2025-02-03", "2025-12-31", None),
    # Temas añadidos al construir la ingesta (cobertura completa de las secciones de cada circular):
    ("equipo_soporte", "CI-2024-015", "2024-12-01", None, "CI-2025-012"),
    ("equipo_soporte", "CI-2025-012", "2025-04-21", None, None),
    ("analista_region_norte", "CI-2024-015", "2024-12-01", None, "CI-2025-003"),
    ("analista_region_norte", "CI-2025-003", "2025-02-03", "2025-12-31", "CI-2025-012"),
    ("analista_region_norte", "CI-2025-012", "2025-04-21", None, None),
    ("radicacion_requerimientos", "CI-2024-015", "2024-12-01", None, None),
    ("uniforme_identificacion", "CI-2025-007", "2025-03-17", "2025-09-30", None),
    ("precedencia_requisito_mas_exigente", "CI-2025-007", "2025-03-17", "2025-09-30", None),
]


def _desde_hasta(circular: str, tema: str) -> tuple[date, date | None]:
    for t, c, d, h, _ in _REGLAS:
        if t == tema and c == circular:
            mover = lambda s: date.fromisoformat(s) + timedelta(days=DESPLAZAMIENTO_DIAS)  # noqa: E731
            return mover(d), (mover(h) if h else None)
    raise KeyError((tema, circular))


def circulares_vigentes(fecha_iso: str) -> list[str]:
    """Circulares que rigen en al menos un tema en la fecha (calendario desplazado), según el oráculo."""
    return sorted({circular_vigente(t, fecha_iso) for t, *_ in _REGLAS} - {"sin_circular_vigente"})


def circular_vigente(tema: str, fecha_iso: str) -> str:
    """Circular que rige el tema en la fecha (calendario desplazado) o 'sin_circular_vigente'.
    Reglas: dentro de desde/hasta; una regla reemplazada NO revive aunque la que la reemplaza ya venciera."""
    f = date.fromisoformat(fecha_iso)
    vigentes = []
    for t, c, d, h, repl in _REGLAS:
        if t != tema:
            continue
        desde, hasta = _desde_hasta(c, tema)
        if f < desde or (hasta and f > hasta):
            continue
        if repl:
            r_desde, _ = _desde_hasta(repl, tema)
            if f >= r_desde:
                continue  # reemplazada (aunque la nueva ya haya vencido)
        vigentes.append(c)
    if not vigentes:
        return "sin_circular_vigente"
    assert len(vigentes) == 1, f"conflicto no resuelto en {tema} {fecha_iso}: {vigentes}"
    return vigentes[0]


# ------------------------------------------------------------------ premisas de los casos «sin información»
def tiene_protocolo(cliente: str) -> bool:
    return any(f"_{cliente}_" in p.name for p in (ORIGINAL / "semantica" / "protocolos").iterdir())


def cliente_existe(nombre: str) -> bool:
    """¿Hay un cliente con ese nombre o código en la tabla de precios?"""
    n = nombre.casefold()
    return any(n in r["nombre_cliente"].casefold() or n == r["codigo_cliente"].casefold() for r in _precios())


def fecha_valida(fecha_iso: str) -> bool:
    try:
        date.fromisoformat(fecha_iso)
        return True
    except ValueError:
        return False


@lru_cache(maxsize=1)
def _textos_fuentes() -> dict[str, str]:
    """Texto normalizado (espacios colapsados) de cada documento y CSV. Los PDF se extraen con pypdf."""
    from pypdf import PdfReader
    textos = {}
    for ruta in sorted(ORIGINAL.rglob("*")):
        if not ruta.is_file() or ruta.name == "SHA256SUMS.txt":  # las sumas de control no son una fuente del reto
            continue
        if ruta.suffix == ".pdf":
            bruto = "\n".join(p.extract_text() or "" for p in PdfReader(ruta).pages)
        else:
            bruto = ruta.read_text(encoding="utf-8-sig")
        textos[ruta.name] = re.sub(r"\s+", " ", bruto)
    return textos


def ausente_en_fuentes(fragmento: str) -> bool:
    """True si el fragmento no aparece en ningún documento ni CSV (se usa para demostrar que no hay información)."""
    f = fragmento.casefold()
    return not any(f in t.casefold() for t in _textos_fuentes().values())


# ------------------------------------------------------------------ fechas dentro de las fuentes (para RF-15)
_PATRONES_FECHA = [r"\b\d{1,2}/\d{1,2}/\d{4}\b", r"\b\d{1,2} de [a-záéíóú]+ de \d{4}\b"]
_CODIGO_CON_ANIO = r"\b[A-Z]{2,4}-(?:[A-Z]{2,4}-)?\d{4}-\d{3,4}\b"


def fechas_completas_en_fuentes() -> list[str]:
    """Fechas completas distintas de los documentos. El texto se normaliza (espacios colapsados) ANTES de buscar:
    una fecha partida en dos líneas del PDF («1 de\\ndiciembre de 2024») no se vería con una búsqueda por línea."""
    vistas: set[str] = set()
    for nombre, texto in _textos_fuentes().items():
        if nombre.endswith(".csv"):
            continue
        for patron in _PATRONES_FECHA:
            vistas |= set(re.findall(patron, texto))
    return sorted(vistas)


def anios_sueltos_en_fuentes() -> list[str]:
    """Años (20xx) que NO forman parte de una fecha completa ni de un código (CI-2025-003, LP-HUN-2024-018...).
    Si hubiera alguno, el desplazamiento de fechas lo dejaría sin mover."""
    sueltos = []
    for nombre, texto in _textos_fuentes().items():
        if nombre.endswith(".csv"):
            continue
        limpio = texto
        for patron in _PATRONES_FECHA:
            limpio = re.sub(patron, " ", limpio)
        limpio = re.sub(_CODIGO_CON_ANIO, " ", limpio)
        sueltos += [f"{nombre[:12]}: …{m.group(0)}…" for m in re.finditer(r".{20}\b20\d{2}\b.{20}", limpio)]
    return sueltos
