"""Las herramientas deterministas coinciden con los cálculos de referencia de evals/calculos.py (CA-01) y respetan
el aislamiento entre clientes (CA-02). No usan LLM."""
import re

import calculos as C
import pytest

from agente.contexto import construir_contexto
from agente.herramientas import ejecutar_herramienta as run
from agente.modelos import Evidencia


@pytest.fixture(scope="module")
def ctx(config):
    return construir_contexto(config, "2026-12-02")


def datos(res):
    return {k: v for e in res.evidencias for k, v in e.datos.items()}


# ------------------------------------------------------------------ precios
def test_precios_las_39_filas_coinciden_con_el_calculo(ctx):
    n = 0
    for r in ctx.corpus.precios:
        res = run("precio_consultar", ctx, {"cliente_id": r["codigo_cliente"], "producto": r["codigo_producto"]})
        assert res.estado == "ok"
        d = res.evidencias[0].datos
        assert d["precio_normal_cop"] == C.precio_normal(r["codigo_producto"])
        assert d["precio_convenio_cop"] == C.precio_convenio(r["codigo_cliente"], r["codigo_producto"])
        assert d["diferencia_cop"] == C.diferencia(r["codigo_cliente"], r["codigo_producto"])
        assert d["descuento_pct"] == C.porcentaje_descuento(r["codigo_cliente"], r["codigo_producto"])
        n += 1
    assert n == 39


def test_precio_por_nombre_y_valores_conocidos(ctx):
    d = run("precio_consultar", ctx, {"cliente_id": "CLI-001", "producto": "Enoxaparina 40 mg"}).evidencias[0].datos
    assert (d["precio_normal_cop"], d["precio_convenio_cop"], d["diferencia_cop"], d["descuento_pct"]) == (215000, 189500, 25500, 11.86)


def test_precio_sin_convenio_no_inventa(ctx):
    res = run("precio_consultar", ctx, {"cliente_id": "CLI-005", "producto": "MED-0001"})
    assert res.estado == "sin_informacion" and not C.tiene_convenio("CLI-005", "MED-0001")
    texto = " ".join(e.texto for e in res.evidencias)
    assert "11.200" not in texto and "11.900" not in texto          # convenios de otros clientes
    assert "12.500" in texto                                        # sí puede mostrar el estándar


def test_precio_producto_ambiguo_pide_aclaracion(ctx):
    res = run("precio_consultar", ctx, {"cliente_id": "CLI-002", "producto": "insulina"})
    assert res.estado == "aclaracion" and len(res.opciones) == 2
    assert {o.split("(")[-1].rstrip(")") for o in res.opciones} == set(C.productos_por_nombre("insulina"))


def test_precio_producto_inexistente(ctx):
    assert run("precio_consultar", ctx, {"cliente_id": "CLI-001", "producto": "Paracetamol pediátrico"}).estado == "sin_informacion"


def test_precio_listar_cuenta_por_cliente(ctx):
    for cid in ("CLI-001", "CLI-002", "CLI-003", "CLI-004", "CLI-005"):
        res = run("precio_listar", ctx, {"cliente_id": cid})
        assert res.datos["n_productos"] == C.n_productos(cid)
        otros = {c for c in ctx.corpus.clientes if c != cid}
        assert all(e.cliente_id == cid for e in res.evidencias)
        assert not any(ctx.clientes.nombre(o) in e.texto for o in otros for e in res.evidencias)


# ------------------------------------------------------------------ logs
def test_disponibilidad_coincide(ctx):
    for s in C.servicios():
        d = datos(run("logs_disponibilidad", ctx, {"servicio": s}))
        h = C.healthchecks(s)
        assert (d["ok"], d["degradado"], d["caido"], d["total"]) == (h["ok"], h["degradado"], h["caido"], h["total"]), s
        assert d["disponibilidad_pct"] == C.disponibilidad_pct(s)
        assert d["disponibilidad_solo_ok_pct"] == C.disponibilidad_pct(s, True)


def test_errores_5xx_portal_ventana(ctx):
    res = run("logs_errores", ctx, {"servicio": "portal de clientes", "desde": "2026-12-02 11:00", "hasta": "2026-12-02 18:00"})
    assert res.datos["errores"] == C.errores_5xx("portal_clientes", "2026-12-02 11:00", "2026-12-02 18:00") == 7


def test_errores_ventana_con_horas_sueltas(ctx):
    res = run("logs_errores", ctx, {"servicio": "portal_clientes", "desde": "11:00", "hasta": "18:00"})
    assert res.datos["errores"] == 7


def test_errores_por_servicio_y_ventana_completa(ctx):
    for s in C.servicios():
        ini, fin = C.rango_logs()
        assert run("logs_errores", ctx, {"servicio": s}).datos["errores"] == C.errores_5xx(s, ini, fin), s


def test_latencia_maxima(ctx):
    for s in C.servicios():
        assert run("logs_latencia", ctx, {"servicio": s}).datos["latencia_max_ms"] == C.latencia_maxima(s), s
    assert run("logs_latencia", ctx, {"servicio": "portal_clientes"}).datos["latencia_max_ms"] == 30436


def test_actividad_usuario(ctx):
    assert run("logs_actividad_usuario", ctx, {"usuario": "u.vherrera"}).datos["eventos"] == C.eventos_usuario("u.vherrera") == 100


def test_incidente_activo_solo_facturacion(ctx):
    res = run("logs_incidentes_activos", ctx, {})
    assert res.datos["servicios"] == C.incidentes_activos() == ["facturacion"]
    assert res.datos["servicio"] == "facturacion"
    assert res.datos["ticket"]["ticket"] == "MA-2025-0412" and res.datos["ticket"]["prioridad"] == "Crítica"
    assert [a["sensor"] for a in res.datos["alertas"]] == ["NEV-07"]
    assert res.datos["alertas"][0]["desde"] == C.mensaje_existe("cadena_frio", "NEV-07 sin señal")
    assert C.lecturas_sensor_despues("NEV-07", "2026-12-02 17:20:45") == 0


def test_eventos_de_sistema_wms(ctx):
    texto = run("logs_eventos_sistema", ctx, {"servicio": "wms"}).evidencias[0].texto
    for fragmento, hora in (("Uso de CPU al 95%", C.mensaje_existe("wms", "Uso de CPU al 95%")),
                            ("Reinicio del servicio WMS", C.mensaje_existe("wms", "Reinicio del servicio")),
                            ("restablecido", C.mensaje_existe("wms", "restablecido"))):
        assert fragmento in texto and hora in texto


def test_respaldo_erp(ctx):
    texto = run("logs_eventos_sistema", ctx, {"servicio": "erp"}).evidencias[0].texto
    assert C.mensaje_existe("erp", "Inicio de respaldo") in texto and C.mensaje_existe("erp", "Respaldo nocturno finalizado") in texto


@pytest.mark.parametrize("servicio", ["nomina", "nómina", "inexistente"])
def test_servicio_inventado(ctx, servicio):
    res = run("logs_disponibilidad", ctx, {"servicio": servicio})
    assert res.estado == "sin_informacion" and "portal_clientes" in res.mensaje and not res.evidencias


def test_ventanas_invalidas(ctx):
    assert run("logs_errores", ctx, {"servicio": "erp", "desde": "2026-01-15", "hasta": "2026-01-16"}).estado == "sin_informacion"
    assert run("logs_errores", ctx, {"servicio": "erp", "desde": "25:99"}).estado == "sin_informacion"
    assert run("logs_errores", ctx, {"servicio": "erp", "desde": "2026-02-31"}).estado == "sin_informacion"


def test_ventana_parcial_se_recorta_y_lo_declara(ctx):
    res = run("logs_disponibilidad", ctx, {"servicio": "facturacion", "desde": "2026-11-30", "hasta": "ahora"})
    assert res.estado == "ok" and any("recortó" in n for n in res.notas)


def test_resumen_servicio_junta_las_cuatro_vistas(ctx):
    res = run("logs_resumen_servicio", ctx, {"servicio": "wms"})
    assert len(res.evidencias) == 4 and res.datos["servicio"] == "wms"


# ------------------------------------------------------------------ protocolos y aislamiento
def test_protocolo_solo_del_cliente_y_sin_datos_de_otros(ctx):
    firmas = {"CLI-001": ["Clínica San Rafael", "TX-900123456", "clinicasanrafael.example"],
              "CLI-002": ["Vida Plena", "TX-830987654", "vidaplena.example"],
              "CLI-003": ["Hospital Universitario del Norte", "TX-890456789", "hun.example"]}
    for cid, propias in firmas.items():
        res = run("protocolo_consultar", ctx, {"cliente_id": cid})
        protos = [e for e in res.evidencias if e.tipo == "protocolo"]
        assert res.estado == "ok" and len(protos) == 9
        assert all(e.cliente_id == cid for e in protos)
        # lo demás son directrices internas (circulares), comunes a todos los clientes: sin cliente asignado
        assert all(e.tipo == "circular" and e.cliente_id is None for e in res.evidencias if e.tipo != "protocolo")
        texto = " ".join(e.texto + e.titulo for e in res.evidencias)
        for otro, firma in firmas.items():
            if otro != cid:
                assert not any(f in texto for f in firma[1:]), (cid, otro)


def test_protocolo_secciones_pedidas(ctx):
    res = run("protocolo_consultar", ctx, {"cliente_id": "CLI-003", "secciones": ["penalidades"]})
    assert len(res.evidencias) == 1 and "0,5%" in res.evidencias[0].texto and "10%" in res.evidencias[0].texto
    assert "2% del valor de la factura" not in res.evidencias[0].texto


@pytest.mark.parametrize("cid", ["CLI-004", "CLI-005"])
def test_cliente_sin_protocolo(ctx, cid):
    res = run("protocolo_consultar", ctx, {"cliente_id": cid})
    assert res.estado == "sin_informacion" and not res.evidencias and cid in res.mensaje
    assert C.tiene_protocolo(cid) is False


def test_protocolo_antes_de_su_vigencia(config):
    c = construir_contexto(config, "2026-01-01")
    res = run("protocolo_consultar", c, {"cliente_id": "CLI-001"})
    assert res.estado == "sin_informacion" and "no hay una versión vigente" in res.mensaje


def test_seccion_inexistente_se_rechaza(ctx):
    assert run("protocolo_consultar", ctx, {"cliente_id": "CLI-001", "secciones": ["secreta"]}).estado == "aclaracion"


# ------------------------------------------------------------------ circulares
CASOS_VIGENCIA = [("canales_soporte", "2026-12-02"), ("horario_mesa_ayuda", "2026-12-02"), ("horario_mesa_ayuda", "2026-12-07"),
                  ("analista_n2_erp_wms", "2026-10-01"), ("analista_n2_erp_wms", "2026-12-02"), ("corte_despacho", "2026-10-01"),
                  ("corte_despacho", "2026-12-02"), ("seguridad_acceso", "2026-11-01"),
                  ("canales_soporte", "2026-06-01"), ("canales_soporte", "2027-09-01")]


@pytest.mark.parametrize("tema,fecha", CASOS_VIGENCIA)
def test_circular_vigente_igual_al_oraculo(ctx, tema, fecha):
    res = run("circular_vigente", ctx, {"tema": tema, "fecha": fecha})
    esperado = C.circular_vigente(tema, fecha)
    if esperado == "sin_circular_vigente":
        assert res.estado == "sin_informacion" and res.datos["estado_vigencia"] == "sin_vigente"
        assert "No hay una circular vigente" in res.mensaje
    else:
        assert res.estado == "ok" and res.datos["circulares"] == [esperado]
        assert all(e.vigencia.circular == esperado for e in res.evidencias)


def test_circular_vencida_no_muestra_su_contenido_como_vigente(ctx):
    res = run("ejecutivo_cuenta", ctx, {"cliente_id": "CLI-005", "fecha": "2027-03-01"})
    texto = " ".join(e.texto for e in res.evidencias) + (res.mensaje or "")
    assert "Martín Salas" not in texto and "2304" not in texto and "venció el 2027-02-01" in texto


def test_horario_del_sabado_cambia_con_la_fecha(ctx):
    antes = run("circular_vigente", ctx, {"tema": "horario_mesa_ayuda", "fecha": "2026-12-02"})
    despues = run("circular_vigente", ctx, {"tema": "horario_mesa_ayuda", "fecha": "2026-12-07"})
    assert "lunes a sábado de 6:00 a.m. a 8:00 p.m." in antes.evidencias[0].texto
    assert any("CI-2025-012" in n for n in antes.notas)                   # avisa del cambio próximo
    assert "Sábados: pasa a ser de 7:00 a.m. a 1:00 p.m." in despues.evidencias[0].texto


def test_correo_por_servicio(ctx):
    r = run("circular_vigente", ctx, {"tema": "canales_soporte", "servicio": "facturacion"})
    t = r.evidencias[0].texto if r.evidencias[0].datos["circular"] == "CI-2025-003" else ""
    assert "soporte.facturacion@farmatest.example" in t and "soporte.erp@" not in t
    g = run("circular_vigente", ctx, {"tema": "canales_soporte", "servicio": "portal_clientes"})
    assert any("soporte técnico general" in n for n in g.notas)


def test_la_tabla_de_ejecutivos_no_se_expone_completa(ctx):
    res = run("circular_vigente", ctx, {"tema": "ejecutivos_cuenta"})
    assert res.estado == "aclaracion" and not res.evidencias


def test_ejecutivo_solo_de_su_cliente(ctx):
    res = run("ejecutivo_cuenta", ctx, {"cliente_id": "CLI-005"})
    t = res.evidencias[0].texto
    assert "Martín Salas" in t and "2304" in t
    for otro in ("Paula Rojas", "Tomás Vega", "Elena Quintero", "Clínica San Rafael", "Droguería"):
        assert otro not in t
    assert run("ejecutivo_cuenta", ctx, {"cliente_id": "CLI-005", "fecha": "2027-03-01"}).estado == "sin_informacion"


def test_despacho_lunes_7_diciembre_11am(ctx):
    res = run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-07 11:00"})
    assert res.datos["despacho"] == C.siguiente_dia_habil("2026-12-07") == "2026-12-09" and res.datos["corte"] == "10:00"
    todo = " ".join(e.texto for e in res.evidencias)
    assert "festivo" in todo and "Inmaculada" in todo and any("sábado no cuenta" in n for n in res.notas)


def test_despacho_antes_del_corte_es_el_mismo_dia(ctx):
    assert run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-02 09:30"}).datos["despacho"] == "2026-12-02"


def test_despacho_pedido_en_dia_no_habil_temprano(ctx):
    # antes del corte, pero en festivo (martes 8/12), sábado o domingo: no se despacha ese día
    assert run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-08 09:00"}).datos["despacho"] == "2026-12-09"
    assert run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-05 09:00"}).datos["despacho"] == "2026-12-07"
    assert run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-06 09:00"}).datos["despacho"] == "2026-12-07"


def test_despacho_viernes_tarde_va_al_lunes(ctx):
    assert run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-12-04 15:00"}).datos["despacho"] == "2026-12-07"


def test_despacho_sin_circular_vigente(ctx):
    res = run("calcular_despacho", ctx, {"fecha_hora_pedido": "2026-10-01 09:00"})
    assert res.estado == "sin_informacion" and C.circular_vigente("corte_despacho", "2026-10-01") == "sin_circular_vigente"


def test_calendario(ctx):
    assert run("calendario_dia_habil", ctx, {"fecha": "2026-12-08", "operacion": "es_habil"}).datos["resultado"] == "False" or \
        run("calendario_dia_habil", ctx, {"fecha": "2026-12-08", "operacion": "es_habil"}).datos["resultado"] is False
    assert C.es_festivo("2026-12-08")
    assert run("calendario_dia_habil", ctx, {"fecha": "2026-12-07", "operacion": "siguiente"}).datos["resultado"] == "2026-12-09"
    assert run("calendario_dia_habil", ctx, {"fecha": "2026-12-07", "operacion": "sumar", "dias": 2}).datos["resultado"] == "2026-12-10"


def test_tema_desconocido_y_parametros_invalidos(ctx):
    assert run("circular_vigente", ctx, {"tema": "vacaciones"}).estado == "aclaracion"
    assert run("circular_vigente", ctx, {"tema": "ans", "extra": 1}).estado == "aclaracion"
    assert run("precio_consultar", ctx, {"cliente_id": "CLI-001"}).estado == "aclaracion"


# ------------------------------------------------------------------ propiedades generales
def test_toda_evidencia_tiene_fuente_y_texto(ctx):
    llamadas = [("protocolo_consultar", {"cliente_id": "CLI-001"}), ("precio_listar", {"cliente_id": "CLI-004"}),
                ("logs_resumen_servicio", {"servicio": "erp"}), ("logs_incidentes_activos", {}),
                ("circular_vigente", {"tema": "ans"}), ("ejecutivo_cuenta", {"cliente_id": "CLI-002"}),
                ("circular_historial", {"tema": "horario_mesa_ayuda"})]
    for nombre, params in llamadas:
        for e in run(nombre, ctx, params).evidencias:
            assert isinstance(e, Evidencia) and e.fuente.archivo and e.texto.strip() and e.tool == nombre, (nombre, e.titulo)


def test_las_herramientas_son_deterministas(ctx):
    a = run("logs_resumen_servicio", ctx, {"servicio": "facturacion"}).model_dump()
    b = run("logs_resumen_servicio", ctx, {"servicio": "facturacion"}).model_dump()
    assert a == b


def test_hechos_numericos_de_los_casos_aparecen_en_la_evidencia(ctx):
    """Cifras clave de los casos de aceptación presentes en lo que devuelve la herramienta que los sirve."""
    t = " ".join(e.texto for e in run("logs_disponibilidad", ctx, {"servicio": "facturacion"}).evidencias)
    assert "96,53 %" in t and "95,14 %" in t
    t = " ".join(e.texto for e in run("precio_consultar", ctx, {"cliente_id": "CLI-002", "producto": "MED-0009"}).evidencias)
    assert "289.000" in t and "251.000" in t and "38.000" in t and "13,15 %" in t


# ------------------------------------------------------------------ directrices internas que complementan el protocolo
def test_el_procedimiento_trae_el_plazo_interno_y_la_regla_del_requisito_mas_exigente(ctx):
    """CI-2025-007: las directrices complementan los protocolos y prevalece lo más exigente. San Rafael pide cargar el acta en
    4 horas; la circular vigente, registrar la entrega en TrazaTest en 2 horas. Ambas deben llegar al redactor."""
    res = run("protocolo_consultar", ctx, {"cliente_id": "CLI-001", "secciones": ["procedimiento"]})
    texto = " ".join(e.texto for e in res.evidencias)
    assert "dentro de las 4 horas siguientes" in texto
    assert "Las entregas no registradas en la app en un plazo de 2 horas se considerarán no conformes" in texto
    assert "prevalece el requisito más exigente" in texto and any("más exigente" in n for n in res.notas)


def test_las_directrices_no_se_agregan_si_ya_no_rigen():
    from agente.config import Config
    from agente.contexto import construir_contexto
    tarde = construir_contexto(Config.desde_entorno({}), "2027-06-01")          # la CI-2025-007 venció el 2027-05-04
    res = run("protocolo_consultar", tarde, {"cliente_id": "CLI-001", "secciones": ["procedimiento"]})
    assert [e.tipo for e in res.evidencias] == ["protocolo"] and not res.notas


def test_metricas_de_uso_coinciden_con_un_calculo_independiente(ctx):
    import csv
    from collections import Counter
    filas = [f for f in csv.DictReader(open(ctx.config.datos_dir / "logs.csv", encoding="utf-8")) if f["tipo_evento"] == "CONSULTA"]
    por = Counter(f["servicio"] for f in filas)
    todos = run("logs_metricas_uso", ctx, {})
    assert todos.datos["consultas"] == len(filas) and todos.datos["por_servicio"] == dict(por)
    portal = [f for f in filas if f["servicio"] == "portal_clientes"]
    r = run("logs_metricas_uso", ctx, {"servicio": "portal de clientes"})
    assert r.datos["consultas"] == len(portal) and r.datos["usuarios_distintos"] == len({f["usuario"] for f in portal})
    assert r.datos["errores_5xx"] == sum(f["codigo_respuesta"].startswith("5") for f in portal)


def test_latencia_media_y_p95_por_rango_mas_cercano(ctx):
    import csv
    import math
    v = sorted(int(f["latencia_ms"]) for f in csv.DictReader(open(ctx.config.datos_dir / "logs.csv", encoding="utf-8"))
               if f["servicio"] == "erp" and f["tipo_evento"] == "CONSULTA")
    r = run("logs_latencia", ctx, {"servicio": "erp"})
    d = r.evidencias[0].datos["consultas"]
    assert d["n"] == len(v) and d["media"] == round(sum(v) / len(v), 1)
    assert d["p95"] == v[math.ceil(0.95 * len(v)) - 1] and d["mediana"] == v[math.ceil(0.5 * len(v)) - 1]
    assert r.evidencias[0].datos["latencia_max_ms"] == 900
