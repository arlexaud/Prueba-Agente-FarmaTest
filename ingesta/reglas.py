"""Reglas de vigencia: une la relación semántica revisada por una persona (reglas_manual.yaml) con las fechas
leídas del texto de cada circular. Ninguna fecha se escribe a mano.
"""
from __future__ import annotations

import re
from datetime import date

from .comun import desplazar_date, normalizar, parsear_fecha
from .documentos import ErrorIngesta


def _seccion(doc: dict, sid: str) -> dict:
    for s in doc["secciones"]:
        if s["id"] == sid:
            return s
    raise ErrorIngesta(f"{doc['codigo']}: no existe la sección {sid!r}")


def _resolver_fecha(spec, doc: dict, contexto: str) -> tuple[date | None, str | None]:
    if spec is None:
        return None, None
    if "encabezado" in spec:
        campo = spec["encabezado"]
        valor = doc["encabezado"].get(campo)
        if not valor:
            raise ErrorIngesta(f"{contexto}: el encabezado de {doc['codigo']} no tiene «{campo}»")
        return parsear_fecha(valor), "encabezado"
    sec = _seccion(doc, spec["seccion"])
    texto = normalizar(sec["titulo"] + " " + sec["texto"])
    m = re.search(spec["patron"], texto)
    if not m:
        raise ErrorIngesta(f"{contexto}: el patrón {spec['patron']!r} no aparece en {doc['codigo']} {spec['seccion']}")
    return parsear_fecha(normalizar(m.group(1))), "seccion"


def resolver_reglas(config: dict, docs: dict[str, dict]) -> list[dict]:
    """Devuelve la lista de reglas con fechas ISO desplazadas y su origen. Falla ante cualquier inconsistencia."""
    reglas: list[dict] = []
    vistos: set[tuple[str, str]] = set()
    for tema, definicion in config["temas"].items():
        for idx, r in enumerate(definicion["reglas"], 1):
            circ = r["circular"]
            contexto = f"{tema}[{idx}] {circ}"
            if circ not in docs:
                raise ErrorIngesta(f"{contexto}: la circular no está en los documentos ingeridos")
            if (tema, circ) in vistos:
                raise ErrorIngesta(f"{contexto}: hay dos reglas de la misma circular para el mismo tema")
            vistos.add((tema, circ))
            doc = docs[circ]
            secs = [_seccion(doc, sid) for sid in r["secciones"]]
            if r.get("fragmento"):
                conjunto = normalizar(" ".join(s["texto"] + " " + s["titulo"] for s in secs))
                if not re.search(r["fragmento"], conjunto):
                    raise ErrorIngesta(f"{contexto}: el fragmento {r['fragmento']!r} no aparece en {r['secciones']}")
            desde, o_desde = _resolver_fecha(r.get("desde"), doc, contexto)
            hasta, o_hasta = _resolver_fecha(r.get("hasta"), doc, contexto)
            if desde is None:
                raise ErrorIngesta(f"{contexto}: toda regla necesita fecha de inicio")
            if hasta is not None and hasta < desde:
                raise ErrorIngesta(f"{contexto}: la fecha de fin {hasta} es anterior al inicio {desde}")
            reemplaza = r.get("reemplazada_por")
            if reemplaza:
                if reemplaza not in docs:
                    raise ErrorIngesta(f"{contexto}: reemplazada_por {reemplaza} no existe")
                mencionada = (circ in docs[reemplaza]["encabezado"].get("modifica", "")
                              or circ in " ".join(s["texto"] for s in docs[reemplaza]["secciones"]))
                if not mencionada:
                    raise ErrorIngesta(f"{contexto}: {reemplaza} no menciona a {circ}; no hay respaldo textual del reemplazo")
            reglas.append({
                "id": f"R{len(reglas) + 1:02d}", "tema": tema, "descripcion": definicion["descripcion"], "circular": circ, "secciones": r["secciones"],
                "fragmento": r.get("fragmento"),
                "desde": desplazar_date(desde).isoformat(), "hasta": desplazar_date(hasta).isoformat() if hasta else None,
                "desde_original": desde.isoformat(), "hasta_original": hasta.isoformat() if hasta else None,
                "origen_fecha": {"desde": o_desde, "hasta": o_hasta},
                "reemplazada_por": reemplaza,
                "fuente": {"archivo": doc["archivo"], "secciones": r["secciones"]},
            })
    # el reemplazo debe tener regla propia en el mismo tema (si no, no se sabría desde cuándo rige)
    claves = {(r["tema"], r["circular"]) for r in reglas}
    for r in reglas:
        if r["reemplazada_por"] and (r["tema"], r["reemplazada_por"]) not in claves:
            raise ErrorIngesta(f"{r['id']} {r['tema']}: {r['reemplazada_por']} no tiene regla en ese tema")
    # cobertura: toda sección está en alguna regla o declarada informativa
    informativas = config.get("informativas", {})
    for codigo, doc in docs.items():
        cubiertas = {sid for r in reglas if r["circular"] == codigo for sid in r["secciones"]}
        cubiertas |= set(informativas.get(codigo, []))
        sueltas = [s["id"] for s in doc["secciones"] if s["id"] not in cubiertas]
        if sueltas:
            raise ErrorIngesta(f"{codigo}: secciones sin regla ni marca informativa: {sueltas}")
        sobran = [sid for sid in cubiertas if sid not in {s["id"] for s in doc["secciones"]}]
        if sobran:
            raise ErrorIngesta(f"{codigo}: reglas que citan secciones inexistentes: {sobran}")
    return reglas


def informe_revision(config: dict, reglas: list[dict], docs: dict[str, dict]) -> str:
    """Documento para la revisión humana (H3): cada regla frente a su fuente."""
    estado = config["revision"]["estado"]
    out = ["# Revisión de reglas de vigencia (H3)", "",
           f"Estado actual: **{estado}**. Para aprobar, revise cada regla contra el texto citado y cambie `revision.estado` "
           "a `aprobada` en `data/reglas_manual.yaml` con su nombre y fecha.", "",
           "Las fechas están en el calendario DESPLAZADO; entre paréntesis, la fecha original leída del documento. "
           "Los fragmentos citados son el texto ORIGINAL (sin desplazar).", ""]
    for tema, definicion in config["temas"].items():
        out += [f"## {tema}", definicion["descripcion"], ""]
        for r in [x for x in reglas if x["tema"] == tema]:
            hasta = f"{r['hasta']} ({r['hasta_original']})" if r["hasta"] else "sin fecha de fin"
            out.append(f"- **{r['id']}** {r['circular']} · secciones {', '.join(r['secciones'])} · "
                       f"desde {r['desde']} ({r['desde_original']}) · hasta {hasta}"
                       + (f" · reemplazada por {r['reemplazada_por']}" if r["reemplazada_por"] else ""))
            for sid in r["secciones"]:
                sec = _seccion(docs[r["circular"]], sid)
                cita = sec["texto"].replace("\n", " ")
                out.append(f"  - {sid} «{sec['titulo']}»: {cita[:220]}{'…' if len(cita) > 220 else ''}")
        out.append("")
    out += ["## Puntos que requieren juicio humano", ""] + [f"- {p}" for p in config.get("puntos_de_revision", [])]
    return "\n".join(out) + "\n"
