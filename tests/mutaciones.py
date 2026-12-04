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
    ("nodos/verificar.py", "        if cid in permitidos:\n            continue", "        if True:\n            continue", "el verificador no detecta datos de otro cliente"),
    ("nodos/verificar.py", "        if _digitos(t) in numeros or all(c in numeros for c in comp):", "        if True:", "el verificador no revisa cifras"),
    ("nodos/verificar.py", "    if hay_sin_vigente:", "    if False:", "el verificador no exige declarar «sin circular vigente»"),
    ("nodos/validar.py", "elif len(ids) > 1 and not plan.comparativa:", "elif False:", "varios clientes sin comparar se mezclan"),
    ("grafo.py", "            n.cliente_activo = explicito", "            pass", "un cliente nuevo no reemplaza al activo"),
    ("grafo.py", "if previa and not previa[\"ok\"]:", "if False:", "no hay reparación del texto"),
    ("seguridad.py", "prompt de sistema|", "", "no se filtra «prompt de sistema»"),
    ("subagentes.py", "params[\"cliente_id\"] = paso.parametros[\"cliente_id\"]       # el LLM no decide el cliente", "pass", "el LLM del sub-agente cambia el cliente"),
    ("grafo.py", "        if nuevos:\n            # «¿y para San Rafael?»", "        if False:\n            # «¿y para San Rafael?»", "un seguimiento puede mezclar otro cliente"),
    ("nodos/verificar.py", "    huellas = huellas_ajenas(_sin_marcas(texto), permitidos | set(ajenos), reg, respaldo)", "    huellas = []",
     "el verificador no busca contactos ni reglas de otros clientes"),
    ("nodos/verificar.py", "    pares_sueltos = sorted(", "    pares_sueltos = [] and sorted(", "el verificador no compara número y unidad"),
    ("conversacion.py", "    elegida = _opcion_elegida(texto, opciones)", "    elegida = None", "una opción elegida no continúa la pregunta"),
    ("nodos/planificar.py", "PROVEEDORES_ESTRICTOS = (\"local\", \"gemini\")", "PROVEEDORES_ESTRICTOS = (\"local\",)",
     "Gemini recibe el esquema genérico (parámetros libres)"),
    ("nodos/planificar.py", "            llm.rechaza_esquema_estricto = True\n", "            raise\n",
     "si Gemini rechaza el esquema estricto, la pregunta falla en vez de usar el genérico"),
    ("llm/gemini.py", "if not str(k).startswith(\"x-\")", "if True", "las extensiones propias del esquema llegan a Gemini"),
    ("grafo.py", "if not texto or (v is not None and not v.ok):", "if not texto:", "la conversación no se verifica"),
    ("grafo.py", "            ses.ultima = None\n", "            pass\n", "una consulta sin respuesta no borra la anterior"),
    ("herramientas/catalogo.py", "            rige[r.circular].append(r.descripcion)", "            rige[r.circular].append(r.descripcion) if False else None",
     "el catálogo de circulares no calcula la vigencia"),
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
