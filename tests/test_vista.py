"""Avatar configurable: foto única, SVG por estado o avatar por defecto; y escape del HTML de la interfaz."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "ui"))

import vista  # noqa: E402
from agente.config import Config  # noqa: E402
from agente.modelos import Respuesta  # noqa: E402


def test_por_defecto_se_usa_la_foto_de_faro():
    cfg = Config.desde_entorno({})
    assert cfg.avatar_dir == RAIZ / "ui" / "assets" / "avatar_faro"
    uri, es_foto = vista.avatar_uri(str(cfg.avatar_dir), "pensando", "Faro")
    assert es_foto and uri.startswith("data:image/jpeg;base64,")
    assert (cfg.avatar_dir / "avatar.jpg").stat().st_size < 60_000       # se incrusta en cada tarjeta: debe ser liviano
    img = vista.img_avatar(cfg.avatar_dir, "pensando", "Faro")
    assert 'class="av-foto av-pensando"' in img
    assert vista.retrato_uri(str(cfg.avatar_dir)).startswith("data:image/jpeg")


def test_la_carpeta_de_svg_sigue_disponible_y_es_relativa_a_la_raiz():
    cfg = Config.desde_entorno({"AGENTE_AVATAR_DIR": "ui/assets/avatar"})
    assert cfg.avatar_dir == RAIZ / "ui" / "assets" / "avatar"
    uri, es_foto = vista.avatar_uri(str(cfg.avatar_dir), "alerta", "Faro")
    assert not es_foto and uri.startswith("data:image/svg+xml")
    assert "av-foto" not in vista.img_avatar(cfg.avatar_dir, "alerta", "Faro")


def test_sin_avatar_se_usa_la_inicial(tmp_path):
    uri, es_foto = vista.avatar_uri(str(tmp_path), "reposo", "Oper")
    assert not es_foto and uri.startswith("data:image/svg+xml")
    assert vista.retrato_uri(str(tmp_path)) is None
    assert "Avatar de Oper" in vista.img_retrato(tmp_path, "Oper")


def test_el_texto_de_la_respuesta_se_escapa():
    r = Respuesta(comportamiento="respuesta", texto="<script>alert(1)</script> **ok** [E1]", fecha_referencia="2026-12-02")
    h = vista.tarjeta_agente("Faro", r, RAIZ / "ui" / "assets" / "avatar_faro")
    assert "<script>" not in h and "&lt;script&gt;" in h and "<b>ok</b>" in h
