# Ingesta de datos (paso 4)

La ingesta convierte los 10 anexos de `data/original/` en datos estructurados en `data/procesado/`. No usa LLM: es determinista y se puede repetir y auditar. Se ejecuta con:

```
python -m ingesta
python evals/verificar_ingesta.py --control
```

## Qué produce

| Archivo en `data/procesado/` | Contenido |
|---|---|
| `protocolos/CLI-00N.json` | Un protocolo por cliente: encabezado, 9 secciones (texto, viñetas, pasos, tablas), contactos |
| `circulares/CI-AAAA-NNN.json` | Una circular: encabezado, secciones (con id estable), vigencia en ISO |
| `reglas_circulares.json` | 22 reglas de vigencia (tema, circular, secciones, desde, hasta, reemplazada por) |
| `clientes.json` | Registro de los 5 clientes: alias, ID tributario, dominios de correo, si tiene protocolo |
| `precios.csv`, `logs.csv` | Los CSV validados; en los logs, `fecha_hora` desplazada |
| `desplazamiento.jsonl` | Cada fecha sustituida: archivo, ubicación, valor original y valor nuevo |
| `revision_reglas.md` | Informe para la revisión humana de las reglas (H3) |
| `manifiesto.json` | SHA-256 de los originales y de cada salida, conteos y estado de la revisión |

## Decisiones

- **Fechas desplazadas +581 días (83 semanas).** Con las fechas originales (2024 y 2025) todas las circulares estarían vencidas respecto a la fecha actual. El desplazamiento conserva el día de la semana y se aplica a las 27 fechas completas de los documentos y a la columna `fecha_hora` de los logs. Los originales no se tocan. Los años dentro de códigos (`CI-2025-003`, `LP-HUN-2024-018`, `MA-2025-0412`) no se modifican. El desplazamiento se puede cambiar con la variable `DESPLAZAMIENTO_DIAS`.
- **Tablas por posición de columna.** Se usa `pypdf` en modo `layout`, que conserva las columnas. Una fila nueva es la que llena todas las columnas; una línea con menos celdas continúa la celda anterior (por ejemplo, «Cadena de frío (data» + «loggers y sensores)»).
- **Reglas de vigencia: la relación la escribe una persona, las fechas las lee el código.** `data/reglas_manual.yaml` dice qué tema regula cada sección y qué circular reemplaza a cuál. Ninguna fecha se escribe a mano: cada una se lee del encabezado o de una frase de la sección, y si la frase no existe la ingesta falla. La ingesta también exige que cada sección esté cubierta por una regla o marcada como informativa, y que la circular que reemplaza mencione a la reemplazada.
- **Revisión humana (H3).** El estado de las reglas es `pendiente` hasta que una persona revise `revision_reglas.md` y lo cambie a `aprobada` en el YAML. El manifiesto registra ese estado.

## Cómo se verificó

`evals/verificar_ingesta.py` contrasta la salida con elementos que no salen del código de la ingesta:

| Comprobación | Contra qué |
|---|---|
| Manifiesto y hashes | `SHA256SUMS.txt` y los archivos en disco |
| Tablas | Filas transcritas a mano en `evals/tablas_anotadas.yaml` (ANS, correos, equipo, ejecutivos, contactos, condiciones de entrega) |
| Encabezados y secciones | Anotación manual y desplazamiento de `evals/calculos.py` (otra implementación) |
| Fechas | Las 27 fechas del oráculo; ninguna fecha original queda en la salida |
| Reglas | Oráculo de vigencia escrito a mano en `evals/calculos.py` |
| Precios y logs | Comparación fila a fila con los originales (2211 filas de logs) |
| Coherencia | El texto de cada sección coincide con sus viñetas, pasos y tablas |
| Completitud | Ninguna palabra del original se pierde (extracción con `pypdf` en otro modo) |
| Casos de aceptación | Los 90 hechos de texto de `evals/casos_aceptacion.yaml` siguen presentes |
| Reproducibilidad | Dos ejecuciones producen archivos idénticos |

El parámetro `--control` inyecta 9 alteraciones en una copia (una celda, una fecha, una hora, un precio, una frase borrada, entre otras) y exige que cada una sea detectada.

## Límites conocidos

- La ingesta está hecha para estos documentos. Un formato nuevo requiere ajustar el analizador; en producción se usaría extracción asistida con revisión humana.
- Las tablas anotadas a mano se transcribieron del texto extraído de los PDF y se revisaron una a una; no se contrastaron contra una imagen renderizada de cada página.
- Cuatro decisiones de modelado de las reglas quedan para la revisión humana (lista en `puntos_de_revision` de `reglas_manual.yaml`).
