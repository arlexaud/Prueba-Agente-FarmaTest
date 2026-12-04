"""Configuración por variables de entorno. Nada de lo configurable está fijo en el código.

Identidad del agente (configurable, decisión del usuario):
    AGENTE_NOMBRE        nombre que muestran la interfaz y las respuestas (por defecto «Faro»)
    AGENTE_EMPRESA       empresa para la que trabaja el asistente (por defecto «Audifarma»)
    AGENTE_AVATAR_DIR    carpeta del avatar: un SVG por estado (reposo, pensando, verificando, alerta, esperando, duda) o una foto `avatar.jpg|png|webp` (y opcionalmente `retrato.*` para la portada). Por defecto ui/assets/avatar_faro
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ESTADOS_AVATAR = ("reposo", "pensando", "verificando", "alerta", "esperando", "duda")
PROVEEDORES = ("simulado", "local", "gemini")


def leer_env(ruta: Path = RAIZ / ".env") -> dict[str, str]:
    """Lee un archivo .env sencillo (CLAVE=valor; # comentarios; comillas opcionales). No ejecuta nada.
    Las variables ya definidas en el entorno tienen prioridad sobre el archivo."""
    valores: dict[str, str] = {}
    if not ruta.is_file():
        return valores
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        clave, valor = clave.strip(), valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        if clave.isidentifier():
            valores[clave] = valor
    return valores


def entorno_efectivo() -> dict[str, str]:
    return {**leer_env(), **os.environ}


def _ruta(valor: str | None) -> Path | None:
    """Ruta de la configuración: las relativas se resuelven desde la raíz del proyecto, no desde donde se lanzó el proceso."""
    if not valor or not valor.strip():
        return None
    p = Path(valor.strip())
    return p if p.is_absolute() else RAIZ / p


def _bool(valor: str | None, defecto: bool) -> bool:
    if valor is None or valor.strip() == "":
        return defecto
    return valor.strip().lower() in {"1", "true", "si", "sí", "yes"}


@dataclass(frozen=True)
class Config:
    # identidad
    nombre_agente: str = "Faro"
    # La empresa del enunciado es Audifarma; los anexos del reto (ficticios) dicen «FarmaTest S.A.» y se citan tal cual.
    nombre_empresa: str = "Audifarma"
    avatar_dir: Path = RAIZ / "ui" / "assets" / "avatar_faro"
    # datos
    datos_dir: Path = RAIZ / "data" / "procesado"
    # tiempo: None = fecha del último registro de logs (la «foto» de los datos); «hoy» = reloj del equipo
    fecha_referencia: str | None = None
    pais_festivos: str = "CO"
    sabado_es_habil: bool = False
    # LLM
    llm_proveedor: str = "simulado"          # simulado | local | gemini
    llm_modelo: str | None = None
    llm_base_url: str = "http://127.0.0.1:8080/v1"
    llm_api_key: str | None = field(default=None, repr=False)
    llm_timeout_s: float = 400.0     # el modelo local en CPU tarda hasta ~4 min por llamada
    # sub-agentes: reglas | llm, por dominio
    # modelo de cada proveedor, para cambiar de proveedor en la interfaz sin mezclar nombres de modelo
    # (LOCAL_MODEL, GEMINI_MODEL; LLM_MODEL vale para el proveedor de LLM_PROVIDER)
    modelos_por_proveedor: dict = field(default_factory=dict)
    subagentes: dict = field(default_factory=lambda: {"protocolos": "reglas", "circulares": "reglas",
                                                       "precios": "reglas", "logs": "reglas"})
    # grafo
    max_pasos: int = 4
    max_largo_pregunta: int = 1000
    max_reparaciones: int = 1
    # salidas
    runs_dir: Path = RAIZ / "runs"
    bandeja_salida: Path = RAIZ / "runs" / "bandeja_salida"

    @staticmethod
    def desde_entorno(env: dict | None = None) -> "Config":
        e = entorno_efectivo() if env is None else env
        sub = {d: e.get(f"SUBAGENTE_{d.upper()}", "reglas").lower() for d in ("protocolos", "circulares", "precios", "logs")}
        for d, v in sub.items():
            if v not in ("reglas", "llm"):
                raise ValueError(f"SUBAGENTE_{d.upper()} debe ser «reglas» o «llm», no {v!r}")
        proveedor = e.get("LLM_PROVIDER", "simulado").strip().lower()
        if proveedor not in PROVEEDORES:
            raise ValueError(f"LLM_PROVIDER debe ser simulado, local o gemini, no {proveedor!r}")
        modelos = {p: e[f"{p.upper()}_MODEL"].strip() for p in ("local", "gemini") if (e.get(f"{p.upper()}_MODEL") or "").strip()}
        if e.get("LLM_MODEL") and proveedor not in modelos:
            modelos[proveedor] = e["LLM_MODEL"].strip()
        return Config(
            nombre_agente=e.get("AGENTE_NOMBRE", "Faro").strip() or "Faro",
            nombre_empresa=e.get("AGENTE_EMPRESA", "Audifarma").strip() or "Audifarma",
            avatar_dir=_ruta(e.get("AGENTE_AVATAR_DIR")) or RAIZ / "ui" / "assets" / "avatar_faro",
            datos_dir=Path(e["DATOS_DIR"]) if e.get("DATOS_DIR") else RAIZ / "data" / "procesado",
            fecha_referencia=(e.get("FECHA_REFERENCIA") or None),
            pais_festivos=e.get("PAIS_FESTIVOS", "CO").strip().upper(),
            sabado_es_habil=_bool(e.get("SABADO_ES_HABIL"), False),
            llm_proveedor=proveedor,
            llm_modelo=modelos.get(proveedor),
            modelos_por_proveedor=modelos,
            llm_base_url=e.get("LLM_BASE_URL", "http://127.0.0.1:8080/v1"),
            llm_api_key=e.get("LLM_API_KEY") or e.get("GEMINI_API_KEY") or None,
            llm_timeout_s=float(e.get("LLM_TIMEOUT_S", "400")),
            subagentes=sub,
            runs_dir=Path(e["RUNS_DIR"]) if e.get("RUNS_DIR") else RAIZ / "runs",
            bandeja_salida=(Path(e["RUNS_DIR"]) if e.get("RUNS_DIR") else RAIZ / "runs") / "bandeja_salida",
        )

    def para_proveedor(self, proveedor: str) -> "Config":
        """La misma configuración con otro proveedor de LLM y SU modelo (lo usa la interfaz para cambiar de proveedor)."""
        if proveedor not in PROVEEDORES:
            raise ValueError(f"proveedor desconocido: {proveedor!r}")
        return replace(self, llm_proveedor=proveedor, llm_modelo=self.modelos_por_proveedor.get(proveedor))

    def disponibilidad(self, proveedor: str) -> tuple[bool, str]:
        """¿Se puede usar ese proveedor ahora? Devuelve (sí/no, motivo legible). No llama al modelo: el local solo se consulta
        en /health (1,5 s máximo) y Gemini solo se comprueba que haya clave."""
        if proveedor == "simulado":
            return True, "sin LLM: planificador por reglas y redacción de plantilla"
        if proveedor == "gemini":
            return (True, "clave configurada") if self.llm_api_key else (False, "falta GEMINI_API_KEY en el archivo .env")
        url = self.llm_base_url.rstrip("/").removesuffix("/v1") + "/health"
        try:
            import httpx
            r = httpx.get(url, timeout=1.5)
            # Debe ser la respuesta de llama.cpp ({"status": "ok"}), no cualquier 200: dentro del contenedor la propia
            # interfaz escucha en el puerto 8080 y respondía 200 a /health, así que «Local» aparecía disponible sin servidor.
            try:
                es_llama = r.status_code == 200 and r.json().get("status") == "ok"
            except ValueError:
                es_llama = False
            if es_llama:
                return True, "servidor local en línea"
            if r.status_code == 200:
                return False, f"en {url} responde otro servicio, no el servidor del modelo"
            return False, f"el servidor local responde {r.status_code} (¿cargando el modelo?)"
        except Exception:
            return False, "servidor local apagado: ejecute scripts\\llm_local.ps1"

    def resolver_fecha_referencia(self, ultimo_log: date) -> date:
        """«Fecha de referencia» por defecto = día del último registro de logs; `hoy` usa el reloj; o AAAA-MM-DD."""
        v = (self.fecha_referencia or "").strip().lower()
        if v in ("", "datos"):
            return ultimo_log
        if v == "hoy":
            return date.today()
        return date.fromisoformat(v)
