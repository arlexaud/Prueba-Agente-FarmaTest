"""Calendario hábil. Festivos con la librería `holidays` (país configurable; por defecto Colombia).

Convención declarada en cada respuesta que la use: día hábil = lunes a viernes no festivo; el sábado no cuenta
salvo que se configure SABADO_ES_HABIL=true. Los documentos no definen «día hábil».
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import holidays


@lru_cache(maxsize=8)
def _festivos(pais: str, desde: int, hasta: int):
    return holidays.country_holidays(pais, years=range(desde, hasta + 1), language="es")


class Calendario:
    def __init__(self, pais: str = "CO", sabado_es_habil: bool = False):
        self.pais = pais
        self.sabado_es_habil = sabado_es_habil

    def _f(self, anio: int):
        return _festivos(self.pais, anio - 1, anio + 2)

    def nombre_festivo(self, d: date) -> str | None:
        return self._f(d.year).get(d)

    def es_festivo(self, d: date) -> bool:
        return self.nombre_festivo(d) is not None

    def es_dia_habil(self, d: date) -> bool:
        if d.weekday() == 6 or self.es_festivo(d):
            return False
        return d.weekday() < 5 or self.sabado_es_habil

    def siguiente_dia_habil(self, d: date) -> date:
        x = d + timedelta(days=1)
        while not self.es_dia_habil(x):
            x += timedelta(days=1)
        return x

    def sumar_dias_habiles(self, d: date, n: int) -> date:
        x = d
        while n > 0:
            x = self.siguiente_dia_habil(x)
            n -= 1
        return x

    def convencion(self) -> str:
        sab = "el sábado cuenta como hábil" if self.sabado_es_habil else "el sábado no cuenta como día hábil"
        return (f"Día hábil: lunes a viernes sin festivos de {self.pais} ({sab}). "
                "Los documentos no definen «día hábil»; esta es la convención configurada.")
