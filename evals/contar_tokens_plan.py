"""Cuenta, con el tokenizador del servidor local, cuántos tokens ocupa un plan con sangrías y en JSON compacto.
Sirve para estimar el ahorro de forzar JSON compacto antes de cambiar nada. Uso: python evals/contar_tokens_plan.py"""
import json

import httpx

# Plan real generado por Qwen3-4B para PRO-05 (salida literal del servidor, 223 tokens según el propio servidor).
PLAN = ('{\n  "intencion": "consulta",\n  "cliente_texto": null,\n  "clientes_texto": [],\n  "comparativa": false,\n'
        '  "fecha": "2026-12-02",\n  "pasos": [\n    {\n      "id": "p1",\n      "herramienta": "protocolo_consultar",\n'
        '      "parametros": [\n        {\n          "nombre": "cliente_id",\n          "valor": "@p1.cliente_texto"\n        },\n'
        '        {\n          "nombre": "secciones",\n          "valor": "penalidades"\n        }\n      ]\n    },\n    {\n'
        '      "id": "p2",\n      "herramienta": "circular_vigente",\n      "parametros": [\n        {\n          "nombre": "tema",\n'
        '          "valor": "penalidades"\n        },\n        {\n          "nombre": "fecha",\n          "valor": "@p2.fecha"\n'
        '        }\n      ]\n    }\n  ],\n  "aclaracion": null\n}')


def n(texto: str) -> int:
    return len(httpx.post("http://127.0.0.1:8080/tokenize", json={"content": texto}, timeout=30).json()["tokens"])


objeto = json.loads(PLAN)
compacto = json.dumps(objeto, ensure_ascii=False, separators=(",", ":"))
for nombre, texto in (("con sangrías (lo que escribió el modelo)", PLAN), ("compacto", compacto)):
    print(f"{nombre}: {n(texto)} tokens, {len(texto)} caracteres")
