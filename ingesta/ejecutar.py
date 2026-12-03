"""Orquestador de la ingesta: `python -m ingesta`.

Lee data/original (intacto), escribe data/procesado y falla si algo no cuadra.
Determinista: no usa LLM, ni reloj, ni azar. Dos ejecuciones producen archivos idénticos.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

from . import comun
from .comun import ORIGINAL, PROCESADO, RAIZ, REGLAS_MANUAL, RegistroDesplazamiento, sha256_archivo
from .documentos import ErrorIngesta, estructurar_pdf, estructurar_txt, validar_circular, validar_protocolo
from .reglas import informe_revision, resolver_reglas
from .tabulares import construir_clientes, ingerir_logs, ingerir_precios


def _json(ruta: Path, objeto) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(objeto, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _verificar_originales() -> dict[str, str]:
    """Los anexos deben coincidir con SHA256SUMS.txt; si no, no se ingiere nada."""
    esperados = {}
    for linea in (ORIGINAL / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        if linea.strip():
            suma, nombre = linea.split("  ", 1)
            esperados[nombre.strip()] = suma
    reales = {}
    for ruta in sorted(ORIGINAL.rglob("*")):
        if ruta.is_file() and ruta.name != "SHA256SUMS.txt":
            reales[ruta.relative_to(ORIGINAL).as_posix()] = sha256_archivo(ruta)
    if reales != esperados:
        dif = sorted(set(reales.items()) ^ set(esperados.items()))
        raise ErrorIngesta(f"los anexos no coinciden con SHA256SUMS.txt: {dif}")
    return reales


def _fecha_iso(texto: str | None) -> str | None:
    return comun.iso_desplazada(texto) if texto else None


def ejecutar(salida: Path = PROCESADO) -> dict:
    config = yaml.safe_load(REGLAS_MANUAL.read_text(encoding="utf-8"))
    originales = _verificar_originales()
    registro = RegistroDesplazamiento()

    # ---- circulares (originales, sin desplazar)
    circulares: dict[str, dict] = {}
    for ruta in sorted((ORIGINAL / "semantica" / "circulares").iterdir()):
        codigo = re.match(r"(CI-\d{4}-\d{3})_", ruta.name)[1]
        titulos = config["documentos"][codigo]["secciones_sin_numero"]
        doc = estructurar_pdf(ruta, titulos) if ruta.suffix == ".pdf" else estructurar_txt(ruta)
        circulares[codigo] = validar_circular(doc, codigo, titulos)
        doc["sha256_original"] = originales[ruta.relative_to(ORIGINAL).as_posix()]
        enc = doc["encabezado"]
        doc["vigencia"] = {"emision": _fecha_iso(enc.get("fecha_emision")),
                           "entrada_vigor": _fecha_iso(enc.get("fecha_entrada_vigor")),
                           "hasta": _fecha_iso(enc.get("vigente_hasta"))}

    # ---- protocolos
    protocolos: dict[str, dict] = {}
    for ruta in sorted((ORIGINAL / "semantica" / "protocolos").iterdir()):
        m = re.match(r"(PROT-ENT-\d{3})_(CLI-\d{3})_", ruta.name)
        doc = validar_protocolo(estructurar_pdf(ruta, {}), m[1], m[2])
        doc["sha256_original"] = originales[ruta.relative_to(ORIGINAL).as_posix()]
        doc["vigencia_documento"] = _fecha_iso(doc["encabezado"].get("fecha_vigencia"))
        contactos = next(s for s in doc["secciones"] if s["id"] == "contactos")["tablas"]
        doc["contactos"] = contactos[0]["filas"] if contactos else []
        protocolos[m[2]] = doc

    # ---- reglas (se leen de los textos ORIGINALES y luego se desplazan)
    reglas = resolver_reglas(config, circulares)
    revision = informe_revision(config, reglas, circulares)
    tabla_ejecutivos = next(s for s in circulares["CI-2025-010"]["secciones"] if s["id"] == "s4")["tablas"][0]["filas"]
    clientes = construir_clientes(ORIGINAL / "estructurada" / "precios_clientes.csv", protocolos, tabla_ejecutivos)

    # ---- escritura: todo texto de los documentos pasa por el desplazamiento
    for cid, doc in sorted(protocolos.items()):
        _json(salida / "protocolos" / f"{cid}.json", comun.desplazar_estructura(doc, registro, doc["archivo"]))
    for codigo, doc in sorted(circulares.items()):
        _json(salida / "circulares" / f"{codigo}.json", comun.desplazar_estructura(doc, registro, doc["archivo"]))
    _json(salida / "reglas_circulares.json", reglas)
    _json(salida / "clientes.json", comun.desplazar_estructura(clientes, registro, "clientes"))
    (salida / "revision_reglas.md").write_text(revision, encoding="utf-8", newline="\n")

    info_precios = ingerir_precios(ORIGINAL / "estructurada" / "precios_clientes.csv", salida / "precios.csv")
    info_logs = ingerir_logs(ORIGINAL / "estructurada" / "logs_aplicaciones.csv", salida / "logs.csv", registro)

    # ---- registro de sustituciones
    with (salida / "desplazamiento.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for s in registro.sustituciones:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
        for r in registro.resumenes:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- manifiesto (sin marcas de tiempo, para que dos ejecuciones sean idénticas)
    procesados = {p.relative_to(salida).as_posix(): sha256_archivo(p)
                  for p in sorted(salida.rglob("*")) if p.is_file() and p.name != "manifiesto.json"}
    manifiesto = {
        "version": 1,
        "desplazamiento_dias": comun.DESPLAZAMIENTO_DIAS,
        "originales": originales,
        "procesados": procesados,
        "conteos": {
            "protocolos": len(protocolos), "circulares": len(circulares), "reglas": len(reglas),
            "clientes": len(clientes), "fechas_sustituidas": len(registro.sustituciones),
            "fechas_distintas": len(registro.fechas_distintas()), "precios": info_precios, "logs": info_logs},
        "revision_reglas": config["revision"]["estado"],
    }
    _json(salida / "manifiesto.json", manifiesto)
    return manifiesto


def main() -> int:
    try:
        m = ejecutar()
    except ErrorIngesta as e:
        print(f"INGESTA FALLIDA: {e}", file=sys.stderr)
        return 1
    c = m["conteos"]
    print(f"Ingesta correcta. Desplazamiento: +{m['desplazamiento_dias']} días.")
    print(f"  protocolos {c['protocolos']} · circulares {c['circulares']} · reglas {c['reglas']} · clientes {c['clientes']}")
    print(f"  fechas sustituidas {c['fechas_sustituidas']} ({c['fechas_distintas']} distintas)")
    print(f"  precios {c['precios']['filas']} filas · logs {c['logs']['filas']} filas ({c['logs']['desde']} → {c['logs']['hasta']})")
    print(f"  revisión de reglas: {m['revision_reglas']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
