"""Verifica los casos de aceptación contra las fuentes. No usa LLM.

Para cada caso comprueba que:
- los hechos, hechos opcionales y hechos prohibidos con `origen: texto` aparecen literales en el documento indicado;
- los que tienen `origen: calculo` coinciden con el resultado de `calculos.py`;
- la estructura es coherente (ids únicos, comportamiento válido, requisitos existentes, prefijo = categoría).

Uso:  python evals/verificar_casos.py          (código de salida 0 si todo coincide, 1 si hay discrepancias)
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import calculos  # noqa: E402

RAIZ = AQUI.parent
PREFIJOS = {"protocolos": "PRO", "circulares": "CIR", "precios": "PRE", "logs": "LOG", "cruces": "CRU", "robustez": "ROB",
            "conversacion": "CON"}
SECCIONES = ("hechos", "hechos_opcionales", "prohibido", "no_como_vigente", "fuente_esperada", "premisas")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", str(t)).strip()


def _igual(obtenido, esperado) -> bool:
    if isinstance(obtenido, tuple):
        obtenido = list(obtenido)
    if isinstance(obtenido, float) or isinstance(esperado, float):
        try:
            return abs(float(obtenido) - float(esperado)) < 0.005
        except (TypeError, ValueError):
            return False
    return obtenido == esperado


def verificar_item(item: dict, textos: dict[str, str]) -> str | None:
    """Devuelve None si coincide o un mensaje con la discrepancia."""
    origen = item.get("origen")
    if origen == "texto":
        clave = [n for n in textos if n.startswith(item["archivo"])]
        if len(clave) != 1:
            return f"archivo «{item['archivo']}» no identifica un único documento ({clave})"
        return None if _norm(item["valor"]) in textos[clave[0]] else f"no aparece literal en {clave[0]}: «{item['valor']}»"
    if origen == "calculo":
        fn = getattr(calculos, item["fn"], None)
        if fn is None:
            return f"función inexistente en calculos.py: {item['fn']}"
        try:
            obtenido = fn(*item.get("args", []))
        except Exception as exc:  # noqa: BLE001 - se reporta como discrepancia
            return f"{item['fn']}{tuple(item.get('args', []))} lanzó {type(exc).__name__}: {exc}"
        if not _igual(obtenido, item["valor"]):
            return f"{item['fn']}{tuple(item.get('args', []))} = {obtenido!r}, esperado {item['valor']!r}"
        return None
    return f"origen desconocido: {origen!r}"


def main() -> int:
    datos = yaml.safe_load((AQUI / "casos_aceptacion.yaml").read_text(encoding="utf-8"))
    casos = datos["casos"]
    textos = calculos._textos_fuentes()
    requisitos_doc = set(re.findall(r"\b(R[FN]F?-\d{2})\b", (RAIZ / "docs" / "requisitos.md").read_text(encoding="utf-8")))
    requisitos_doc |= set(re.findall(r"\b(RNF-\d{2})\b", (RAIZ / "docs" / "requisitos.md").read_text(encoding="utf-8")))
    fallos: list[str] = []
    verificados = Counter()

    ids = [c["id"] for c in casos]
    for repetido in {i for i in ids if ids.count(i) > 1}:
        fallos.append(f"{repetido}: id repetido")
    for c in casos:
        cid = c["id"]
        if c.get("comportamiento") not in datos["comportamientos"]:
            fallos.append(f"{cid}: comportamiento inválido {c.get('comportamiento')!r}")
        if not cid.startswith(PREFIJOS.get(c.get("categoria"), "?")):
            fallos.append(f"{cid}: el prefijo no corresponde a la categoría {c.get('categoria')!r}")
        for r in c.get("requisitos", []):
            if r not in requisitos_doc:
                fallos.append(f"{cid}: requisito {r} no existe en docs/requisitos.md")
        if c["comportamiento"] == "respuesta" and not (c.get("hechos") or c.get("fuente_esperada")):
            fallos.append(f"{cid}: un caso de respuesta debe tener hechos o fuente esperada")
        if not (c.get("hechos") or c.get("fuente_esperada") or c.get("premisas") or c.get("exige")):
            fallos.append(f"{cid}: sin nada que evaluar")
        for seccion in SECCIONES:
            for item in c.get(seccion, []) or []:
                error = verificar_item(item, textos)
                verificados[(seccion, item["origen"])] += 1
                if error:
                    fallos.append(f"{cid} [{seccion}]: {error}")

    # Datos que sustentan RF-15 (desplazamiento de fechas)
    fechas = calculos.fechas_completas_en_fuentes()
    if len(fechas) != 27:
        fallos.append(f"datos: se esperaban 27 fechas completas distintas en las fuentes y hay {len(fechas)}")
    for f in fechas:
        try:
            calculos.desplazar_fecha(f)
        except ValueError as exc:
            fallos.append(f"datos: la fecha «{f}» no se puede desplazar ({exc})")
    for s in calculos.anios_sueltos_en_fuentes():
        fallos.append(f"datos: año suelto que el desplazamiento no movería: {s}")
    if "1 de diciembre de 2024" not in fechas:
        fallos.append("datos: no se detectó la fecha partida en dos líneas «1 de diciembre de 2024»")

    por_cat = Counter(c["categoria"] for c in casos)
    print(f"Casos: {len(casos)}  |  por categoría: {dict(por_cat)}")
    print(f"Criticidad alta: {sum(c['criticidad'] == 'alta' for c in casos)}  |  media: {sum(c['criticidad'] == 'media' for c in casos)}")
    print(f"Comportamientos: {dict(Counter(c['comportamiento'] for c in casos))}")
    print(f"Fechas completas en las fuentes: {len(fechas)} (todas desplazables); años sueltos sin desplazar: "
          f"{len(calculos.anios_sueltos_en_fuentes())}")
    print(f"Casos con rúbrica cualitativa (`exige`): {sum(1 for c in casos if c.get('exige'))}")
    total = sum(verificados.values())
    print(f"Elementos verificados contra la fuente: {total}  "
          f"(texto literal: {sum(v for (s, o), v in verificados.items() if o == 'texto')}, "
          f"cálculo: {sum(v for (s, o), v in verificados.items() if o == 'calculo')})")
    if fallos:
        print(f"\nDISCREPANCIAS ({len(fallos)}):")
        for f in fallos:
            print("  -", f)
        return 1
    print("\nTodos los casos coinciden con las fuentes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
