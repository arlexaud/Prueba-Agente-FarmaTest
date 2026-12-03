"""Diagnóstico: qué recursos JS de Streamlit no llegan al navegador en este equipo (p. ej., bloqueados por el antivirus).
Uso:  python ui/diagnostico_red.py http://127.0.0.1:8766"""
import sys

from playwright.sync_api import sync_playwright

url = sys.argv[1]
fallos = []
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.on("requestfailed", lambda r: fallos.append(f"FALLÓ {r.url.rsplit('/', 1)[-1]}: {r.failure}"))
    pg.on("response", lambda r: fallos.append(f"HTTP {r.status} {r.url.rsplit('/', 1)[-1]}") if r.status >= 400 else None)
    pg.goto(url)
    pg.wait_for_timeout(9000)
    b.close()
print("\n".join(sorted(set(fallos))) or "sin fallos de red")
