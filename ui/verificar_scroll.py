"""Prueba en el navegador (Playwright + Edge) de que la persona NUNCA tiene que desplazarse para ver lo último.

Diseño verificado: la conversación es un panel con desplazamiento propio anclado al final; la página entera cabe en la
ventana. Se comprueba, en cada pregunta:
  - mientras espera (5 s después de enviar): la tarjeta «Consultando las fuentes…» se ve completa dentro del panel;
  - al llegar la respuesta: el final de la respuesta se ve dentro del panel, la caja de chat se ve entera y la página no
    tiene desplazamiento propio (nada queda fuera de la ventana).
Uso: python ui/verificar_scroll.py URL CARPETA ANCHOxALTO "pregunta 1" "pregunta 2" ...
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SUBIR = "--subir" in sys.argv      # antes de cada pregunta (desde la 2.ª) la persona sube a leer con la rueda del ratón
url, salida, tam, *preguntas = [a for a in sys.argv[1:] if not a.startswith("--")]
ancho, alto = (int(x) for x in tam.split("x"))
Path(salida).mkdir(parents=True, exist_ok=True)
fallos = 0

MEDIR = """(sel) => {
  const panel = document.querySelector('.st-key-conversacion');
  const caja = [...document.querySelectorAll('iframe[title*="controles_faro"]')].pop().getBoundingClientRect();
  const main = document.querySelector('[data-testid="stMain"]');
  const ult = [...document.querySelectorAll(sel)].pop();
  if (!panel || !ult) return {error: 'falta el panel o la tarjeta'};
  const p = panel.getBoundingClientRect();
  // si hay un formulario de aprobación (iframe de ticket dentro del panel), lo último es ese formulario
  const ticket = [...panel.querySelectorAll('iframe[title*="controles_faro"]')].pop();
  const u = (ticket || ult).getBoundingClientRect();
  return {alto_ventana: window.innerHeight, ultimo: ticket ? 'formulario de aprobación' : 'tarjeta', panel: Math.round(p.top) + '..' + Math.round(p.bottom),
          tarjeta: Math.round(u.top) + '..' + Math.round(u.bottom), caja: Math.round(caja.top) + '..' + Math.round(caja.bottom),
          final_visible: u.bottom <= p.bottom + 2 && u.bottom >= p.top,
          caja_visible: caja.top >= 0 && caja.bottom <= window.innerHeight + 2,
          pagina_sin_desplazamiento: main.scrollHeight <= main.clientHeight + 2};
}"""

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": ancho, "height": alto})
    pg.goto(url)
    pg.wait_for_selector("[data-testid=stSidebar]", timeout=60000)
    pg.wait_for_timeout(3000)
    for i, q in enumerate(preguntas, 1):
        n = pg.locator(".msg-agente:not(.pensando) .card .quien").count()
        if SUBIR and i > 1:
            caja_panel = pg.locator(".st-key-conversacion").bounding_box()
            pg.mouse.move(caja_panel["x"] + caja_panel["width"] / 2, caja_panel["y"] + 80)
            pg.mouse.wheel(0, -2500)
            pg.wait_for_timeout(600)
        chat = pg.frame_locator('iframe[title*="controles_faro"]').last
        chat.locator("#t").wait_for(state="visible", timeout=15000)
        chat.locator("#t").fill(q)
        chat.locator("#t").press("Enter")
        pg.wait_for_timeout(5000)
        e = pg.evaluate(MEDIR, ".msg-agente")
        ok_e = bool(e.get("final_visible")) and bool(e.get("caja_visible"))
        print(f"    [{'OK ' if ok_e else 'FALLA'}] esperando: {e}", flush=True)
        pg.screenshot(path=str(Path(salida) / f"{i:02d}_esperando.png"))
        pg.wait_for_function(f"document.querySelectorAll('.msg-agente:not(.pensando) .card .quien').length > {n} "
                             "&& !document.querySelector('.msg-agente.pensando')", timeout=600000)
        pg.wait_for_timeout(1500)
        r = pg.evaluate(MEDIR, ".msg-agente:not(.pensando)")
        ok = bool(r.get("final_visible")) and bool(r.get("caja_visible")) and bool(r.get("pagina_sin_desplazamiento"))
        fallos += (not ok) + (not ok_e)
        print(f"[{'OK ' if ok else 'FALLA'}] pregunta {i}: {r}", flush=True)
        pg.screenshot(path=str(Path(salida) / f"{i:02d}.png"))
    b.close()
print(f"{2 * len(preguntas) - fallos}/{2 * len(preguntas)} momentos con lo último a la vista y sin desplazar a mano")
sys.exit(1 if fallos else 0)
