"""Prueba de punta a punta en el navegador (Playwright + Edge) y capturas para revisar el diseño.

Uso:  python ui/captura.py URL CARPETA_SALIDA "pregunta 1" "pregunta 2" ... [--aprobar]
Cada pregunta se escribe en la caja real de la interfaz. Con --aprobar, si aparece un borrador de ticket se aprueba.
Imprime los errores de red y de consola que aparezcan (un recurso bloqueado se ve aquí).
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

args = [a for a in sys.argv[1:] if not a.startswith("--")]
aprobar = "--aprobar" in sys.argv
url, salida, *preguntas = args
Path(salida).mkdir(parents=True, exist_ok=True)
problemas = []


def esperar_respuesta(pg, n_antes):
    try:
        pg.wait_for_function(f"document.querySelectorAll('.msg-agente .card .quien').length > {n_antes}", timeout=30000)
    except Exception:
        pg.screenshot(path=str(Path(salida) / "zz_timeout.png"), full_page=True)
        problemas.append(f"sin respuesta nueva tras {n_antes} tarjetas (ver zz_timeout.png)")
        raise
    pg.wait_for_timeout(1500)


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.on("response", lambda r: problemas.append(f"HTTP {r.status} {r.url.rsplit('/', 1)[-1]}") if r.status >= 400 else None)
    pg.on("pageerror", lambda e: problemas.append(f"error de página: {e}"))
    pg.goto(url)
    pg.wait_for_selector("[data-testid=stSidebar]", timeout=60000)
    pg.wait_for_timeout(3500)
    pg.screenshot(path=str(Path(salida) / "00_inicio.png"))
    for i, q in enumerate(preguntas, 1):
        n = pg.locator(".msg-agente .card .quien").count()
        chat = pg.frame_locator('iframe[title*="controles_faro"]').last
        try:
            chat.locator("#t").wait_for(state="visible", timeout=15000)
        except Exception:
            info = []
            for fr in pg.frames[1:]:
                try:
                    info.append(fr.evaluate("() => ({url: location.pathname, chat: !document.getElementById('modo-chat').classList.contains('oculto'), "
                                            "fecha: !document.getElementById('modo-fecha').classList.contains('oculto'), "
                                            "ticket: !document.getElementById('modo-ticket').classList.contains('oculto')})"))
                except Exception as e:
                    info.append(str(e)[:60])
            info.append(pg.evaluate("() => [...document.querySelectorAll('iframe')].map(f => f.title + ' h=' + f.offsetHeight)"))
            print("DIAGNÓSTICO", info)
            problemas.append(f"la caja de chat no está visible antes de la pregunta {i}")
            break
        chat.locator("#t").fill(q)
        chat.locator("#t").press("Enter")
        esperar_respuesta(pg, n)
        # se baja hasta la última tarjeta, como haría la persona
        pg.locator(".msg-agente").last.scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(Path(salida) / f"{i:02d}.png"), full_page=False)
        if aprobar and pg.locator(".sello").count():
            n = pg.locator(".msg-agente .card .quien").count()
            ticket = pg.frame_locator('iframe[title*="controles_faro"]').nth(1)
            pg.screenshot(path=str(Path(salida) / f"{i:02d}_borrador.png"))
            ticket.locator("#ap").click()
            esperar_respuesta(pg, n)
            pg.screenshot(path=str(Path(salida) / f"{i:02d}_aprobado.png"))
    b.close()
print("\n".join(sorted(set(problemas))) or "sin errores de red ni de página")
