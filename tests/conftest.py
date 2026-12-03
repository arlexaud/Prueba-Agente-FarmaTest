import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
for p in (RAIZ / "src", RAIZ / "evals", RAIZ):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agente.config import Config  # noqa: E402
from agente.conocimiento.corpus import cargar_corpus  # noqa: E402


@pytest.fixture(scope="session")
def config():
    return Config.desde_entorno({})


@pytest.fixture(scope="session")
def corpus(config):
    return cargar_corpus(str(config.datos_dir))
