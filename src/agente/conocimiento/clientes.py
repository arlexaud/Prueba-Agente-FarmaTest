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


class RegistroClientes:
    def __init__(self, clientes: dict[str, dict]):
        self.clientes = clientes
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

    def resolver(self, texto: str | None) -> list[str]:
        return [m.cliente_id for m in self.menciones(texto)] if texto else []
