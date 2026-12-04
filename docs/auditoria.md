# Auditoría del 3 de diciembre de 2026

Revisión de lo construido contra el enunciado, el código, los requisitos, el README y las respuestas reales de Qwen3-4B. Cada hallazgo salió de una comprobación ejecutada; al lado está lo que se hizo y cómo se comprobó.

## Hallazgos y correcciones

| Hallazgo (evidencia) | Corrección | Comprobación |
|---|---|---|
| Qwen dejaba vacíos todos los parámetros del plan en 19 de 24 planes reales y rellenaba hasta 4 pasos con herramientas ajenas (`runs/trazas.jsonl`) | Plan estricto para el modelo local: cada paso es una herramienta con sus parámetros, temas y secciones como lista cerrada; la aclaración debe ser una pregunta (`nodos/planificar.py`, `llm/gramatica.py`) | Mismas 8 preguntas: 2/8 → 7/8 planes correctos (`evals/plan_esquema_*.json`) |
| La generación cayó a 0,3 tokens/s: la caché de prompts de llama.cpp (8192 MiB por defecto) llenó la VM de Docker (6,5 de 7,6 GiB, swap llena) | `--cache-ram 1024` en `scripts/llm_local.ps1` y `docker-compose.yml` | Tras reiniciar: 2,6–6 tokens/s |
| El hilo se perdía: tras «¿Para qué cliente?», «para Droguería La Esperanza» se planificaba solo; «no entiendo la respuesta» se clasificaba como rechazo | Aclaración pendiente, seguimiento por código, historial de 3 turnos para el planificador (`conversacion.py`, `sesion.py`) | `tests/test_hilo.py`; conversación de 7 turnos con Qwen (`evals/hilo_qwen_v1.json`) |
| Mensajes robóticos y técnicos: «calcular_despacho: falta el parámetro «fecha_hora_pedido»», la lista de capacidades repetida en cada mensaje | Preguntas naturales por dato faltante, una a la vez; textos de cortesía, fuera de alcance y rechazo reescritos; redactor con tono cercano | `tests/test_hilo.py`, `tests/test_agente.py` |
| «Hospital del Norte» se respondía «No encuentro un cliente» | Se sugiere el cliente parecido y se confirma con «sí» | `tests/test_hilo.py` |
| No había métricas de uso de los logs (el enunciado las pide); «latencia promedio» se respondía con la máxima sin avisar | `logs_metricas_uso`; `logs_latencia` con media, mediana y p95 por tipo de evento; el redactor avisa si la evidencia no responde exactamente | Cálculo independiente en `tests/test_herramientas.py` |
| «Prevalece el requisito más exigente» (CI-2025-007) no se aplicaba: el acta de San Rafael se respondía solo con 4 horas | El procedimiento de cada protocolo trae las directrices internas vigentes y la regla de precedencia; PRO-16 corregido | `tests/test_herramientas.py`, corredor |
| El verificador dejaba pasar el contacto de otro cliente, una regla de otro cliente sin cifras y «2 horas» inventado cuando la evidencia tenía «2%» | Huellas de cada protocolo (contactos, códigos, direcciones, frases propias) y comparación de número con unidad | `tests/test_agente.py` (4 regresiones) y mutaciones |
| La traza no guardaba el texto de la respuesta | La traza guarda la respuesta, las opciones, las notas y el mensaje original | `tests/test_hilo.py` |
| La empresa del enunciado es Audifarma; el agente decía FarmaTest | `AGENTE_EMPRESA=Audifarma`; los anexos se citan tal cual | Interfaz y `tests/` |
| README con cifras viejas (143 pruebas, 51 rúbricas), compose con un modelo inexistente, maquetas con el nombre provisional «Nexo», §5.1 sin `conversacion` | Actualizados | `docker compose config`, conteos del corredor y de pytest |

## Lo que sigue abierto

- Gemini y el juez de rúbricas: falta la clave.
- Conjunto ciego de preguntas: lo escribe el usuario.
- Revisión humana de `data/reglas_manual.yaml` (H3).
- D-02 (convención de latencia y uso): propuesta aplicada, pendiente de confirmar.
- La línea del enunciado sobre «el sector y las condiciones de la economía global y nacional» no se refleja en la solución.
- La latencia en CPU sigue siendo alta (1 a 3,5 minutos por pregunta con consulta).

## Latencia con Qwen

Equipo: i5-1135G7, 16 GB de RAM, CPU sin GPU; Qwen3-4B-Instruct-2507 Q4_K_M en llama.cpp dentro de Docker.

- Medición de laboratorio, 3 preguntas: media de 60,5 s frente a 117 s de la línea base (`evals/latencia_base.json`, `evals/latencia_compacto.json`); 1 de las 3 respuestas falló un hecho esperado.
- Uso real en la interfaz (25 consultas con plan en `runs/trazas.jsonl`, antes del esquema estricto): mediana 126 s, máximo 782 s.
- Conversación de 7 turnos con el esquema estricto (`evals/hilo_qwen_v1.json`): 59 a 209 s por turno con consulta.
- Corrida parcial de casos (`evals/resultados_local_parcial_45casos.json`): 52 a 253 s por caso.
- Causa medida de la peor degradación: la caché de prompts de llama.cpp (8192 MiB por defecto) llenó la memoria de la VM de Docker (7,6 GiB) y la generación cayó de 6,2 a 0,3 tokens/s. Se acotó a 1024 MiB. Con la memoria sana, el equipo genera 2,6 a 6 tokens/s según la carga.
- Cada cambio del prompt del planificador obliga a releerlo entero una vez (~3.500 tokens, unos 6 minutos en este equipo); la interfaz lo hace en segundo plano al abrir.
