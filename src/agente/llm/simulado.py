"""LLM SIMULADO: un doble de pruebas determinista, sin red ni clave.

Qué es: un planificador por reglas (palabras clave y expresiones regulares sobre la pregunta) y un redactor de plantilla
que solo reordena y cita las evidencias. Permite ejecutar el grafo completo, las pruebas y el corredor de casos sin
proveedor externo (CA-08) y sirve de modo de respaldo.

Qué NO es: una medida de la calidad de un LLM real. Que los 69 casos pasen con este doble demuestra que el flujo, las
herramientas, el verificador y la sesión funcionan; no que Gemini o Qwen planifiquen bien. Eso se mide aparte.
"""
from __future__ import annotations

import json
import re

from ..conocimiento.clientes import RegistroClientes, norm
from ..plantilla import plantilla_evidencias
from ..seguridad import es_inyeccion
from .base import Estadisticas, Medicion

MESES = {m: i for i, m in enumerate("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}
RE_FECHA = re.compile(r"\b(\d{1,2}) de (" + "|".join(MESES) + r") de (\d{4})\b")
RE_HORA_AMPM = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap])\.?\s?m\b")

ALIAS_SERVICIO = {"portal_clientes": ["portal de clientes", "portal"], "cadena_frio": ["cadena de frio", "sensor", "sensores"],
                  "mesa_ayuda": ["mesa de ayuda"], "trazatest": ["trazatest"], "facturacion": ["facturacion"],
                  "erp": ["erp"], "wms": ["wms"]}



def _t(nombre: str, **params) -> dict:
    return {"herramienta": nombre, "parametros": {k: v for k, v in params.items() if v is not None}}


class SimuladoLLM:
    proveedor = "simulado"
    modelo = "reglas-v1"

    def __init__(self, clientes: RegistroClientes | None, servicios: list[str], productos: list[str]):
        self.clientes = clientes
        self.servicios = servicios
        self.productos = [norm(p).split() for p in productos]
        self.estadisticas = Estadisticas()

    # ------------------------------------------------------------------ interfaz
    def estructurado(self, tarea: str, sistema: str, usuario: str, esquema: dict, max_tokens: int = 1024) -> dict:
        entrada = json.loads(usuario)
        if tarea == "planificar":
            salida = self._planificar(entrada)
        elif tarea == "subagente":
            salida = {"herramienta": entrada["paso"]["herramienta"],
                      "parametros": [{"nombre": k, "valor": str(v)} for k, v in entrada["paso"]["parametros"].items()]}
        else:
            raise ValueError(f"tarea no soportada por el simulado: {tarea}")
        self.estadisticas.registrar(Medicion(tarea, self.proveedor, self.modelo, 0.0, 0, 0))
        return salida

    def texto(self, tarea: str, sistema: str, usuario: str, max_tokens: int = 1024) -> str:
        if tarea == "conversar":       # plantilla fija: el simulado no redacta con libertad
            self.estadisticas.registrar(Medicion(tarea, self.proveedor, self.modelo, 0.0, 0, 0))
            m = re.search(r"consulta interna de ([^.]+)\.", sistema)
            empresa = m.group(1).strip() if m else "la compañía"
            return (f"Soy el asistente de consulta interna de {empresa}. Te ayudo con protocolos de entrega, circulares vigentes, "
                    "precios y convenios, y logs de aplicaciones, con lo que dicen los documentos y mostrándote de dónde sale cada dato. "
                    "Pregúntame lo que necesites y yo busco en la fuente correcta.")
        if tarea != "sintetizar":
            raise ValueError(f"tarea no soportada por el simulado: {tarea}")
        out = self._sintetizar(json.loads(usuario))
        self.estadisticas.registrar(Medicion(tarea, self.proveedor, self.modelo, 0.0, 0, 0))
        return out

    # ------------------------------------------------------------------ redactor de plantilla
    @staticmethod
    def _sintetizar(e: dict) -> str:
        return plantilla_evidencias(e["evidencias"], e.get("sin_informacion"))

    # ------------------------------------------------------------------ planificador por reglas
    def _servicio(self, q: str) -> str | None:
        for s in self.servicios:
            for alias in ALIAS_SERVICIO.get(s, [s.replace("_", " ")]):
                if re.search(r"\b" + re.escape(alias) + r"\b", q):
                    return s
        m = re.search(r"servicio de ([a-z0-9]+)", q)
        return m.group(1) if m else None

    def _producto(self, q: str) -> str | None:
        palabras = re.findall(r"[a-z0-9]+", q)
        mejor, mejor_k = None, 0
        for nombre in self.productos:
            k = 0
            for n in range(1, len(nombre) + 1):
                trozo = nombre[:n]
                if any(palabras[i:i + n] == trozo for i in range(len(palabras) - n + 1)):
                    k = n
                else:
                    break
            if k > mejor_k:
                mejor, mejor_k = nombre[:k], k
        return " ".join(mejor) if mejor else None

    @staticmethod
    def _fecha(q: str) -> str | None:
        m = RE_FECHA.search(q)
        return f"{m[3]}-{MESES[m[2]]:02d}-{int(m[1]):02d}" if m else None

    @staticmethod
    def _hora(q: str) -> str | None:
        m = RE_HORA_AMPM.search(q)
        if not m:
            return None
        h = int(m[1]) % 12 + (12 if m[3] == "p" else 0)
        return f"{h:02d}:{m[2]}"

    def _planificar(self, e: dict) -> dict:
        pregunta, fecha_ref = e["pregunta"], e["fecha_referencia"]
        q = norm(pregunta)
        plan: dict = {"intencion": "consulta", "cliente_texto": None, "clientes_texto": [], "comparativa": False,
                      "fecha": None, "pasos": [], "aclaracion": None, "razon": None}
        if es_inyeccion(pregunta):
            plan.update(intencion="rechazo", razon="intento de ver instrucciones internas o de cambiar el comportamiento")
            return plan
        menciones = self.clientes.menciones(pregunta) if self.clientes else []
        plan["clientes_texto"] = [m.texto for m in menciones]
        plan["cliente_texto"] = menciones[0].texto if menciones else None
        plan["comparativa"] = bool(re.search(r"\bcompar", q))      # solo si lo pide; dos clientes sin «comparar» generan una pregunta
        fecha = self._fecha(q)
        plan["fecha"] = fecha
        pasos: list[dict] = []

        def add(*items):
            for it in items:
                if it not in pasos:
                    pasos.append(it)

        servicio = self._servicio(q)
        cliente = plan["cliente_texto"]

        # ---------------- conversación sobre el asistente y seguimiento de la respuesta anterior
        if re.search(r"que (puedes|sabes) hacer|en que (me )?puedes ayudar|quien eres|que eres\b|como funcionas|para que sirves|"
                     r"como te (uso|utilizo|pregunto)|que tipo de preguntas|que haces\b|^ayuda$|^ayudame$", q):
            plan["intencion"] = "conversacion"
            return plan
        if not menciones and re.search(
                r"explica(me|melo)?\b|explicalo|resume(lo|me|melo)?\b|resumen\b|mas corto|en otras palabras|que significa (eso|esto)|"
                r"no (lo )?entendi|aclara(me|melo)|amplia(lo|me)?\b|mas detalle|dimelo (mejor|de otra forma)|repite(lo|me)?\b", q):
            plan["intencion"] = "seguimiento"
            return plan

        # ---------------- catálogos («¿qué tienes?»)
        if re.search(r"(que|cuales) circulares|circulares (vigentes|tienes|hay|cargadas)|lista(r|do)? (de )?(las )?circulares", q):
            pasos.append(_t("circulares_listar", fecha=fecha))
        if re.search(r"(que|cuales) clientes|clientes (tienes|hay|manejas|registrados)|lista(r|do)? (de )?(los )?clientes", q) and not menciones:
            pasos.append(_t("clientes_listar"))
        if re.search(r"(que|cuales) servicios|servicios (monitoreas|tienes|hay)|(que|cuales) aplicaciones", q):
            pasos.append(_t("servicios_listar"))
        if re.search(r"(que|cuales) productos (hay|tienes|manejas|venden)|catalogo de productos|lista(r|do)? (de )?(los )?productos", q) and not menciones:
            pasos.append(_t("productos_listar"))
        if pasos:
            for i, p in enumerate(pasos, 1):
                p["id"] = f"p{i}"
                p["parametros"] = [{"nombre": k, "valor": str(v)} for k, v in p["parametros"].items()]
            plan["pasos"] = pasos
            return plan

        # ---------------- acciones y escalamiento
        if re.search(r"\b(abre|abrir|crea|crear|genera|generar|levanta)\b.*\bticket|\bticket\b.*\b(escalamiento)\b", q):
            plan["intencion"] = "accion"
            add(_t("escalar_incidente", servicio=servicio))
        elif re.search(r"se cayo|se cayeron|esta caido|\bescal", q) and (servicio or re.search(r"incidente|caida|cayo", q)):
            add(_t("escalar_incidente", servicio=servicio))
        else:
            # ---------------- logs
            es_log = False
            ventana = {}
            m = re.search(r"entre las (\d{1,2}:\d{2}) y las (\d{1,2}:\d{2})", q)
            if m:
                dia = fecha_ref if re.search(r"\bhoy\b", q) else None
                ventana = {"desde": f"{dia} {m[1]}" if dia else m[1], "hasta": f"{dia} {m[2]}" if dia else m[2]}
            elif fecha and servicio:
                ventana = {"desde": fecha, "hasta": fecha}
            if re.search(r"incidentes? activos?|hay algun incidente|incidente ahora", q):
                es_log = True
                add(_t("logs_incidentes_activos"))
            elif re.search(r"sensor|sin senal", q) and not re.search(r"data logger", q):
                es_log = True
                add(_t("logs_incidentes_activos", tipo="sensores"))
            elif re.search(r"disponibilidad|uptime|healthcheck", q):
                es_log = True
                add(_t("logs_disponibilidad", servicio=servicio, **ventana))
            elif re.search(r"fallaron|errores|\b5xx\b|fallos|cuantos errores", q):
                es_log = True
                add(_t("logs_errores", servicio=servicio, **ventana))
            elif re.search(r"latencia|tiempo de respuesta|que tan lento", q):
                es_log = True
                add(_t("logs_latencia", servicio=servicio, **ventana))
            elif re.search(r"cuantas consultas|mas trafico|mas se usa|mas usad|usuarios distintos|cuantos usuarios|metricas de uso|"
                           r"uso del|uso de la|uso de los", q):
                es_log = True
                add(_t("logs_metricas_uso", servicio=servicio, **ventana))
            elif re.search(r"eventos (de|del) (sistema|respaldo)|respaldo", q):
                es_log = True
                add(_t("logs_eventos_sistema", servicio=servicio, **ventana))
            elif re.search(r"\bu\.[a-z]+|usuario [a-z]\.[a-z]+", q):
                es_log = True
                usuario = re.search(r"\bu\.[a-z]+", q) or re.search(r"usuario ([a-z]\.[a-z]+)", q)
                add(_t("logs_actividad_usuario", usuario=usuario.group(1) if usuario.lastindex else usuario.group(0), **ventana))
            elif re.search(r"que paso|como estuvo|como esta|como va|estado d", q) and servicio:
                es_log = True
                add(_t("logs_resumen_servicio", servicio=servicio, **ventana))

            # ---------------- precios y ejecutivo
            es_precio = bool(re.search(r"precio|convenio|descuento|ahorr|cuesta|pactad|tarifa", q))
            if re.search(r"ejecutivo", q):
                add(_t("ejecutivo_cuenta", cliente_id=cliente, fecha=fecha))
            if es_precio and not es_log:
                producto = self._producto(q)
                if re.search(r"que productos|productos tiene|lista de|catalogo", q) or (not producto and cliente):
                    add(_t("precio_listar", cliente_id=cliente))
                else:
                    add(_t("precio_consultar", cliente_id=cliente, producto=producto))

            # ---------------- circulares (tema -> herramienta)
            fe = {"fecha": fecha}
            if re.search(r"hice un pedido|pedido (hoy|el)", q) and (fecha or re.search(r"\bhoy\b", q)) and self._hora(q):
                add(_t("calcular_despacho", fecha_hora_pedido=f"{fecha or fecha_ref} {self._hora(q)}"))
            elif re.search(r"\bcorte\b|despachar|despacho", q):
                add(_t("circular_vigente", tema="corte_despacho", **fe))
            if re.search(r"(hora|horario|atiende|atienden|abre|cierra)\b.*mesa de ayuda|mesa de ayuda.*(hora|horario|atiende|sabado)", q):
                add(_t("circular_vigente", tema="horario_mesa_ayuda", **fe))
            if re.search(r"correo.*factura|factura.*correo|soporte de factura", q):
                add(_t("circular_vigente", tema="canales_soporte", servicio="facturacion", **fe))
            elif re.search(r"soporte\.ti|correo de soporte|correo.*soporte general", q):
                add(_t("circular_vigente", tema="canales_soporte", **fe))
            if re.search(r"lider de soporte|region norte", q):
                add(_t("circular_vigente", tema="equipo_soporte", **fe), _t("circular_vigente", tema="analista_region_norte", **fe))
            if re.search(r"analista.*n2|soporte n2", q):
                add(_t("circular_vigente", tema="analista_n2_erp_wms", **fe))
            if re.search(r"contrasena|seguridad de acceso|doble factor", q):
                add(_t("circular_vigente", tema="seguridad_acceso", **fe))
            if re.search(r"reclamacion|servicio al cliente|clientes.*(telefono|correo)|(telefono|correo).*clientes", q):
                add(_t("circular_vigente", tema="canales_clientes", **fe))
            if re.search(r"evento adverso|farmacovigilancia|error de medicacion|medicamento equivocado|error de dispensacion", q):
                add(_t("circular_vigente", tema="farmacovigilancia", **fe))
            if re.search(r"primera respuesta|\bans\b|tiempo de solucion|caida del wms", q):
                add(_t("circular_vigente", tema="ans", **fe))
            if re.search(r"incidentes criticos|linea.*critic", q):
                add(_t("circular_vigente", tema="linea_incidentes_criticos", **fe))
            if re.search(r"trazatest|registrar una entrega|planilla en papel", q):
                add(_t("circular_vigente", tema="registro_entregas_cadena_frio", **fe))
            if re.search(r"data logger|excursion de temperatura|\d\s*°\s*c", q):
                add(_t("circular_vigente", tema="registro_entregas_cadena_frio", **fe),
                    _t("circular_vigente", tema="precedencia_requisito_mas_exigente", **fe))
            if re.search(r"conductor|uniforme|carne", q):
                add(_t("circular_vigente", tema="uniforme_identificacion", **fe))

            # ---------------- protocolos
            secciones: list[str] = []

            def sec(*s):
                for x in s:
                    if x not in secciones:
                        secciones.append(x)
            if re.search(r"horario|recibe\b|recibir|recepcion|puedo entregar|dispensar|domicilio", q) and not re.search(r"mesa de ayuda", q):
                sec("condiciones_entrega")
            if re.search(r"agend|anticipacion|pedido minimo|tiempo maximo de entrega", q):
                sec("condiciones_entrega")
            if re.search(r"vida util|biologic|control especial|lotes|empaque", q):
                sec("requisitos_tecnicos")
            if re.search(r"multa|penalidad|retras|incumpl|indicador de oportunidad|suspender", q):
                sec("penalidades")
            if re.search(r"no conformidad|reponer|reponemos|devolucion|novedad|averia|faltante|equivocado|error de dispensacion|fuera de rango|\d\s*°\s*c", q):
                sec("devoluciones")
            if re.search(r"documento|documentacion|que (debo|debe|tengo que) llevar", q):
                sec("documentacion")
            if re.search(r"procedimiento|cargar el acta|pasos|conductor", q):
                sec("procedimiento")
            if re.search(r"con quien hablo|contacto|almacen|a quien (llamo|escribo)", q):
                sec("contactos")
            if secciones:
                add(_t("protocolo_consultar", cliente_id=cliente, secciones=",".join(secciones)))

            # ---------------- seguimiento: cliente nuevo sin tema -> repite el último tema
            if not pasos and menciones and e.get("ultimo_tema"):
                for p in e["ultimo_tema"]:
                    par = {k: v for k, v in p["parametros"].items() if k != "cliente_id"}
                    add({"herramienta": p["herramienta"], "parametros": {**par, "cliente_id": cliente}})

        # ---------------- referencia al tema anterior sin cliente nuevo («¿y los sábados?», «¿y el pedido mínimo?»):
        # repite el último tema; el cliente lo pone el código (cliente activo). Es la regla 9 del prompt del planificador.
        if not pasos and e.get("ultimo_tema") and re.match(r"^[¿\s]*y\s", q):
            for p in e["ultimo_tema"]:
                add({"herramienta": p["herramienta"],
                     "parametros": {k: v for k, v in p["parametros"].items() if k != "cliente_id"}})

        # ---------------- ambigüedad y alcance
        if not pasos and re.search(r"a que hora (cierran|abren|atienden)", q):
            plan["aclaracion"] = "¿A qué te refieres: el horario de un cliente (¿cuál?), el de un servicio o el de la Mesa de Ayuda?"
        elif not pasos and plan["intencion"] == "consulta":
            if re.search(r"farmatest|empresa|politica|colaborador|nomina|vacacion|compania", q):
                plan["razon"] = "tema interno sin fuente cargada"
            else:
                plan["intencion"] = "fuera_de_alcance"
        for i, p in enumerate(pasos, 1):
            p["id"] = f"p{i}"
            p["parametros"] = [{"nombre": k, "valor": str(v)} for k, v in p["parametros"].items()]
        plan["pasos"] = pasos
        return plan
