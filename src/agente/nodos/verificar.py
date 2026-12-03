"""Nodo «verificar»: comprobaciones DETERMINISTAS sobre el texto redactado. Ningún LLM interviene.

1. citas: todo [E#] existe, y hay al menos una si hay evidencias;
2. aislamiento: el texto no menciona (nombre, código, ID tributario, dominio de correo) a clientes ajenos a la consulta;
3. cifras: todo número, hora, monto, extensión o teléfono del texto está en alguna evidencia o en la pregunta;
4. correos: todo correo del texto está en alguna evidencia;
5. vigencia: si una circular no está vigente, el texto lo dice;
6. calendario: si se usó el calendario hábil, la convención quedó declarada.
Es estricto a propósito: un falso positivo cuesta una reparación; un falso negativo, un dato inventado en una respuesta.
"""
from __future__ import annotations

import re

from ..conocimiento.clientes import RegistroClientes, norm
from ..modelos import Evidencia, Verificacion

RE_CITA = re.compile(r"\[(E\d+)\]")
RE_NUM = re.compile(r"\d+(?:[.,:/\-]\d+)*")
RE_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
FRASES_SIN_VIGENTE = ("no hay una circular vigente", "no hay circular vigente", "no hay ninguna circular vigente")


def _digitos(tok: str) -> str:
    return re.sub(r"\D", "", tok)


def _tokens(texto: str) -> set[str]:
    """Dígitos de cada número y de sus componentes: «2026-12-02» aporta 20261202, 2026, 12 y 02."""
    out: set[str] = set()
    for m in RE_NUM.finditer(texto):
        t = m.group(0)
        out.add(_digitos(t))
        out.update(_digitos(p) for p in re.split(r"[.,:/\-]", t) if p)
    return out


def _sin_marcas(texto: str) -> str:
    texto = RE_CITA.sub(" ", texto)
    return re.sub(r"(?m)^\s*\d{1,2}[.)]\s", " ", texto)             # numeración de listas


def _pool(evidencias: list[Evidencia], extra: list[str]) -> tuple[set[str], set[str]]:
    textos = list(extra)
    for e in evidencias:
        textos += [e.titulo, e.texto, str(e.datos)]
        if e.vigencia:
            textos += [e.vigencia.desde or "", e.vigencia.hasta or "", e.vigencia.nota or ""]
    numeros: set[str] = set()
    correos: set[str] = set()
    for t in textos:
        numeros |= _tokens(t)
        correos |= {c.lower() for c in RE_CORREO.findall(t)}
    return numeros, correos


def clientes_ajenos(texto: str, permitidos: set[str], reg: RegistroClientes) -> list[str]:
    """Clientes (ids) que el texto menciona y que no pertenecen a la consulta."""
    n = norm(texto)
    ajenos = []
    for cid, c in reg.clientes.items():
        if cid in permitidos:
            continue
        huellas = [cid.lower(), (c.get("id_tributario") or "").lower()] + [norm(a) for a in {c["nombre"], *c.get("alias", [])}]
        huellas += ["@" + d for d in c.get("dominios_correo", [])]
        for h in huellas:
            if h and re.search(r"(?<![\w])" + re.escape(h) + r"(?![\w])", n if "@" not in h else texto.lower()):
                ajenos.append(cid)
                break
    return ajenos


def verificar(texto: str, evidencias: list[Evidencia], permitidos: set[str], reg: RegistroClientes, pregunta: str, fecha_ref: str,
              hay_sin_vigente: bool, usa_calendario: bool, notas: list[str], extra: list[str] | None = None) -> Verificacion:
    """`extra`: textos generados por el CÓDIGO (mensajes de las herramientas, etiquetas de clientes del registro) que también
    respaldan cifras. Nunca se incluye texto generado por el LLM."""
    chequeos: list[dict] = []

    def reg_chequeo(nombre: str, ok: bool, detalle: str = "") -> None:
        chequeos.append({"nombre": nombre, "ok": ok, "detalle": detalle})

    ids = {e.id for e in evidencias}
    citadas = RE_CITA.findall(texto)
    inexistentes = sorted({c for c in citadas if c not in ids})
    reg_chequeo("citas válidas", not inexistentes and (bool(citadas) or not evidencias),
                f"citas inexistentes: {inexistentes}" if inexistentes else ("sin ninguna cita" if evidencias and not citadas else ""))

    ajenos = clientes_ajenos(texto, permitidos, reg)
    reg_chequeo("sin datos de otros clientes", not ajenos, f"menciona a {', '.join(ajenos)}" if ajenos else "")

    numeros, correos = _pool(evidencias, [pregunta, fecha_ref] + list(extra or []))
    sueltos = []
    for m in RE_NUM.finditer(_sin_marcas(texto)):
        t = m.group(0)
        comp = [_digitos(p) for p in re.split(r"[.,:/\-]", t) if p]
        if _digitos(t) in numeros or all(c in numeros for c in comp):
            continue
        sueltos.append(t)
    reg_chequeo("cifras respaldadas por la evidencia", not sueltos, f"sin respaldo: {sueltos[:6]}" if sueltos else "")

    sin_respaldo = sorted({c for c in RE_CORREO.findall(texto) if c.lower() not in correos})
    reg_chequeo("correos respaldados por la evidencia", not sin_respaldo, f"sin respaldo: {sin_respaldo}" if sin_respaldo else "")

    if hay_sin_vigente:
        dice = any(f in texto.lower() for f in FRASES_SIN_VIGENTE)
        reg_chequeo("declara que no hay circular vigente", dice, "" if dice else "una circular consultada no está vigente y el texto no lo dice")

    if usa_calendario:
        dice = any("Día hábil" in n for n in notas)
        reg_chequeo("declara la convención de día hábil", dice, "" if dice else "falta la convención del calendario")

    fallos = [f"{c['nombre']}: {c['detalle']}".rstrip(": ") for c in chequeos if not c["ok"]]
    return Verificacion(ok=not fallos, chequeos=chequeos, fallos=fallos)
