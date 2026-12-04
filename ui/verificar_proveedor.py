"""Prueba de punta a punta del selector de proveedor en la interfaz (Playwright + Edge).

    <python con playwright> ui/verificar_proveedor.py http://127.0.0.1:8501 <carpeta de capturas>

Abre la interfaz, cambia a «Simulado», hace una pregunta, comprueba que la respuesta indica ese proveedor, vuelve al
proveedor inicial y comprueba que la conversación sigue en pantalla. Gemini sin clave debe aparecer deshabilitado.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

url, carpeta = sys.argv[1], Path(sys.argv[2])
carpeta.mkdir(parents=True, exist_ok=True)
fallos = []


with sync_playwright() as p:
    nav = p.chromium.launch(channel="msedge")
    page = nav.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url)
    page.wait_for_selector("text=Modelo de lenguaje", timeout=120_000)
    page.screenshot(path=str(carpeta / "01_inicio.png"))
    gem = page.locator(".st-key-prov_gemini button").first
    print("Gemini deshabilitado (sin clave):", gem.is_disabled())
    if not gem.is_disabled():
        fallos.append("Gemini debería estar deshabilitado sin clave")
    page.locator(".st-key-prov_simulado button").first.click()
    page.wait_for_selector("text=Modelo en uso", timeout=60_000)
    page.wait_for_function("document.body.innerText.includes('reglas-v1')", timeout=60_000)
    if "✓ Simulado" not in page.inner_text(".st-key-prov_simulado"):
        fallos.append("el botón activo no lleva la marca ✓")
    page.screenshot(path=str(carpeta / "02_simulado.png"))
    chat = page.frame_locator('iframe[title*="controles_faro"]').last
    caja = chat.locator("#t")
    caja.fill("¿Hay algún incidente activo ahora?")
    caja.press("Enter")
    page.wait_for_function("document.body.innerText.includes('MA-2025-0412')", timeout=120_000)
    page.screenshot(path=str(carpeta / "03_respuesta_simulado.png"))
    texto = page.inner_text("body")
    if "simulado" not in texto:
        fallos.append("la respuesta no indica el proveedor simulado")
    page.locator(".st-key-prov_local button").first.click()
    page.wait_for_function("document.body.innerText.includes('qwen3-4b-instruct-2507')", timeout=60_000)
    page.screenshot(path=str(carpeta / "04_vuelta_a_local.png"))
    if "MA-2025-0412" not in page.inner_text("body"):
        fallos.append("la conversación se perdió al cambiar de proveedor")
    nav.close()

print("FALLOS:", fallos if fallos else "ninguno")
