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
        n = pg.locator(".msg-agente:not(.pensando) .card .quien").count()
        chat = pg.frame_locator('iframe[title*="controles_faro"]').last
        chat.locator("#t").wait_for(state="visible", timeout=15000)
        chat.locator("#t").fill(q)
        chat.locator("#t").press("Enter")
        # mientras el agente piensa: ¿se ven la pregunta recién enviada y la tarjeta «Consultando las fuentes…»?
        pg.wait_for_timeout(5000)
        e = pg.evaluate("""() => {
            const alto = window.innerHeight;
            const u = [...document.querySelectorAll('.msg-user')].pop();
            const t = [...document.querySelectorAll('.msg-agente')].pop();
            const r = (x) => x ? Math.round(x.getBoundingClientRect().top) + '..' + Math.round(x.getBoundingClientRect().bottom) : 'no existe';
            const c = [...document.querySelectorAll('iframe[title*="controles_faro"]')].pop().getBoundingClientRect();
            const tb = t ? t.getBoundingClientRect().bottom : 1e9;
            return {alto, pregunta: r(u), ultima_tarjeta: r(t), caja_arriba: Math.round(c.top),
                    tarjeta_visible: tb <= c.top + 2, texto_tarjeta: t ? t.innerText.slice(0, 40) : ''};
        }""")
        print(f"    [{'OK ' if e['tarjeta_visible'] else 'FALLA'}] esperando (5 s): {e}", flush=True)
        fallos += not e["tarjeta_visible"]
        pg.screenshot(path=str(Path(salida) / f"{i:02d}_esperando.png"))
        # la respuesta REAL: una tarjeta más que no es la provisional, y la provisional ya no está
        pg.wait_for_function(f"document.querySelectorAll('.msg-agente:not(.pensando) .card .quien').length > {n} "
                             "&& !document.querySelector('.msg-agente.pensando')", timeout=400000)
        pg.wait_for_timeout(3500)              # el componente re-alinea durante 3 s
        r = pg.evaluate("""() => {
            const alto = window.innerHeight;
            const u = [...document.querySelectorAll('.msg-user')].pop().getBoundingClientRect();
            const c = [...document.querySelectorAll('iframe[title*="controles_faro"]')].pop().getBoundingClientRect();
            const a = [...document.querySelectorAll('.msg-agente:not(.pensando)')].pop().getBoundingClientRect();
            const m = document.querySelector('[data-testid="stMain"]');
            const al_final = m.scrollTop + m.clientHeight >= m.scrollHeight - 2;
            return {alto, preg_arriba: Math.round(u.top), preg_abajo: Math.round(u.bottom), caja_arriba: Math.round(c.top),
                    caja_abajo: Math.round(c.bottom), resp_arriba: Math.round(a.top), al_final};
        }""")
        # Criterio estricto: la pregunta queda ARRIBA (≤120 px) para leer la respuesta desde su inicio, salvo que la página ya
        # esté al final (respuesta corta: no hay más que desplazar). Además, la caja visible y la respuesta empezando sobre ella.
        arriba = 0 <= r["preg_arriba"] <= 120
        ok = (arriba or r["al_final"]) and r["caja_abajo"] <= r["alto"] + 2 and r["caja_arriba"] >= 0 and r["resp_arriba"] < r["caja_arriba"]
        fallos += not ok
        print(f"[{'OK ' if ok else 'FALLA'}] pregunta {i}: {r}", flush=True)
        pg.screenshot(path=str(Path(salida) / f"{i:02d}.png"))
    b.close()
print(f"{len(preguntas) - fallos}/{len(preguntas)} con la pregunta, el inicio de la respuesta y la caja a la vista")
sys.exit(1 if fallos else 0)
