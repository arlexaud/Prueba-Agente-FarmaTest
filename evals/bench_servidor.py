"""Velocidad del servidor llama.cpp con un texto fijo: lectura del prompt y generación, en tokens por segundo.
Desactiva la caché de prompts (cache_prompt=false) para medir siempre en frío. Usa la mitad inicial del prompt del
planificador (~1.400 tokens) para que cada medición tarde menos.
Uso:  python evals/bench_servidor.py "etiqueta de la configuración"   (servidor en http://127.0.0.1:8080)"""
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agente.nodos.planificar import sistema_planificador  # noqa: E402

texto = sistema_planificador()
texto = texto[: len(texto) // 2]
cuerpo = {"prompt": texto, "n_predict": 48, "temperature": 0, "cache_prompt": False}
t = time.perf_counter()
r = httpx.post("http://127.0.0.1:8080/completion", json=cuerpo, timeout=900).json()
tim = r["timings"]
salida = {"etiqueta": sys.argv[1], "tokens_prompt": tim["prompt_n"], "lectura_tok_s": round(tim["prompt_per_second"], 1),
          "tokens_generados": tim["predicted_n"], "generacion_tok_s": round(tim["predicted_per_second"], 2),
          "total_s": round(time.perf_counter() - t, 1)}
print(json.dumps(salida, ensure_ascii=False))
with (Path(__file__).resolve().parent / "bench_servidor.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps(salida, ensure_ascii=False) + "\n")
