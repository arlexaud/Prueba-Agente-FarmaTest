"""Resolución de clientes: el LLM devuelve texto crudo y el código decide qué cliente es."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def norm(texto: str) -> str:
    """Minúsculas, sin tildes y con espacios colapsados."""
    t = unicodedata.normalize("NFD", texto.casefold())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t).strip()


@dataclass(frozen=True)
class Mencion:
    cliente_id: str
    texto: str
    posicion: int


_TIPOS = r"(?:Cl[ií]nica|Hospital|Droguer[ií]a|Aseguradora|Farmacia|Laboratorio|Centro)"
_ENTIDAD = re.compile(
    _TIPOS + r"(?:\s+(?:de|del|la|las|los|el))?(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]*)+"
    r"(?:\s+(?:de|del|la|las|los|el)(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]*)+)*")


_VACIAS = {"de", "la", "el", "los", "las", "y", "o", "a", "en", "del", "al", "por", "para", "con", "se", "que", "un", "una",
           "su", "sus", "es", "lo", "no", "si", "le", "les", "e", "u"}
_TITULOS = re.compile(r"^(q\.?\s?f\.?|ing\.?|dr\.?|dra\.?|lic\.?|sr\.?|sra\.?)\s+", re.IGNORECASE)


def trigramas(texto: str) -> set[str]:
    """Secuencias de 3 palabras con al menos 2 que no son vacías («martes y jueves», «48 horas hábiles»)."""
    p = re.findall(r"[a-z0-9ñ]+", norm(texto))
    return {" ".join(p[i:i + 3]) for i in range(len(p) - 2) if sum(w not in _VACIAS for w in p[i:i + 3]) >= 2}


def firmas_de_protocolos(protocolos: dict[str, dict]) -> dict[str, dict[str, set[str]]]:
    """Huellas de cada cliente sacadas de SU protocolo, para detectar en una respuesta datos de un cliente ajeno aunque no
    se nombre al cliente ni haya cifras: nombres de contactos, códigos (protocolo, contrato, formatos), direcciones y las
    secuencias de 3 palabras que solo aparecen en ese protocolo.

    Motivo (auditoría del 3-dic-2026): el verificador dejaba pasar «Jorge Barrios» (contacto del HUN) y «martes y jueves»
    (ventana del HUN) en una respuesta sobre la Clínica San Rafael, porque no traen el nombre del cliente ni dígitos."""
    textos = {cid: "\n".join(s["texto"] for s in p["secciones"]) for cid, p in protocolos.items()}
    tri = {cid: trigramas(t) for cid, t in textos.items()}
    palabras = {cid: set(re.findall(r"[a-z0-9ñ]+", norm(t))) for cid, t in textos.items()}
    out: dict[str, dict[str, set[str]]] = {}
    for cid, t in textos.items():
        otros = set().union(*(v for k, v in tri.items() if k != cid)) if len(tri) > 1 else set()
        # Una frase solo es huella si trae al menos una palabra que ningún otro protocolo usa («martes», «jueves» en el HUN).
        # Sin esta condición, «para medicamentos biológicos» (frase común redactada con otras palabras) se marcaba como
        # dato de San Rafael en una respuesta correcta sobre el HUN (corrida con Qwen del 3-dic-2026, PRO-04).
        propias = palabras[cid] - set().union(*(v for k, v in palabras.items() if k != cid)) - _VACIAS
        nombres = set()
        for n in re.findall(r"Nombre:\s*([^|\n]+)", t):
            n = _TITULOS.sub("", n.strip()).strip()
            nombres.add(norm(n))
            partes = norm(n).split()
            if len(partes) >= 3:
                nombres.add(" ".join(partes[:2]))
        codigos = {norm(c) for c in re.findall(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b", t)} | {norm(protocolos[cid].get("codigo") or "")}
        direcciones = {norm(d.strip()) for d in re.findall(r"(?:Avenida|Calle|Carrera|Diagonal|Transversal)\s[^,()\n]+?\d+", t)}
        distintivos = {g for g in tri[cid] - otros if set(g.split()) & propias}
        out[cid] = {"nombres": nombres, "codigos": codigos - {""}, "direcciones": direcciones, "trigramas": distintivos}
    return out


class RegistroClientes:
    def __init__(self, clientes: dict[str, dict], firmas: dict[str, dict[str, set[str]]] | None = None):
        self.clientes = clientes
        self.firmas = firmas or {}
        self._alias: list[tuple[str, str]] = []
        for cid, c in clientes.items():
            for a in {c["nombre"], *c.get("alias", [])}:
                self._alias.append((norm(a), cid))
        self._alias.sort(key=lambda x: -len(x[0]))     # primero los alias largos

    def nombre(self, cid: str) -> str:
        return self.clientes[cid]["nombre"]

    def etiqueta(self, cid: str) -> str:
        return f"{self.nombre(cid)} ({cid})"

    def menciones(self, texto: str) -> list[Mencion]:
        """Clientes mencionados en el texto, en orden de aparición y sin repetir."""
        n = norm(texto)
        libres = list(n)
        encontradas: list[Mencion] = []
        for m in re.finditer(r"\bcli-\d{3}\b", n):
            cid = m.group(0).upper()
            if cid in self.clientes:
                encontradas.append(Mencion(cid, m.group(0), m.start()))
                libres[m.start():m.end()] = " " * (m.end() - m.start())
        for alias, cid in self._alias:
            patron = re.compile(r"(?<![\w])" + re.escape(alias) + r"(?![\w])")
            for m in patron.finditer("".join(libres)):
                encontradas.append(Mencion(cid, alias, m.start()))
                libres[m.start():m.end()] = " " * (m.end() - m.start())
        vistas, salida = set(), []
        for m in sorted(encontradas, key=lambda x: x.posicion):
            if m.cliente_id not in vistas:
                vistas.add(m.cliente_id)
                salida.append(m)
        return salida

    def entidades_desconocidas(self, texto: str) -> list[str]:
        """Nombres con forma de cliente («Clínica del Sol») que no están en el registro."""
        desconocidas = []
        for m in _ENTIDAD.finditer(texto):
            frag = m.group(0).strip()
            if not self.menciones(frag):
                desconocidas.append(frag)
        return desconocidas

    def parecidos(self, texto: str) -> list[str]:
        """Clientes cuyo nombre se PARECE al texto sin coincidir («Hospital del Norte», «san rafel», «Santa Maria»).
        Cuenta palabras distintivas del nombre (no el tipo de entidad ni palabras vacías) presentes en el texto, con
        tolerancia a un error de tipeo. Sirve solo para SUGERIR en una aclaración; nunca resuelve un cliente por sí solo."""
        from difflib import SequenceMatcher
        tipos = {"clinica", "hospital", "drogueria", "aseguradora", "farmacia", "laboratorio", "centro", "salud"}
        palabras = [w for w in re.findall(r"[a-z0-9ñ]+", norm(texto)) if w not in _VACIAS]
        puntajes: list[tuple[int, str]] = []
        for cid, c in self.clientes.items():
            nombre = set(re.findall(r"[a-z0-9ñ]+", norm(c["nombre"])))
            distintivas = {w for w in nombre if w not in _VACIAS and w not in tipos}
            aciertos = sum(1 for d in distintivas
                           if any(w == d or (len(w) >= 4 and SequenceMatcher(None, w, d).ratio() >= 0.8) for w in palabras))
            tipo_coincide = bool(nombre & tipos & set(palabras))
            # Se exigen 2 señales (2 palabras distintivas, o 1 más el tipo de entidad) salvo que el nombre tenga una sola
            # palabra distintiva: «la vida útil» no debe sugerir «Vida Plena»; «Hospital del Norte» sí sugiere el HUN.
            if aciertos and aciertos + tipo_coincide >= min(2, len(distintivas)):
                puntajes.append((aciertos + tipo_coincide, cid))
        if not puntajes:
            return []
        mejor = max(p for p, _ in puntajes)
        return [cid for p, cid in sorted(puntajes, key=lambda x: (-x[0], x[1])) if p == mejor]

    def resolver(self, texto: str | None) -> list[str]:
        return [m.cliente_id for m in self.menciones(texto)] if texto else []
