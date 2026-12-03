"""Carga de los datos procesados por la ingesta. Se niega a arrancar si no coinciden con el manifiesto."""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path


class CorpusInvalido(Exception):
    pass


@dataclass(frozen=True)
class Regla:
    id: str
    tema: str
    descripcion: str
    circular: str
    secciones: tuple[str, ...]
    fragmento: str | None
    desde: str                     # ISO, calendario desplazado
    hasta: str | None
    reemplazada_por: str | None
    archivo: str


@dataclass(frozen=True)
class FilaLog:
    id_log: str
    dt: datetime
    servicio: str
    nivel: str
    tipo_evento: str
    operacion: str
    usuario: str
    codigo: str                    # «» en eventos de sistema
    latencia_ms: int | None
    mensaje: str


class Corpus:
    def __init__(self, ruta: Path, verificar: bool = True):
        self.ruta = Path(ruta)
        if not (self.ruta / "manifiesto.json").exists():
            raise CorpusInvalido(f"no existe {self.ruta / 'manifiesto.json'}: ejecute `python -m ingesta`")
        self.manifiesto = self._json("manifiesto.json")
        if verificar:
            self._verificar()
        self.protocolos: dict[str, dict] = {p.stem: self._json(f"protocolos/{p.name}")
                                            for p in sorted((self.ruta / "protocolos").glob("*.json"))}
        self.circulares: dict[str, dict] = {p.stem: self._json(f"circulares/{p.name}")
                                            for p in sorted((self.ruta / "circulares").glob("*.json"))}
        self.reglas: list[Regla] = [Regla(r["id"], r["tema"], r["descripcion"], r["circular"], tuple(r["secciones"]), r.get("fragmento"),
                                          r["desde"], r["hasta"], r["reemplazada_por"], r["fuente"]["archivo"])
                                    for r in self._json("reglas_circulares.json")]
        self.clientes: dict[str, dict] = {c["id"]: c for c in self._json("clientes.json")}
        self.precios: list[dict] = self._csv("precios.csv")
        for r in self.precios:
            r["precio_normal_cop"] = int(r["precio_normal_cop"])
            r["precio_convenio_cop"] = int(r["precio_convenio_cop"])
        self.logs: list[FilaLog] = [
            FilaLog(r["id_log"], datetime.strptime(r["fecha_hora"], "%Y-%m-%d %H:%M:%S"), r["servicio"], r["nivel"],
                    r["tipo_evento"], r["operacion"], r["usuario"], r["codigo_respuesta"],
                    int(r["latencia_ms"]) if r["latencia_ms"] else None, r["mensaje"])
            for r in self._csv("logs.csv")]

    # ----------------------------------------------------------------- lectura
    def _json(self, rel: str):
        return json.loads((self.ruta / rel).read_text(encoding="utf-8"))

    def _csv(self, rel: str) -> list[dict]:
        with (self.ruta / rel).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def _verificar(self) -> None:
        esperados = self.manifiesto["procesados"]
        en_disco = {p.relative_to(self.ruta).as_posix() for p in self.ruta.rglob("*")
                    if p.is_file() and p.name != "manifiesto.json"}
        if en_disco != set(esperados):
            raise CorpusInvalido(f"archivos distintos del manifiesto: {sorted(en_disco ^ set(esperados))}")
        for rel, suma in esperados.items():
            real = hashlib.sha256((self.ruta / rel).read_bytes()).hexdigest()
            if real != suma:
                raise CorpusInvalido(f"el archivo {rel} no coincide con el manifiesto (fue modificado)")

    # ----------------------------------------------------------------- utilidades
    @property
    def primer_log(self) -> datetime:
        return self.logs[0].dt

    @property
    def ultimo_log(self) -> datetime:
        return self.logs[-1].dt

    @property
    def estado_revision_reglas(self) -> str:
        return self.manifiesto.get("revision_reglas", "desconocido")

    @property
    def desplazamiento_dias(self) -> int:
        return self.manifiesto["desplazamiento_dias"]

    def servicios(self) -> list[str]:
        return sorted({f.servicio for f in self.logs})

    def protocolo_de(self, cliente_id: str) -> dict | None:
        return self.protocolos.get(cliente_id)


@lru_cache(maxsize=4)
def cargar_corpus(ruta: str, verificar: bool = True) -> Corpus:
    return Corpus(Path(ruta), verificar)
