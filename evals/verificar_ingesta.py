"""Verifica la salida de la ingesta (data/procesado) contra elementos INDEPENDIENTES del código de la ingesta:

  - tablas y encabezados transcritos a mano (evals/tablas_anotadas.yaml);
  - el oráculo de vigencia y el desplazamiento de evals/calculos.py (otra implementación);
  - los archivos originales (precios y logs fila por fila);
  - los hechos de texto de evals/casos_aceptacion.yaml (el texto esperado debe seguir presente tras la ingesta);
  - la reproducibilidad (dos ejecuciones dan exactamente los mismos archivos).

Uso:  python evals/verificar_ingesta.py            (verifica data/procesado)
      python evals/verificar_ingesta.py --control  (además, comprueba que detecta alteraciones inyectadas)
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(RAIZ))
import calculos as C  # noqa: E402

ORIG = RAIZ / "data" / "original"
PROC = RAIZ / "data" / "procesado"

SECCIONES_CIRCULARES = {  # transcrito a mano de los documentos
    "CI-2024-015": ["asunto", "equipo", "canales", "disposiciones"],
    "CI-2025-003": ["asunto", "s1", "s2", "s3", "s4"],
    "CI-2025-007": ["asunto", "s1", "s2", "s3", "s4", "s5"],
    "CI-2025-010": ["asunto", "s1", "s2", "s3", "s4", "s5", "s6"],
    "CI-2025-012": ["asunto", "s1", "s2", "s3", "s4"],
}
SECCIONES_PROTOCOLO = ["objetivo", "alcance", "condiciones_entrega", "documentacion", "procedimiento",
                       "requisitos_tecnicos", "devoluciones", "penalidades", "contactos"]


def col(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip()


def cargar(proc: Path, ruta: str):
    return json.loads((proc / ruta).read_text(encoding="utf-8"))


def doc(proc: Path, clave: str) -> dict:
    return cargar(proc, f"protocolos/{clave}.json" if clave.startswith("CLI") else f"circulares/{clave}.json")


def seccion(d: dict, sid: str) -> dict:
    return next(s for s in d["secciones"] if s["id"] == sid)


# ------------------------------------------------------------ desplazamiento independiente
def _fmt_num(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def _fmt_larga(iso: str) -> str:
    d = date.fromisoformat(iso)
    nombres = {v: k for k, v in C.MESES.items()}
    return f"{d.day} de {nombres[d.month]} de {d.year}"


def desplazar_texto(t: str) -> str:
    t = re.sub(r"\b\d{1,2}/\d{1,2}/\d{4}\b", lambda m: _fmt_num(C.desplazar_fecha(m[0])), t)
    return re.sub(r"\b\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4}\b",
                  lambda m: _fmt_larga(C.desplazar_fecha(col(m[0]))), t)


# ------------------------------------------------------------ comprobaciones (cada una devuelve lista de fallos)
def c_manifiesto(proc: Path) -> list[str]:
    import hashlib
    fallos = []
    m = cargar(proc, "manifiesto.json")
    for rel, suma in m["procesados"].items():
        real = hashlib.sha256((proc / rel).read_bytes()).hexdigest()
        if real != suma:
            fallos.append(f"hash distinto en {rel}")
    en_disco = {p.relative_to(proc).as_posix() for p in proc.rglob("*") if p.is_file() and p.name != "manifiesto.json"}
    if en_disco != set(m["procesados"]):
        fallos.append(f"archivos fuera del manifiesto: {sorted(en_disco ^ set(m['procesados']))}")
    esperadas = dict(l.split("  ", 1)[::-1] for l in (ORIG / "SHA256SUMS.txt").read_text(encoding="utf-8").split("\n") if l.strip())
    if {k.strip(): v for k, v in esperadas.items()} != m["originales"]:
        fallos.append("manifiesto: originales distintos de SHA256SUMS.txt")
    if m["desplazamiento_dias"] != C.DESPLAZAMIENTO_DIAS:
        fallos.append("manifiesto: desplazamiento distinto del oráculo")
    return fallos


def c_tablas(proc: Path) -> list[str]:
    fallos = []
    for t in yaml.safe_load((AQUI / "tablas_anotadas.yaml").read_text(encoding="utf-8"))["tablas"]:
        etiqueta = f"{t['doc']} {t['seccion']}"
        tablas = [x for x in seccion(doc(proc, t["doc"]), t["seccion"])["tablas"] if [col(c) for c in x["columnas"]] == [col(c) for c in t["columnas"]]]
        if len(tablas) != 1:
            fallos.append(f"{etiqueta}: no hay una tabla con las columnas esperadas")
            continue
        real = [[col(f[c]) for c in tablas[0]["columnas"]] for f in tablas[0]["filas"]]
        esperado = [[col(v) for v in fila] for fila in t["filas"]]
        if real != esperado:
            for i, (a, b) in enumerate(zip(real, esperado)):
                if a != b:
                    fallos.append(f"{etiqueta} fila {i + 1}: extraído {a} != anotado {b}")
            if len(real) != len(esperado):
                fallos.append(f"{etiqueta}: {len(real)} filas extraídas, {len(esperado)} anotadas")
    return fallos


def c_encabezados(proc: Path) -> list[str]:
    fallos = []
    anot = yaml.safe_load((AQUI / "tablas_anotadas.yaml").read_text(encoding="utf-8"))
    for cid, esp in anot["protocolos"].items():
        d, enc = doc(proc, cid), doc(proc, cid)["encabezado"]
        if d["codigo"] != esp["codigo"] or enc["version"] != esp["version"] or d["id_tributario"] != esp["id_tributario"]:
            fallos.append(f"{cid}: código/versión/ID tributario distintos")
        if enc["fecha_vigencia"] != desplazar_texto(esp["fecha_vigencia"]):
            fallos.append(f"{cid}: fecha_vigencia {enc['fecha_vigencia']} != {desplazar_texto(esp['fecha_vigencia'])}")
        if d["vigencia_documento"] != C.desplazar_fecha(esp["fecha_vigencia"]):
            fallos.append(f"{cid}: vigencia_documento ISO incorrecta")
        if enc["reemplaza_a"] != desplazar_texto(esp["reemplaza_a"]):
            fallos.append(f"{cid}: reemplaza_a {enc['reemplaza_a']!r} != {desplazar_texto(esp['reemplaza_a'])!r}")
        if [s["id"] for s in d["secciones"]] != SECCIONES_PROTOCOLO:
            fallos.append(f"{cid}: secciones {[s['id'] for s in d['secciones']]}")
    for cod, esp in anot["circulares"].items():
        d = doc(proc, cod)
        for campo, valor in esp.items():
            real = d["encabezado"].get(campo)
            if valor is None:
                if real is not None:
                    fallos.append(f"{cod}: {campo} no debería existir (hay {real!r})")
            elif real != desplazar_texto(valor):
                fallos.append(f"{cod}: {campo} {real!r} != {desplazar_texto(valor)!r}")
        iso = {"emision": "fecha_emision", "entrada_vigor": "fecha_entrada_vigor", "hasta": "vigente_hasta"}
        for k, campo in iso.items():
            esperado = C.desplazar_fecha(esp[campo]) if esp[campo] else None
            if d["vigencia"][k] != esperado:
                fallos.append(f"{cod}: vigencia.{k} {d['vigencia'][k]} != {esperado}")
        if [s["id"] for s in d["secciones"]] != SECCIONES_CIRCULARES[cod]:
            fallos.append(f"{cod}: secciones {[s['id'] for s in d['secciones']]} != {SECCIONES_CIRCULARES[cod]}")
    return fallos


def c_fechas(proc: Path) -> list[str]:
    fallos = []
    originales = C.fechas_completas_en_fuentes()
    if len(originales) != 27:
        fallos.append(f"el oráculo cuenta {len(originales)} fechas distintas, se esperaban 27")
    registro = [json.loads(l) for l in (proc / "desplazamiento.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    sust = [r for r in registro if "ubicacion" in r]
    vistas = {}
    for r in sust:
        esperado = C.desplazar_fecha(r["original"])
        nuevo = r["nuevo"]
        formato_esperado = _fmt_num(esperado) if "/" in r["original"] else _fmt_larga(esperado)
        if nuevo != formato_esperado:
            fallos.append(f"{r['archivo']} {r['ubicacion']}: {r['original']} -> {nuevo} (esperado {formato_esperado})")
        vistas[r["original"]] = nuevo
    if set(vistas) != {col(f) for f in originales}:
        fallos.append(f"fechas del registro != fechas del oráculo: {sorted(set(vistas) ^ {col(f) for f in originales})}")
    # ninguna fecha original sobrevive en los documentos procesados
    contenido = col(" ".join(p.read_text(encoding="utf-8") for p in list((proc / "protocolos").glob("*.json")) + list((proc / "circulares").glob("*.json"))))
    for f in originales:
        if col(f) in contenido and col(f) not in vistas.values():
            fallos.append(f"fecha original sin desplazar en la salida: {f}")
    if C.anios_sueltos_en_fuentes():
        fallos.append(f"años sueltos en las fuentes que el desplazamiento no mueve: {C.anios_sueltos_en_fuentes()}")
    # los códigos con año NO se tocan
    for cod in ("CI-2024-015", "CI-2025-003", "CI-2025-007", "CI-2025-010", "CI-2025-012", "LP-HUN-2024-018"):
        if cod not in contenido:
            fallos.append(f"el código {cod} desapareció o fue alterado")
    return fallos


def c_reglas(proc: Path) -> list[str]:
    fallos = []
    reglas = cargar(proc, "reglas_circulares.json")
    oraculo = {(t, c): (d, h, r) for t, c, d, h, r in C._REGLAS}
    reales = {(r["tema"], r["circular"]): r for r in reglas}
    for clave in sorted(set(oraculo) ^ set(reales)):
        fallos.append(f"regla {clave} solo existe en {'el oráculo' if clave in oraculo else 'la ingesta'}")
    for clave in sorted(set(oraculo) & set(reales)):
        d, h, rep = oraculo[clave]
        r = reales[clave]
        esperado = (C.desplazar_fecha(date.fromisoformat(d).strftime("%d/%m/%Y")),
                    C.desplazar_fecha(date.fromisoformat(h).strftime("%d/%m/%Y")) if h else None, rep)
        if (r["desde"], r["hasta"], r["reemplazada_por"]) != esperado:
            fallos.append(f"regla {clave}: ingesta {(r['desde'], r['hasta'], r['reemplazada_por'])} != oráculo {esperado}")
    return fallos


def _filas_csv(ruta: Path) -> list[dict]:
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def c_tabulares(proc: Path) -> list[str]:
    fallos = []
    if _filas_csv(proc / "precios.csv") != _filas_csv(ORIG / "estructurada" / "precios_clientes.csv"):
        fallos.append("precios.csv difiere del original")
    ori, pro = _filas_csv(ORIG / "estructurada" / "logs_aplicaciones.csv"), _filas_csv(proc / "logs.csv")
    if len(ori) != len(pro) or len(pro) != 2211:
        fallos.append(f"logs: {len(ori)} originales, {len(pro)} procesados (se esperaban 2211)")
        return fallos
    malas = 0
    for a, b in zip(ori, pro):
        esperada = C._a_desplazado(datetime.strptime(a["fecha_hora"], "%Y-%m-%d %H:%M:%S"))
        resto_igual = all(a[k] == b[k] for k in a if k != "fecha_hora")
        if b["fecha_hora"] != esperada or not resto_igual:
            malas += 1
            if malas <= 3:
                fallos.append(f"logs {a['id_log']}: {b['fecha_hora']} (esperada {esperada}) / resto_igual={resto_igual}")
    if malas:
        fallos.append(f"logs: {malas} filas distintas de lo esperado")
    if (pro[0]["fecha_hora"], pro[-1]["fecha_hora"]) != C.rango_logs():
        fallos.append(f"rango de logs {(pro[0]['fecha_hora'], pro[-1]['fecha_hora'])} != {C.rango_logs()}")
    return fallos


def c_clientes(proc: Path) -> list[str]:
    fallos = []
    cl = {c["id"]: c for c in cargar(proc, "clientes.json")}
    if sorted(cl) != [f"CLI-00{i}" for i in range(1, 6)]:
        fallos.append(f"clientes {sorted(cl)}")
        return fallos
    esperado = {"CLI-001": ("TX-900123456", {"clinicasanrafael.example"}, True),
                "CLI-002": ("TX-830987654", {"vidaplena.example"}, True),
                "CLI-003": ("TX-890456789", {"hun.example"}, True),
                "CLI-004": (None, set(), False), "CLI-005": (None, set(), False)}
    for cid, (tx, dom, prot) in esperado.items():
        c = cl[cid]
        if (c["id_tributario"], set(c["dominios_correo"]), c["tiene_protocolo"]) != (tx, dom, prot):
            fallos.append(f"{cid}: {(c['id_tributario'], c['dominios_correo'], c['tiene_protocolo'])} != {(tx, sorted(dom), prot)}")
        if C.tiene_protocolo(cid) != c["tiene_protocolo"]:
            fallos.append(f"{cid}: tiene_protocolo contradice los archivos de data/original")
    return fallos


def c_texto_de_casos(proc: Path) -> list[str]:
    """Todo hecho `origen: texto` de un protocolo o circular sigue presente (con fechas desplazadas) en la salida."""
    fallos = []
    casos = yaml.safe_load((AQUI / "casos_aceptacion.yaml").read_text(encoding="utf-8"))["casos"]
    textos = {}
    for p in list((proc / "protocolos").glob("*.json")) + list((proc / "circulares").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        # Los casos citan las filas de tabla tal como se leen en el documento (celdas seguidas o separadas por «|»);
        # se añaden esas dos formas de cada fila, con las celdas en el mismo orden.
        filas_planas = [sep.join(f.values()) for s in d["secciones"] for t in s["tablas"] for f in t["filas"] for sep in (" ", " | ")]
        textos[p.stem] = col(" ".join([" ".join(str(v) for v in d["encabezado"].values()), d["titulo"]]
                                       + [s["titulo"] + " " + s["texto"] for s in d["secciones"]] + filas_planas))
    por_prot = {"PROT-ENT-001": "CLI-001", "PROT-ENT-002": "CLI-002", "PROT-ENT-003": "CLI-003"}
    n = 0
    for caso in casos:
        for clave in ("hechos", "hechos_opcionales", "prohibido", "no_como_vigente"):
            for h in caso.get(clave) or []:
                if h.get("origen") != "texto":
                    continue
                arch = h["archivo"]
                destino = por_prot.get(arch[:12]) or (arch[:11] if arch.startswith("CI-") else None)
                if destino is None:
                    continue  # CSV u otra fuente
                n += 1
                valor = col(desplazar_texto(h["valor"]))
                if valor.casefold() not in textos[destino].casefold():
                    fallos.append(f"{caso['id']} ({clave}): «{h['valor']}» no está en {destino} procesado")
    if n < 50:
        fallos.append(f"se comprobaron solo {n} hechos de texto; se esperaban muchos más")
    print(f"      (hechos de texto comprobados contra la salida: {n})")
    return fallos


def c_coherencia(proc: Path) -> list[str]:
    """El `texto` de cada sección y sus listas estructuradas (viñetas, pasos, tablas) dicen lo mismo."""
    fallos = []
    for p in sorted(list((proc / "protocolos").glob("*.json")) + list((proc / "circulares").glob("*.json"))):
        d = json.loads(p.read_text(encoding="utf-8"))
        for s in d["secciones"]:
            texto = col(s["texto"])
            piezas = list(s["vinetas"]) + [x["texto"] for x in s["pasos"]] + [v for t in s["tablas"] for f in t["filas"] for v in f.values()]
            for pieza in piezas:
                if col(pieza) not in texto:
                    fallos.append(f"{p.stem} {s['id']}: «{col(pieza)[:60]}» está en la lista estructurada pero no en el texto")
    return fallos


def _palabras(texto: str) -> "Counter":
    from collections import Counter
    return Counter(w for w in (x.strip(",.;:()«»'\"-|{}[]") for x in re.sub(r"[\x7f\uf0b7•]", " ", texto).split()) if w)


def c_completitud(proc: Path) -> list[str]:
    """Ninguna palabra del documento original se pierde. Se extrae el original con pypdf en modo por defecto (distinto del
    modo `layout` que usa la ingesta), se desplazan sus fechas y se compara el conteo de cada palabra."""
    from pypdf import PdfReader
    fallos = []
    for ruta in sorted(p for p in (ORIG / "semantica").rglob("*") if p.is_file()):
        if ruta.suffix == ".pdf":
            bruto = "\n".join(p.extract_text() or "" for p in PdfReader(str(ruta)).pages)
        else:
            bruto = ruta.read_text(encoding="utf-8-sig")
        # Se descartan solo el pie/encabezado de página, el rótulo «FarmaTest S.A.» y las líneas «=====».
        bruto = "\n".join(l for l in bruto.split("\n")
                          if "Documento ficticio para prueba técnica" not in l and "| Página" not in l
                          and l.strip() != "FarmaTest S.A." and not re.fullmatch(r"=+", l.strip()))
        clave = re.match(r"PROT-ENT-\d{3}_(CLI-\d{3})", ruta.name)
        clave = clave[1] if clave else ruta.name[:11]
        d = doc(proc, clave)
        bruto = re.sub(r"\s+", " ", bruto)
        # Los rótulos del encabezado («Número», «Fecha de emisión»...) pasan a ser nombres de campo; se quita
        # una sola vez cada rótulo que el documento realmente tiene.
        rotulos = {"numero": "Número", "fecha_emision": "Fecha de emisión", "fecha_entrada_vigor": "Fecha de entrada en vigor",
                   "vigente_hasta": "Vigente hasta", "emitida_por": "Emitida por", "dirigida_a": "Dirigida a",
                   "modifica": "Modifica", "codigo": "Código del documento", "cliente": "Cliente", "version": "Versión",
                   "fecha_vigencia": "Fecha de vigencia", "reemplaza_a": "Reemplaza a", "responsable": "Responsable"}
        quitar = [rotulos[k] for k in d["encabezado"] if k in rotulos]
        if d["formato"] == "pdf":
            quitar += ["Campo", "Valor"]
        for r in quitar:
            bruto = re.sub(re.escape(r) + ":?", "", bruto, count=1)
        if d["formato"] == "txt":
            bruto = bruto.replace("Asunto:", "Asunto", 1).replace("Firmado,", "", 1)
        salida = " ".join(json.dumps(d, ensure_ascii=False).replace("\\n", " ").replace('\\"', '"').split())
        esperado = _palabras(desplazar_texto(bruto))
        real = _palabras(salida)
        faltan = {w: n - real[w] for w, n in esperado.items() if real[w] < n}
        if faltan:
            fallos.append(f"{clave}: palabras del original ausentes o con menos apariciones: {dict(list(faltan.items())[:8])}")
    return fallos


def c_reproducible() -> list[str]:
    from ingesta.ejecutar import ejecutar
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        ma, mb = ejecutar(Path(a)), ejecutar(Path(b))
        fallos = []
        if ma["procesados"] != mb["procesados"]:
            fallos.append("dos ejecuciones producen archivos distintos")
        if ma["procesados"] != cargar(PROC, "manifiesto.json")["procesados"]:
            fallos.append("la salida guardada en data/procesado no coincide con una ejecución nueva")
    return fallos


COMPROBACIONES = [
    ("manifiesto y hashes", c_manifiesto), ("tablas contra anotación manual", c_tablas),
    ("encabezados y secciones", c_encabezados), ("fechas desplazadas", c_fechas),
    ("reglas contra el oráculo de vigencia", c_reglas), ("precios y logs fila a fila", c_tabulares),
    ("registro de clientes", c_clientes), ("coherencia texto/tablas/listas", c_coherencia),
    ("completitud de palabras frente al original", c_completitud),
    ("hechos de texto de los casos", c_texto_de_casos)]


def ejecutar_todo(proc: Path, con_reproducibilidad: bool) -> dict[str, list[str]]:
    resultado = {}
    for nombre, fn in COMPROBACIONES:
        try:
            resultado[nombre] = fn(proc)
        except Exception as e:  # una excepción también es un fallo
            resultado[nombre] = [f"excepción {type(e).__name__}: {e}"]
    if con_reproducibilidad:
        resultado["reproducibilidad (2 ejecuciones)"] = c_reproducible()
    return resultado


def control_negativo() -> int:
    """Inyecta alteraciones en una copia y exige que cada una sea detectada por la comprobación correspondiente."""
    with tempfile.TemporaryDirectory() as t:
        copia = Path(t) / "procesado"
        shutil.copytree(PROC, copia)

        def editar(ruta: str, f):
            p = copia / ruta
            p.write_text(f(p.read_text(encoding="utf-8")), encoding="utf-8")

        alteraciones = [
            ("celda ANS alterada", "tablas contra anotación manual",
             lambda: editar("circulares/CI-2025-003.json", lambda s: s.replace('"15 minutos"', '"30 minutos"', 1))),
            ("fecha de regla alterada", "reglas contra el oráculo de vigencia",
             lambda: editar("reglas_circulares.json", lambda s: s.replace('"2026-09-07"', '"2026-09-08"', 1))),
            ("hora de log alterada", "precios y logs fila a fila",
             lambda: editar("logs.csv", lambda s: s.replace("2026-12-01 18:00:00", "2026-12-01 18:00:01", 1))),
            ("fecha de encabezado sin desplazar", "encabezados y secciones",
             lambda: editar("protocolos/CLI-001.json", lambda s: s.replace("05/09/2026", "01/02/2025", 1))),
            ("precio alterado", "precios y logs fila a fila",
             lambda: editar("precios.csv", lambda s: s.replace("11200", "11201", 1))),
            ("horario alterado en todo el protocolo", "hechos de texto de los casos",
             lambda: editar("protocolos/CLI-001.json", lambda s: s.replace("6:00 a.m. a 2:00 p.m.", "6:00 a.m. a 3:00 p.m."))),
            ("horario alterado solo en el texto, no en la tabla", "coherencia texto/tablas/listas",
             lambda: editar("protocolos/CLI-001.json", lambda s: s.replace("6:00 a.m. a 2:00 p.m.", "6:00 a.m. a 3:00 p.m.", 1))),
            ("frase borrada de un protocolo", "completitud de palabras frente al original",
             lambda: editar("protocolos/CLI-003.json", lambda s: s.replace("Un único lote por referencia en cada entrega.", ""))),
            ("archivo cambiado sin actualizar manifiesto", "manifiesto y hashes",
             lambda: editar("clientes.json", lambda s: s + " ")),
        ]
        detectadas = 0
        for nombre, comprobacion, alterar in alteraciones:
            shutil.rmtree(copia)
            shutil.copytree(PROC, copia)
            alterar()
            fn = dict(COMPROBACIONES)[comprobacion]
            try:
                fallos = fn(copia)
            except Exception as e:
                fallos = [f"excepción {e}"]
            ok = bool(fallos)
            detectadas += ok
            print(f"  [{'detectada' if ok else 'NO DETECTADA'}] {nombre}  ({comprobacion})")
        print(f"Control negativo: {detectadas}/{len(alteraciones)} alteraciones detectadas")
        return 0 if detectadas == len(alteraciones) else 1


def main() -> int:
    resultado = ejecutar_todo(PROC, con_reproducibilidad=True)
    mal = 0
    for nombre, fallos in resultado.items():
        print(f"[{'OK ' if not fallos else 'FALLA'}] {nombre}")
        for f in fallos[:12]:
            print(f"      - {f}")
        mal += bool(fallos)
    print(f"\n{len(resultado) - mal}/{len(resultado)} comprobaciones correctas")
    if "--control" in sys.argv:
        print("\nControl negativo:")
        mal += control_negativo()
    return 1 if mal else 0


if __name__ == "__main__":
    raise SystemExit(main())
