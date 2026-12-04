"""Herramientas de logs de aplicaciones.

Definiciones (docs/requisitos.md §2):
  healthcheck OK = código 200 con nivel INFO; degradado = 200 con WARN; caído = cualquier otro código.
  disponibilidad = (OK + degradados) / total de healthchecks del servicio en la ventana (se informa también solo OK).
  incidente activo = servicio cuyo último healthcheck está caído y sin evento de restablecimiento posterior.
Las marcas de tiempo no traen zona horaria y se tratan como hora local.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta

from ..conocimiento.clientes import norm
from ..conocimiento.corpus import FilaLog
from ..modelos import ResultadoHerramienta
from .base import Contexto, evidencia, herramienta, pct

ARCHIVO = "logs_aplicaciones.csv"
_RUIDO = {"de", "del", "la", "el", "los", "las", "servicio", "sistema", "modulo", "app", "aplicacion"}


class VentanaInvalida(ValueError):
    pass


# --------------------------------------------------------------------------- servicios y ventanas
def resolver_servicio(ctx: Contexto, texto: str) -> str | None:
    """«portal de clientes» -> portal_clientes. None si no es un servicio de los logs."""
    servicios = ctx.corpus.servicios()
    t = norm(texto).replace("-", " ").replace("_", " ")
    if t.replace(" ", "_") in servicios:
        return t.replace(" ", "_")
    palabras = {w for w in re.findall(r"[a-z0-9]+", t) if w not in _RUIDO}
    candidatos = [s for s in servicios if set(s.split("_")) and set(s.split("_")) <= palabras]
    if len(candidatos) == 1:
        return candidatos[0]
    return None


def resolver_instante(ctx: Contexto, valor: str | None, rol: str) -> datetime:
    """Convierte la expresión de ventana en un instante. `rol` es «desde» o «hasta».
    Acepta: ahora, inicio_logs, inicio_hoy, AAAA-MM-DD, AAAA-MM-DD HH:MM[:SS] y HH:MM.
    Una hora suelta (HH:MM) se ubica dentro del rango de los logs, que cubre exactamente 24 horas."""
    c = ctx.corpus
    if valor is None or valor == "":
        return c.primer_log if rol == "desde" else ctx.ahora
    v = valor.strip()
    if v == "ahora":
        return ctx.ahora
    if v == "inicio_logs":
        return c.primer_log
    if v == "inicio_hoy":
        return datetime.combine(ctx.ahora.date(), time(0, 0))
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", v)
    if m:
        h, mi = int(m[1]), int(m[2])
        if h > 23 or mi > 59:
            raise VentanaInvalida(f"la hora «{v}» no existe")
        t = time(h, mi)
        base = datetime.combine(c.primer_log.date(), t)
        if base < c.primer_log:
            base += timedelta(days=1)
        return base
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            d = date.fromisoformat(v)
            return datetime.combine(d, time(0, 0) if rol == "desde" else time(23, 59, 59))
        return datetime.fromisoformat(v)
    except ValueError as e:
        raise VentanaInvalida(f"la fecha «{v}» no existe en el calendario") from e


def resolver_ventana(ctx: Contexto, desde: str | None, hasta: str | None) -> tuple[datetime, datetime]:
    d = resolver_instante(ctx, desde, "desde")
    h = resolver_instante(ctx, hasta, "hasta")
    if re.fullmatch(r"\d{1,2}:\d{2}", (hasta or "").strip()) and h < d:
        h += timedelta(days=1)       # «de 11:00 a 18:00»: el fin es la siguiente aparición de esa hora
    if h < d:
        raise VentanaInvalida("la ventana termina antes de empezar")
    return d, h


def _descripcion(d: datetime, h: datetime) -> str:
    return f"{d:%Y-%m-%d %H:%M:%S} → {h:%Y-%m-%d %H:%M:%S}"


def _recortar(ctx: Contexto, d: datetime, h: datetime) -> tuple[datetime, datetime, str | None]:
    """Recorta la ventana al rango cubierto por los logs; si no se solapan, falla con un mensaje claro."""
    a, b = ctx.corpus.primer_log, ctx.corpus.ultimo_log
    if h < a or d > b:
        raise VentanaInvalida(f"no hay logs en esa ventana ({_descripcion(d, h)}); los registros cubren {_descripcion(a, b)}")
    nota = None
    if d < a or h > b:
        nota = f"La ventana pedida se recortó al rango con registros ({_descripcion(max(d, a), min(h, b))})."
    return max(d, a), min(h, b), nota


def _fuera(ctx: Contexto, e: Exception) -> ResultadoHerramienta:
    return ResultadoHerramienta(estado="sin_informacion", mensaje=str(e))


def _filas(ctx: Contexto, servicio: str | None, d: datetime, h: datetime) -> list[FilaLog]:
    return [f for f in ctx.corpus.logs if d <= f.dt <= h and (servicio is None or f.servicio == servicio)]


def clase_healthcheck(f: FilaLog) -> str:
    if f.codigo != "200":
        return "caido"
    return "degradado" if f.nivel == "WARN" else "ok"


def _servicio_o_error(ctx: Contexto, servicio: str | None, obligatorio: bool = True):
    if servicio is None:
        if obligatorio:
            return None, ResultadoHerramienta(estado="aclaracion", mensaje="¿De qué servicio o aplicación me hablas?",
                                              opciones=ctx.corpus.servicios())
        return None, None
    s = resolver_servicio(ctx, servicio)
    if s is None:
        return None, ResultadoHerramienta(
            estado="sin_informacion", mensaje=f"No hay un servicio «{servicio}» en los logs. Los servicios registrados son: "
                                              f"{', '.join(ctx.corpus.servicios())}.", opciones=ctx.corpus.servicios())
    return s, None


_P_SERVICIO = {"tipo": "texto", "requerido": True, "descripcion": "servicio de los logs"}
_P_DESDE = {"tipo": "instante", "requerido": False,
            "descripcion": "inicio de la ventana: inicio_logs (defecto), inicio_hoy, AAAA-MM-DD, AAAA-MM-DD HH:MM o HH:MM"}
_P_HASTA = {"tipo": "instante", "requerido": False, "descripcion": "fin de la ventana: ahora (defecto), AAAA-MM-DD, AAAA-MM-DD HH:MM o HH:MM"}


# --------------------------------------------------------------------------- herramientas
@herramienta(
    "logs_disponibilidad", "logs",
    "Disponibilidad de un servicio en una ventana: healthchecks OK, degradados y caídos, y el porcentaje (con degradados y solo OK).",
    {"servicio": _P_SERVICIO, "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_disponibilidad(ctx: Contexto, servicio: str, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio)
    if err:
        return err
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    hcs = [f for f in _filas(ctx, s, d, h) if f.tipo_evento == "HEALTHCHECK"]
    cuenta = {"ok": 0, "degradado": 0, "caido": 0}
    for f in hcs:
        cuenta[clase_healthcheck(f)] += 1
    total = len(hcs)
    if total == 0:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay healthchecks de {s} en {_descripcion(d, h)}.")
    disp = round(100 * (cuenta["ok"] + cuenta["degradado"]) / total, 2)
    disp_ok = round(100 * cuenta["ok"] / total, 2)
    caidos = [f"{f.dt:%H:%M:%S} (HTTP {f.codigo})" for f in hcs if clase_healthcheck(f) == "caido"]
    texto = (f"Servicio {s}, ventana {_descripcion(d, h)}: {total} healthchecks; {cuenta['ok']} OK, {cuenta['degradado']} degradados, "
             f"{cuenta['caido']} caídos. Disponibilidad {pct(disp)} (OK + degradados) y {pct(disp_ok)} considerando solo OK."
             + (f" Healthchecks caídos: {', '.join(caidos)}." if caidos else ""))
    ev = evidencia("log", f"Disponibilidad de {s}", texto, ARCHIVO, f"filas {hcs[0].id_log}…{hcs[-1].id_log} (healthchecks)",
                   datos={**cuenta, "total": total, "disponibilidad_pct": disp, "disponibilidad_solo_ok_pct": disp_ok, "servicio": s})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"servicio": s, **cuenta, "total": total},
                                notas=[nota] if nota else [])


@herramienta(
    "logs_errores", "logs",
    "Cuenta errores de un servicio (o de todos) en una ventana: respuestas 5xx o eventos de nivel ERROR.",
    {"servicio": {**_P_SERVICIO, "requerido": False}, "desde": _P_DESDE, "hasta": _P_HASTA,
     "criterio": {"tipo": "texto", "requerido": False, "enum": ["5xx", "error"],
                  "descripcion": "5xx = código de respuesta 5xx (defecto); error = nivel ERROR"}})
def logs_errores(ctx: Contexto, servicio: str | None = None, desde: str | None = None, hasta: str | None = None,
                 criterio: str = "5xx") -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio, obligatorio=False)
    if err:
        return err
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    filas = _filas(ctx, s, d, h)
    malas = [f for f in filas if (f.codigo.startswith("5") if criterio == "5xx" else f.nivel == "ERROR")]
    ejemplos = "; ".join(f"{f.id_log} {f.dt:%H:%M:%S} {f.servicio} {f.codigo or f.nivel}" for f in malas[:5])
    etiqueta = "respuestas 5xx" if criterio == "5xx" else "eventos de nivel ERROR"
    texto = (f"{'Servicio ' + s if s else 'Todos los servicios'}, ventana {_descripcion(d, h)}: {len(malas)} {etiqueta} "
             f"de {len(filas)} registros." + (f" Primeros: {ejemplos}." if malas else ""))
    ev = evidencia("log", f"Errores ({etiqueta}) de {s or 'todos los servicios'}", texto, ARCHIVO,
                   "filas " + (", ".join(f.id_log for f in malas[:5]) + ("…" if len(malas) > 5 else "") if malas else "ninguna"),
                   datos={"errores": len(malas), "registros": len(filas), "criterio": criterio, "servicio": s})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"errores": len(malas)}, notas=[nota] if nota else [])


def percentil(valores: list[int], p: float) -> int:
    """Percentil por rango más cercano (nearest-rank): el valor en la posición ceil(p/100·n) de la lista ordenada.
    Devuelve siempre un valor observado, sin interpolar."""
    orden = sorted(valores)
    k = max(1, math.ceil(p / 100 * len(orden)))
    return orden[k - 1]


def _resumen_latencia(filas: list[FilaLog]) -> dict | None:
    v = [f.latencia_ms for f in filas if f.latencia_ms is not None]
    if not v:
        return None
    return {"n": len(v), "media": round(sum(v) / len(v), 1), "mediana": percentil(v, 50), "p95": percentil(v, 95), "max": max(v)}


def _n(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _ms(x: float) -> str:
    return (f"{x:.1f}".replace(".", ",") if isinstance(x, float) and not x.is_integer() else f"{int(x)}") + " ms"


CONVENCION_LATENCIA = ("Convención: la media, la mediana y el percentil 95 (por rango más cercano) se calculan aparte para las "
                       "consultas de usuarios y para los healthchecks; la máxima considera todos los registros con latencia.")


@herramienta(
    "logs_latencia", "logs",
    "Latencia de un servicio en una ventana: máxima (con el momento en que ocurrió), y media, mediana y percentil 95 de las "
    "consultas de usuarios y de los healthchecks. Úsala para «latencia promedio», «tiempo de respuesta» o «¿qué tan lento?».",
    {"servicio": _P_SERVICIO, "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_latencia(ctx: Contexto, servicio: str, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio)
    if err:
        return err
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    filas = _filas(ctx, s, d, h)
    con = [f for f in filas if f.latencia_ms is not None]
    if not con:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay mediciones de latencia de {s} en {_descripcion(d, h)}.")
    m = max(con, key=lambda f: f.latencia_ms)
    texto = (f"Servicio {s}, ventana {_descripcion(d, h)}: latencia máxima {m.latencia_ms} ms ({m.id_log}, {m.dt:%Y-%m-%d %H:%M:%S}, "
             f"operación {m.operacion}, código {m.codigo}).")
    datos: dict = {"latencia_max_ms": m.latencia_ms, "servicio": s}
    for etiqueta, clave, tipo in (("Consultas de usuarios", "consultas", "CONSULTA"), ("Healthchecks", "healthchecks", "HEALTHCHECK")):
        r = _resumen_latencia([f for f in filas if f.tipo_evento == tipo])
        if r:
            texto += (f" {etiqueta} ({r['n']}): media {_ms(r['media'])}, mediana {_ms(r['mediana'])}, percentil 95 {_ms(r['p95'])}, "
                      f"máxima {_ms(r['max'])}.")
            datos[clave] = r
    ev = evidencia("log", f"Latencia de {s}", texto, ARCHIVO, f"fila {m.id_log} (máxima) y {len(con)} registros con latencia",
                   datos=datos)
    notas = ([nota] if nota else []) + [CONVENCION_LATENCIA]
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"latencia_max_ms": m.latencia_ms}, notas=notas)


@herramienta(
    "logs_metricas_uso", "logs",
    "Métricas de uso en una ventana, a partir de las consultas de usuarios: cuántas consultas, cuántos usuarios distintos, "
    "las operaciones y los usuarios más frecuentes, la hora con más consultas y el porcentaje con error 5xx. Con `servicio`, "
    "de ese servicio; sin él, una comparación entre servicios («¿qué servicio se usa más?», «¿cuántas consultas tuvo el portal?»).",
    {"servicio": {**_P_SERVICIO, "requerido": False}, "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_metricas_uso(ctx: Contexto, servicio: str | None = None, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio, obligatorio=False)
    if err:
        return err
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    cons = [f for f in _filas(ctx, s, d, h) if f.tipo_evento == "CONSULTA"]
    convencion = ("Convención: el uso se mide con los eventos de consulta de usuarios; los healthchecks y los eventos de sistema "
                  "no cuentan como uso.")
    if not cons:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay consultas de usuarios de {s or 'ningún servicio'} en {_descripcion(d, h)}.")

    def conteo(clave) -> list[tuple[str, int]]:
        c: dict[str, int] = {}
        for f in cons:
            c[clave(f)] = c.get(clave(f), 0) + 1
        return sorted(c.items(), key=lambda x: (-x[1], x[0]))

    def errores(fs: list[FilaLog]) -> int:
        return sum(1 for f in fs if f.codigo.startswith("5"))

    if s:
        usuarios = conteo(lambda f: f.usuario)
        horas = conteo(lambda f: f"{f.dt:%Y-%m-%d %H}:00")
        e5 = errores(cons)
        texto = (f"Servicio {s}, ventana {_descripcion(d, h)}: {len(cons)} consultas de usuarios de {len(usuarios)} usuarios distintos. "
                 f"Operaciones: {', '.join(f'{k} {v}' for k, v in conteo(lambda f: f.operacion))}. "
                 f"Usuarios con más consultas: {', '.join(f'{k} ({v})' for k, v in usuarios[:3])}. "
                 f"Hora con más consultas: {horas[0][0]} ({horas[0][1]}). "
                 f"Consultas con error 5xx: {e5} ({pct(round(100 * e5 / len(cons), 2))}).")
        datos = {"servicio": s, "consultas": len(cons), "usuarios_distintos": len(usuarios), "errores_5xx": e5}
    else:
        por: dict[str, list[FilaLog]] = {}
        for f in cons:
            por.setdefault(f.servicio, []).append(f)
        filas_txt = [f"{k}: {len(v)} consultas, {_n(len({f.usuario for f in v}), 'usuario distinto', 'usuarios distintos')}, "
                     f"{errores(v)} con error 5xx"
                     for k, v in sorted(por.items(), key=lambda x: (-len(x[1]), x[0]))]
        texto = (f"Todos los servicios, ventana {_descripcion(d, h)}: {len(cons)} consultas de usuarios de "
                 f"{len({f.usuario for f in cons})} usuarios distintos. Por servicio, de más a menos consultas: " + "; ".join(filas_txt) + ".")
        datos = {"servicio": None, "consultas": len(cons), "por_servicio": {k: len(v) for k, v in por.items()}}
    ev = evidencia("log", f"Métricas de uso de {s or 'todos los servicios'}", texto, ARCHIVO,
                   f"{len(cons)} filas de consultas ({cons[0].id_log}…{cons[-1].id_log})", datos=datos)
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos=datos, notas=([nota] if nota else []) + [convencion])


@herramienta(
    "logs_eventos_sistema", "logs",
    "Eventos de sistema (respaldos, reinicios, alertas, tickets) de un servicio o de todos en una ventana, en orden cronológico.",
    {"servicio": {**_P_SERVICIO, "requerido": False}, "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_eventos_sistema(ctx: Contexto, servicio: str | None = None, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio, obligatorio=False)
    if err:
        return err
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    evs = [f for f in _filas(ctx, s, d, h) if f.tipo_evento == "SISTEMA"]
    if not evs:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay eventos de sistema de {s or 'ningún servicio'} en {_descripcion(d, h)}.")
    lineas = [f"{f.dt:%Y-%m-%d %H:%M:%S} · {f.servicio} · {f.nivel} · {f.mensaje} ({f.id_log})" for f in evs]
    ev = evidencia("log", f"Eventos de sistema de {s or 'todos los servicios'}", "\n".join(lineas), ARCHIVO,
                   f"filas {evs[0].id_log}…{evs[-1].id_log}", datos={"eventos": len(evs), "servicio": s})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"eventos": len(evs)}, notas=[nota] if nota else [])


@herramienta(
    "logs_resumen_servicio", "logs",
    "Resumen del estado de un servicio en una ventana: disponibilidad, errores 5xx, latencia máxima y eventos de sistema. "
    "Úsalo para preguntas abiertas («¿qué pasó con el WMS?», «¿cómo estuvo el ERP?»).",
    {"servicio": _P_SERVICIO, "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_resumen_servicio(ctx: Contexto, servicio: str, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    s, err = _servicio_o_error(ctx, servicio)
    if err:
        return err
    partes = [logs_disponibilidad(ctx, s, desde, hasta), logs_errores(ctx, s, desde, hasta, "5xx"),
              logs_latencia(ctx, s, desde, hasta), logs_eventos_sistema(ctx, s, desde, hasta)]
    evs = [e for p in partes for e in p.evidencias]
    notas = [n for p in partes for n in p.notas]
    if not evs:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=partes[0].mensaje or f"No hay registros de {s} en esa ventana.")
    return ResultadoHerramienta(estado="ok", evidencias=evs, notas=list(dict.fromkeys(notas)),
                                datos={"servicio": s, **{k: v for p in partes for k, v in p.datos.items()}})


_TICKET = re.compile(r"ticket (MA-\d{4}-\d{4}) \(prioridad (\w+)\)")
_SENSOR = re.compile(r"Sensor (NEV-\d+) sin señal")


@herramienta(
    "logs_incidentes_activos", "logs",
    "Incidentes activos «ahora»: servicios cuyo último healthcheck está caído sin restablecimiento posterior, con su ticket "
    "y prioridad, más alertas de sensores de cadena de frío sin señal. `tipo` limita a servicios caídos o a sensores.",
    {"tipo": {"tipo": "texto", "requerido": False, "enum": ["servicios", "sensores", "todos"],
              "descripcion": "qué incidentes buscar (defecto: todos)"}})
def logs_incidentes_activos(ctx: Contexto, tipo: str = "todos") -> ResultadoHerramienta:
    logs = ctx.corpus.logs
    activos, evs, tickets = [], [], {}
    for s in (ctx.corpus.servicios() if tipo in ("servicios", "todos") else []):
        hcs = [f for f in logs if f.servicio == s and f.tipo_evento == "HEALTHCHECK" and f.dt <= ctx.ahora]
        if not hcs or clase_healthcheck(hcs[-1]) != "caido":
            continue
        ultimo = hcs[-1]
        if any(f.servicio == s and f.tipo_evento == "SISTEMA" and f.dt > ultimo.dt and "restablecid" in f.mensaje.casefold() for f in logs):
            continue
        activos.append(s)
        seguidos = []
        for f in reversed(hcs):
            if clase_healthcheck(f) != "caido":
                break
            seguidos.append(f)
        seguidos.reverse()
        sis = [f for f in logs if f.servicio == s and f.tipo_evento == "SISTEMA" and f.dt >= seguidos[0].dt - timedelta(minutes=30)]
        for f in sis:
            m = _TICKET.search(f.mensaje)
            if m:
                tickets[s] = {"ticket": m[1], "prioridad": m[2], "registrado": f"{f.dt:%Y-%m-%d %H:%M:%S}"}
        lineas = [f"Servicio {s}: último healthcheck {ultimo.dt:%Y-%m-%d %H:%M:%S} caído (HTTP {ultimo.codigo}); "
                  f"{len(seguidos)} healthchecks caídos seguidos desde {seguidos[0].dt:%H:%M:%S}; sin evento de restablecimiento posterior."]
        lineas += [f"{f.dt:%H:%M:%S} · {f.nivel} · {f.mensaje} ({f.id_log})" for f in sis]
        evs.append(evidencia("log", f"Incidente activo: {s}", "\n".join(lineas), ARCHIVO,
                             f"filas {seguidos[0].id_log}…{ultimo.id_log} y eventos de sistema",
                             datos={"servicio": s, "healthchecks_caidos_seguidos": len(seguidos), **tickets.get(s, {})}))
    alertas = []
    for f in (logs if tipo in ("sensores", "todos") else []):
        m = _SENSOR.search(f.mensaje) if f.tipo_evento == "SISTEMA" and f.dt <= ctx.ahora else None
        if m:
            lecturas = [x for x in logs if x.operacion == "leer_temperatura" and m[1] in x.mensaje and x.dt > f.dt]
            if not lecturas:
                alertas.append({"sensor": m[1], "desde": f"{f.dt:%Y-%m-%d %H:%M:%S}", "servicio": f.servicio})
                evs.append(evidencia("log", f"Alerta de sensor: {m[1]} sin señal",
                                     f"El sensor {m[1]} no reporta desde {f.dt:%Y-%m-%d %H:%M:%S} ({f.mensaje}); lecturas posteriores a esa hora: {len(lecturas)}. "
                                     "Es una alerta del sensor, no una caída del servicio de cadena de frío.",
                                     ARCHIVO, f"fila {f.id_log}", datos={"sensor": m[1], "lecturas_posteriores": len(lecturas)}))
    if not evs:
        return ResultadoHerramienta(estado="ok", datos={"servicios": [], "alertas": []},
                                    evidencias=[evidencia("log", "Sin incidentes activos",
                                                          f"A {ctx.ahora:%Y-%m-%d %H:%M:%S} no hay incidentes activos del tipo consultado ({tipo}).",
                                                          ARCHIVO, "healthchecks", datos={"servicios": []})])
    return ResultadoHerramienta(
        estado="ok", evidencias=evs,
        datos={"servicios": activos, "servicio": activos[0] if activos else None, "alertas": alertas, "tickets": tickets,
               "ticket": tickets.get(activos[0]) if activos else None})


@herramienta(
    "logs_actividad_usuario", "logs",
    "Cuenta los eventos registrados por un usuario (por ejemplo u.vherrera) en una ventana.",
    {"usuario": {"tipo": "texto", "requerido": True, "descripcion": "usuario tal como aparece en los logs"},
     "desde": _P_DESDE, "hasta": _P_HASTA})
def logs_actividad_usuario(ctx: Contexto, usuario: str, desde: str | None = None, hasta: str | None = None) -> ResultadoHerramienta:
    try:
        d, h, nota = _recortar(ctx, *resolver_ventana(ctx, desde, hasta))
    except VentanaInvalida as e:
        return _fuera(ctx, e)
    filas = [f for f in _filas(ctx, None, d, h) if f.usuario.casefold() == usuario.casefold()]
    if not filas:
        return ResultadoHerramienta(estado="sin_informacion", mensaje=f"No hay eventos del usuario «{usuario}» en {_descripcion(d, h)}.")
    por_servicio: dict[str, int] = {}
    for f in filas:
        por_servicio[f.servicio] = por_servicio.get(f.servicio, 0) + 1
    detalle = ", ".join(f"{k}: {v}" for k, v in sorted(por_servicio.items()))
    ev = evidencia("log", f"Actividad de {usuario}", f"El usuario {usuario} registró {len(filas)} eventos en {_descripcion(d, h)} ({detalle}).",
                   ARCHIVO, f"filas {filas[0].id_log}…{filas[-1].id_log}", datos={"eventos": len(filas), "usuario": usuario})
    return ResultadoHerramienta(estado="ok", evidencias=[ev], datos={"eventos": len(filas)}, notas=[nota] if nota else [])
