"""Utilidades comunes de la ingesta: rutas, desplazamiento de fechas y registro de sustituciones.

La ingesta no usa LLM. Es determinista: la misma entrada produce byte a byte la misma salida.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ORIGINAL = RAIZ / "data" / "original"
PROCESADO = RAIZ / "data" / "procesado"
REGLAS_MANUAL = RAIZ / "data" / "reglas_manual.yaml"

# 581 días = 83 semanas exactas: conserva el día de la semana de cada fecha.
DESPLAZAMIENTO_DIAS = int(os.environ.get("DESPLAZAMIENTO_DIAS", "581"))

MESES = {m: i for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}
NOMBRE_MES = {i: m for m, i in MESES.items()}

# Fechas completas. Las separaciones admiten saltos de línea: «1 de\ndiciembre de 2024».
RE_FECHA_NUMERICA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
RE_FECHA_LARGA = re.compile(
    r"\b(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")\s+de\s+(\d{4})\b", re.IGNORECASE)


def sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def normalizar(texto: str) -> str:
    """NFC y espacios en blanco colapsados. No cambia el contenido."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", texto)).strip()


def parsear_fecha(texto: str) -> date:
    """'05/05/2025' o '5 de mayo de 2025' (con cualquier espacio en blanco) -> date. Falla si no reconoce el formato."""
    t = texto.strip()
    m = RE_FECHA_NUMERICA.fullmatch(t)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    m = RE_FECHA_LARGA.fullmatch(t)
    if m:
        return date(int(m[3]), MESES[m[2].lower()], int(m[1]))
    raise ValueError(f"formato de fecha no reconocido: {texto!r}")


def desplazar_date(d: date, dias: int | None = None) -> date:
    return d + timedelta(days=DESPLAZAMIENTO_DIAS if dias is None else dias)


def iso_desplazada(texto_fecha: str) -> str:
    return desplazar_date(parsear_fecha(texto_fecha)).isoformat()


@dataclass
class RegistroDesplazamiento:
    """Anota cada fecha sustituida: dónde estaba, qué decía y qué dice ahora."""
    sustituciones: list[dict] = field(default_factory=list)
    resumenes: list[dict] = field(default_factory=list)

    def desplazar_texto(self, texto: str, archivo: str, ubicacion: str) -> str:
        """Reemplaza cada fecha completa del texto conservando su formato (numérico o «d de mes de aaaa»)."""

        def numerica(m: re.Match) -> str:
            nueva = desplazar_date(date(int(m[3]), int(m[2]), int(m[1])))
            salida = f"{nueva.day:02d}/{nueva.month:02d}/{nueva.year}"
            self._anotar(archivo, ubicacion, m[0], salida)
            return salida

        def larga(m: re.Match) -> str:
            nueva = desplazar_date(date(int(m[3]), MESES[m[2].lower()], int(m[1])))
            salida = f"{nueva.day} de {NOMBRE_MES[nueva.month]} de {nueva.year}"
            self._anotar(archivo, ubicacion, re.sub(r"\s+", " ", m[0]), salida)
            return salida

        return RE_FECHA_LARGA.sub(larga, RE_FECHA_NUMERICA.sub(numerica, texto))

    def _anotar(self, archivo: str, ubicacion: str, original: str, nuevo: str) -> None:
        self.sustituciones.append(
            {"archivo": archivo, "ubicacion": ubicacion, "original": original, "nuevo": nuevo})

    def resumen_columna(self, archivo: str, columna: str, filas: int, primero: str, ultimo: str,
                        nuevo_primero: str, nuevo_ultimo: str) -> None:
        self.resumenes.append({
            "archivo": archivo, "columna": columna, "filas": filas,
            "original": f"{primero} .. {ultimo}", "nuevo": f"{nuevo_primero} .. {nuevo_ultimo}"})

    def fechas_distintas(self) -> dict[str, str]:
        """original normalizado -> nuevo (una sola entrada por fecha distinta)."""
        vistas: dict[str, str] = {}
        for s in self.sustituciones:
            previo = vistas.setdefault(s["original"], s["nuevo"])
            assert previo == s["nuevo"], f"misma fecha con dos resultados: {s}"
        return vistas


def desplazar_estructura(obj, registro: RegistroDesplazamiento, archivo: str, ruta: str = ""):
    """Copia profunda de dicts/listas/strings aplicando el desplazamiento a cada texto.
    Las claves no se tocan. `ruta` queda en el registro para poder auditar la sustitución."""
    if isinstance(obj, str):
        return registro.desplazar_texto(obj, archivo, ruta)
    if isinstance(obj, list):
        return [desplazar_estructura(v, registro, archivo, f"{ruta}[{i}]") for i, v in enumerate(obj)]
    if isinstance(obj, dict):
        return {k: desplazar_estructura(v, registro, archivo, f"{ruta}.{k}" if ruta else k) for k, v in obj.items()}
    return obj
