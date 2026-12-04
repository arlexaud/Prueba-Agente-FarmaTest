"""Lista los modelos de Gemini disponibles para la clave del .env que admiten generateContent.
No gasta cuota de generación (solo consulta el catálogo). Nunca imprime la clave.

    python evals/listar_modelos_gemini.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.stdout.reconfigure(encoding="utf-8")

from google import genai  # noqa: E402

from agente.config import Config  # noqa: E402

cliente = genai.Client(api_key=Config.desde_entorno().llm_api_key)
for m in cliente.models.list():
    acciones = getattr(m, "supported_actions", None) or []
    if "generateContent" in acciones and "gemini" in m.name:
        print(m.name.removeprefix("models/"), "|", getattr(m, "display_name", ""))
