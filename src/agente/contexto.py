"""Construcción del contexto de ejecución a partir de la configuración."""
from __future__ import annotations

from datetime import date, datetime

from .config import Config
from .conocimiento.calendario import Calendario
from .conocimiento.clientes import RegistroClientes, firmas_de_protocolos
from .conocimiento.corpus import cargar_corpus
from .herramientas.base import Contexto


def construir_contexto(config: Config, fecha_ref: date | str | None = None, verificar: bool = True) -> Contexto:
    corpus = cargar_corpus(str(config.datos_dir), verificar)
    if fecha_ref is None:
        f = config.resolver_fecha_referencia(corpus.ultimo_log.date())
    else:
        f = fecha_ref if isinstance(fecha_ref, date) else date.fromisoformat(fecha_ref)
    return Contexto(corpus=corpus, config=config, calendario=Calendario(config.pais_festivos, config.sabado_es_habil),
                    clientes=RegistroClientes(corpus.clientes, firmas_de_protocolos(corpus.protocolos)), fecha_ref=f,
                    ahora=corpus.ultimo_log)
