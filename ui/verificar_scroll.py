"""Prueba en el navegador (Playwright + Edge): tras cada respuesta, ¿se ven sin desplazar a mano la última pregunta y la
caja de chat? Uso: python ui/verificar_scroll.py http://127.0.0.1:8502 CARPETA "pregunta 1" "pregunta 2" ..."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

url, salida, *preguntas = sys.argv[1:]
Path(salida).mkdir(parents=True, exist_ok=True)
fallos = 0
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(url)
    pg.wait_for_selector("[data-testid=stSidebar]", timeout=60000)
    pg.wait_for_timeout(3000)
    for i, q in enumerate(preguntas, 1):
        n = pg.locator(".msg-agente .card .quien").count()
        chat = pg.frame_locator('iframe[title*="controles_faro"]').last
        chat.locator("#t").wait_for(state="visible", timeout=15000)
        chat.locator("#t").fill(q)
        chat.locator("#t").press("Enter")
        pg.wait_for_function(f"document.querySelectorAll('.msg-agente .card .quien').length > {n}", timeout=60000)
        pg.wait_for_timeout(2500)              # tiempo para el desplazamiento suave
        r = pg.evaluate("""() => {
            const alto = window.innerHeight;
            const u = [...document.querySelectorAll('.msg-user')].pop().getBoundingClientRect();
            const c = [...document.querySelectorAll('iframe[title*="controles_faro"]')].pop().getBoundingClientRect();
            const a = [...document.querySelectorAll('.msg-agente')].pop().getBoundingClientRect();
            return {alto, preg_arriba: Math.round(u.top), preg_abajo: Math.round(u.bottom), caja_arriba: Math.round(c.top),
                    caja_abajo: Math.round(c.bottom), resp_arriba: Math.round(a.top)};
        }""")
        ok = 0 <= r["preg_arriba"] and r["preg_abajo"] <= r["alto"] and r["caja_abajo"] <= r["alto"] + 2 and r["caja_arriba"] >= 0 \
            and r["resp_arriba"] < r["caja_arriba"]
        fallos += not ok
        print(f"[{'OK ' if ok else 'FALLA'}] pregunta {i}: {r}")
        pg.screenshot(path=str(Path(salida) / f"{i:02d}.png"))
    b.close()
print(f"{len(preguntas) - fallos}/{len(preguntas)} con la pregunta, el inicio de la respuesta y la caja a la vista")
sys.exit(1 if fallos else 0)
