"""Control negativo de las pruebas de herramientas: introduce un defecto a la vez en una COPIA del código y exige que
las pruebas fallen. Uso: python tests/mutaciones.py"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MUTACIONES = [
    ("conocimiento/vigencia.py", "f > date.fromisoformat(r.hasta)", "f >= date.fromisoformat(r.hasta)", "venció un día antes"),
    ("conocimiento/vigencia.py", "if nueva is not None and f >= date.fromisoformat(nueva.desde):", "if False:", "lo reemplazado no se descarta"),
    ("herramientas/logs.py", 'return "degradado" if f.nivel == "WARN" else "ok"', 'return "ok"', "degradado cuenta como OK"),
    ("herramientas/logs.py", 'if f.codigo != "200":', 'if not f.codigo.startswith("5"):', "caído = solo 5xx"),
    ("herramientas/precios.py", 'dif = p["normal"] - convenio', 'dif = convenio - p["normal"]', "diferencia invertida"),
    ("herramientas/protocolos.py", "ids = secciones or list(SECCIONES)", "ids = list(SECCIONES)", "ignora las secciones pedidas"),
    ("herramientas/circulares.py", "if cal.es_dia_habil(pedido.date()) and pedido.time() <= corte:", "if pedido.time() <= corte:", "ignora si el día es hábil"),
    ("conocimiento/calendario.py", "return d.weekday() < 5 or self.sabado_es_habil", "return True", "el sábado cuenta como hábil"),
    ("herramientas/logs.py", '"restablecid" in f.mensaje.casefold()', "True", "cualquier evento posterior cuenta como restablecimiento"),
    ("herramientas/logs.py", "if not hcs or clase_healthcheck(hcs[-1]) != \"caido\":", "if not hcs:", "todo servicio con healthchecks es incidente"),
]


def main() -> int:
    ok = mal = 0
    with tempfile.TemporaryDirectory() as t:
        for destino, buscado, nuevo, nombre in MUTACIONES:
            copia = Path(t) / "repo"
            if copia.exists():
                shutil.rmtree(copia)
            shutil.copytree(RAIZ, copia, ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "runs", ".pytest_cache"))
            archivo = copia / "src" / "agente" / destino
            texto = archivo.read_text(encoding="utf-8")
            if buscado not in texto:
                print(f"[SIN APLICAR] {nombre}: no se encontró el texto a mutar en {destino}")
                mal += 1
                continue
            archivo.write_text(texto.replace(buscado, nuevo, 1), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-x", "-o", "addopts=", "-p", "no:cacheprovider"],
                               cwd=copia, capture_output=True, text=True, encoding="utf-8")
            detectada = r.returncode != 0
            print(f"[{'detectada' if detectada else 'NO DETECTADA'}] {nombre}")
            ok += detectada
            mal += not detectada
    print(f"Mutaciones detectadas: {ok}/{ok + mal}")
    return 1 if mal else 0


if __name__ == "__main__":
    raise SystemExit(main())
