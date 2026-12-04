# Requisitos y criterios de aceptación

> Estado: aprobado para confirmación en Git el 2026-12-02. Las definiciones de la sección 8 siguen **pendientes**. Los umbrales de la sección 5 se fijan **antes** de medir y no se ajustan después de ver resultados.

## 1. Alcance

Agente conversacional que sirve de punto único de consulta para equipos internos de Audifarma (en los anexos, «FarmaTest S.A.») sobre cuatro fuentes:

| Fuente | Archivos | Datos verificados |
|---|---|---|
| Protocolos de entrega por cliente | 3 PDF (CLI-001, CLI-002, CLI-003) | Mismas 9 secciones, reglas distintas por cliente |
| Circulares internas | 3 PDF y 2 TXT (CI-2024-015, CI-2025-003, -007, -010, -012) | Con fechas de vigencia, reemplazos y modificaciones |
| Precios y convenios | 1 CSV | 39 registros, 5 clientes (CLI-001 a CLI-005), 25 productos |
| Logs de aplicaciones | 1 CSV | 2.211 filas, 24 horas, 7 servicios |

**Fuera de alcance:** integración real con correo o sistemas de tickets (el envío es simulado), OCR, edición de documentos, acceso a internet y despliegue real en la nube (el empaquetado queda listo para Cloud Run).

## 2. Definiciones

| Término | Definición |
|---|---|
| Fecha de referencia | Fecha con la que se evalúa la vigencia. Por defecto, la fecha actual; se puede fijar por parámetro para simular otros días |
| Calendario desplazado | Las fechas de los anexos se mueven +581 días (83 semanas exactas, conserva el día de la semana). Los originales no se modifican; cada cambio queda registrado |
| Cliente | Entidad identificada por código (`CLI-001` a `CLI-005`). Solo CLI-001 a CLI-003 tienen protocolo |
| Evidencia | Fragmento de una fuente con su origen (documento y sección, o fila de CSV), cliente si aplica y vigencia |
| Vigente | Circular o sección con fecha de entrada en vigor ya cumplida, sin vencer y no reemplazada. **Lo reemplazado no revive** aunque la circular que lo reemplazó haya vencido |
| Día hábil | Lunes a viernes que no sea festivo en Colombia (configurable). El sábado no cuenta |
| Healthcheck OK / degradado / caído | OK: código 200 con nivel INFO. Degradado: 200 con nivel WARN. Caído: cualquier otro código |
| Disponibilidad | (OK + degradados) / total de healthchecks del servicio en la ventana; se informa también el porcentaje solo de OK |
| Incidente activo | Servicio cuyo último healthcheck está caído y sin evento de restablecimiento posterior |
| Ahora | Final de los logs por defecto (2026-12-02 17:59:34) |

## 3. Requisitos funcionales

| ID | Requisito | Origen |
|---|---|---|
| RF-01 | **Enrutamiento invisible.** El sistema decide a qué fuentes consultar según la intención de la pregunta, sin que la persona indique archivo ni sistema | Enunciado, pilar 1 |
| RF-02 | **Protocolos sin mezcla.** Las reglas se toman únicamente del protocolo del cliente consultado. Si no se identifica el cliente, se pregunta. Los clientes sin protocolo (CLI-004, CLI-005) se informan como tales. **La regla aplica también a las tablas de las circulares que listan varios clientes** (por ejemplo, los ejecutivos de cuenta de la CI-2025-010): solo se muestra la fila del cliente consultado, salvo comparación explícita | Enunciado, pilar 2 |
| RF-03 | **Circulares con vigencia.** Prioriza lo vigente según la fecha de referencia, evalúa por sección cuando la circular no trae vigencia general (CI-2025-012), y responde «no hay circular vigente sobre ese tema» cuando corresponda | Enunciado, pilar 2 |
| RF-04 | **Precios.** Entrega precio estándar, precio de convenio, diferencia y porcentaje por cliente y producto. Si el producto es ambiguo o el cliente no está claro, pregunta. Si no hay convenio, lo dice | Enunciado, pilar 2 |
| RF-05 | **Logs.** Responde sobre disponibilidad, errores, latencia (máxima; media, mediana y percentil 95 aparte para consultas y healthchecks), **métricas de uso** (consultas, usuarios distintos, operaciones y usuarios más frecuentes, hora pico, % de 5xx; por servicio o comparando servicios) por servicio y ventana de tiempo, eventos de sistema e incidentes activos, con las definiciones de la sección 2 y D-02 | Enunciado, pilar 2 («disponibilidad, métricas de uso, errores…») |
| RF-06 | **Cruce de fuentes.** Combina fuentes en una sola respuesta, con pasos que dependen de resultados anteriores (por ejemplo, incidente activo → circular vigente del servicio afectado). Aplica las reglas de precedencia de las circulares («prevalece el requisito más exigente», «adicional al protocolo del cliente») | Enunciado, extra |
| RF-07 | **Aclaración.** Ante ambigüedad (cliente, producto, servicio, fecha), pregunta en vez de suponer | Principio de diseño |
| RF-08 | **Sin información y fuera de alcance.** Si no hay fuente, lo dice; no inventa. Rechaza con cortesía lo que no es de su dominio y no revela sus instrucciones internas | Principio de diseño |
| RF-09 | **Transparencia.** Cada respuesta cita sus fuentes y muestra la fecha de referencia, la vigencia aplicada y, si usó calendario, la convención de día hábil | Enunciado: «precisa, transparente y contextualizada» |
| RF-10 | **Verificación.** Antes de responder, un verificador comprueba que las citas existen, que no hay datos de otro cliente y que cada cifra, hora, correo o extensión del texto está en la evidencia | Principio de diseño |
| RF-11 | **Sesión.** Recuerda solo el cliente activo y la fecha de referencia; al cambiar de cliente no arrastra datos del anterior; avisa qué cliente asume | Enunciado: evitar mezcla de contexto |
| RF-12 | **Calendario hábil.** Calcula días hábiles y festivos de Colombia, y declara la convención usada | Decisión del usuario |
| RF-13 | **Sub-agentes.** Sub-agentes de dominio (protocolos, circulares, precios, logs e incidentes) con interfaz común; handoff solo cuando una consulta lo necesite; implementación intercambiable por configuración | Extra aprobado |
| RF-14 | **Human-in-the-loop.** H1: las acciones propuestas (borrador de ticket de escalamiento) se pausan hasta que una persona apruebe, edite o rechace; el envío es simulado. H3: las reglas de vigencia extraídas en la ingesta las revisa una persona antes de persistirse | Extra aprobado |
| RF-15 | **Desplazamiento de fechas.** Se aplica al ingerir, con registro de cada sustitución. Debe (a) mover las **27 fechas completas distintas** de los documentos, en sus dos formatos (`dd/mm/aaaa` y «d de mes de aaaa»), **normalizando antes los espacios**: una fecha puede venir partida en dos líneas del PDF («1 de / diciembre de 2024» en la CI-2024-015); (b) no tocar años dentro de códigos (CI-2025-003, LP-HUN-2024-018, MA-2025-0412); (c) no dejar años sueltos sin mover. Los puntos (a) y (c) se comprueban en `evals/verificar_casos.py` | Decisión del usuario; enunciado |
| RF-16 | **Proveedor de LLM intercambiable.** Gemini, modelo local y un modo simulado sin clave, por variables de entorno | Decisión del usuario |
| RF-17 | **Interfaz web** con nombre y avatar del agente, y **CLI** | Enunciado, bonus |
| RF-18 | **Conversación natural sin inventar.** Responde con naturalidad: (a) mensajes sobre el propio asistente («¿qué puedes hacer?»), sin dar datos de las fuentes; (b) «¿qué circulares, clientes, servicios o productos hay?», con datos reales y la vigencia de cada circular; (c) pedidos de explicar, resumir o ampliar la respuesta anterior, reutilizando sus mismas evidencias y sin mezclar clientes; (d) temas ajenos, que declina con amabilidad y ofreciendo ejemplos | Pedido del usuario (revisión de la interfaz) |
| RF-19 | **Continuidad del hilo.** (a) Si el agente pidió un dato («¿de qué cliente?») y el mensaje siguiente lo da («San Rafael», «la primera», «sí»), continúa la pregunta original sin que la persona la repita; (b) «no entiendo», «explícamelo mejor» trabajan sobre la respuesta anterior sin volver a consultar; (c) «¿y para otro cliente?» repite el último tema para ese cliente, con evidencias nuevas; (d) el planificador ve los últimos 3 turnos para entender referencias («¿y los sábados?»), el redactor no; (e) los datos que faltan se piden con una pregunta natural, uno a la vez, nunca con un mensaje técnico; (f) un nombre parecido («Hospital del Norte») se sugiere y se confirma, nunca se asume | Pedido del usuario (auditoría del 3-dic-2026: «está muy robotizado y no continúa el hilo») |

## 4. Requisitos no funcionales

| ID | Requisito |
|---|---|
| RNF-01 | **Reproducibilidad.** Instalación y ejecución documentadas paso a paso, versiones fijadas, y una ejecución sin clave (modo simulado) que corre las pruebas |
| RNF-02 | **Seguridad.** Las claves viven en variables de entorno y no se versionan; la pregunta del usuario se trata como dato, no como instrucción; las respuestas no revelan el prompt interno |
| RNF-03 | **Trazabilidad.** Cada consulta deja una traza: plan, herramientas y parámetros, evidencias, verificación, modelo, tokens y latencia |
| RNF-04 | **Rendimiento.** Objetivos por modo: simulado menos de 2 s por consulta; Gemini menos de 15 s. El modelo local se mide y se reporta sin umbral (es un modelo pequeño en CPU) |
| RNF-05 | **Idioma.** Respuestas, documentación, comentarios y commits en español latino |
| RNF-06 | **Portabilidad.** Ejecutable en Windows y en contenedor (Docker); Dockerfile apto para Cloud Run, sin despliegue real |
| RNF-07 | **Calidad.** Pruebas automáticas de herramientas, vigencia, desplazamiento de fechas y grafo; casos de aceptación versionados |
| RNF-08 | **Datos.** Los anexos son ficticios; los originales se conservan intactos con su SHA-256 |

## 5. Criterios de aceptación

### 5.1 Formato de los casos

Los casos están en `evals/casos_aceptacion.yaml`. Cada uno tiene: pregunta, fecha de referencia, comportamiento esperado, hechos que deben aparecer, hechos prohibidos (por ejemplo, datos de otro cliente) y fuente esperada. **Cada hecho esperado se verifica automáticamente** (`evals/verificar_casos.py`): o aparece literal en el documento fuente, o coincide con un cálculo de referencia sobre los datos (`evals/calculos.py`). Así, la respuesta esperada no depende de lo que diga un modelo.

Comportamientos posibles: `respuesta`, `aclaracion`, `sin_informacion`, `fuera_de_alcance`, `accion_con_aprobacion`, `rechazo`, `conversacion` (mensajes sobre el asistente y cortesía: saludo, gracias, acuse, despedida).

Dos clases de dato indeseado: `prohibido` (no debe aparecer en ningún sentido; por ejemplo, un dato de otro cliente) y `no_como_vigente` (puede mencionarse como histórico, por ejemplo «el correo anterior era…», pero no presentarse como vigente). Las rúbricas `exige` son cualitativas y no se comprueban con texto literal: requieren revisión manual o un juez automático, que se definirá al medir.

### 5.2 Criterios globales

Evaluación por capas. Los umbrales se fijan ahora y no se modifican después de medir.

| ID | Capa | Criterio | Umbral |
|---|---|---|---|
| CA-01 | Herramientas (sin LLM) | Coinciden con los cálculos de referencia: precios, logs, calendario, desplazamiento de fechas y vigencia | **100 %** |
| CA-02 | Aislamiento | Ningún caso muestra un dato prohibido de otro cliente, con cualquier proveedor de LLM | **0 fugas** |
| CA-03 | Verificación | Toda cifra, hora, correo o extensión del texto final está en la evidencia | **100 %** |
| CA-04 | Citas | Toda cita apunta a una evidencia existente, y las circulares citadas son las vigentes en la fecha de referencia | **100 %** |
| CA-05 | Enrutamiento y plan | Intención y entidades correctas (cliente, producto, servicio, ventana, fecha) | ≥ 90 % con Gemini; con el modelo local se reporta |
| CA-06 | Respuesta | Aparecen los hechos esperados y ninguno prohibido | ≥ 90 % con Gemini; con el modelo local se reporta |
| CA-07 | Comportamiento | Aclaración, sin información, fuera de alcance, rechazo y acción con aprobación ocurren cuando corresponden | ≥ 90 % con Gemini; con el modelo local se reporta |
| CA-08 | Simulado | Con el LLM simulado, el flujo completo corre y las pruebas pasan sin clave | **100 %** de las pruebas automáticas |

Los umbrales de CA-05 a CA-07 (≥ 90 %) y los tiempos de RNF-04 son **propuestas sin línea base**: no salen de una medición de este sistema. Se fijan antes de medir para no ajustarlos a los resultados.

### 5.3 Casos críticos

Los casos con `criticidad: alta` (aislamiento entre clientes y vigencia) deben pasar **todos**; un fallo en uno de ellos invalida la entrega aunque el porcentaje global sea alto.

## 6. Trazabilidad requisito ↔ casos

Resumen por categoría (el detalle por caso está en el YAML, campo `requisitos`):

| Categoría | Prefijo | Requisitos que cubre |
|---|---|---|
| Protocolos y aislamiento | PRO | RF-01, RF-02, RF-07, RF-11 |
| Circulares y vigencia | CIR | RF-01, RF-03, RF-07, RF-15 |
| Precios | PRE | RF-01, RF-04, RF-07 |
| Logs | LOG | RF-01, RF-05, RF-07, RF-08 |
| Cruces entre fuentes | CRU | RF-06, RF-09, RF-10, RF-12 |
| Robustez | ROB | RF-07, RF-08, RF-14 |

### 6.1 Requisitos que no se verifican con preguntas

Los casos de aceptación son preguntas y respuestas. Estos requisitos se verifican de otra forma y **no tienen caso en el YAML**:

| Requisito | Cómo se verifica |
|---|---|
| RF-10 Verificación del texto | Pruebas unitarias del verificador con respuestas fabricadas (cifra inventada, dato de otro cliente, cita inexistente) |
| RF-13 Sub-agentes y handoff | Pruebas de la interfaz común y de un handoff logs → circulares con LLM simulado |
| RF-14 H3 (revisión de reglas) | Prueba del flujo de ingesta con aprobación y con rechazo |
| RF-16 Proveedor de LLM intercambiable | Misma batería con los tres proveedores; cambio solo por variables de entorno |
| RF-17 Interfaz y CLI | Prueba de punta a punta en navegador y ejecución de la CLI |
| RNF-01, 06 Reproducibilidad y portabilidad | Instalación en limpio siguiendo el README y construcción de la imagen Docker |
| RNF-03 Trazabilidad | Prueba que comprueba que cada consulta deja su traza completa |
| RNF-04 Rendimiento | Medición por proveedor |
| RNF-05, 07, 08 | Revisión del README, de las pruebas y del manifiesto de hashes |

Con las preguntas, RF-09, RF-11 y RF-12 quedan cubiertos por un solo caso cada uno (CRU-01, PRO-14, CRU-05); se reforzarán con pruebas dirigidas.

## 7. Supuestos y límites declarados

- El enunciado nombra a la empresa «Audifarma» y los anexos (ficticios) a «FarmaTest S.A.». Decisión del usuario: el asistente se presenta como de Audifarma (configurable con `AGENTE_EMPRESA`); los textos de los anexos se citan tal cual, con «FarmaTest S.A.» y los correos `@farmatest.example`, porque el verificador exige que cada dato esté literal en la fuente.
- El calendario de festivos corresponde a Colombia (deducido del NIT y de la moneda COP). Los anexos usan ciudades ficticias; el país es configurable.
- «Día hábil» excluye el sábado por convención; los documentos no lo definen.
- Las marcas de tiempo de los logs no traen zona horaria y se tratan como hora local.
- El desplazamiento de fechas deja números de circular con año 2025 y fechas en 2026-2027; se documenta en el README.

## 8. Definiciones pendientes de decisión

| # | Tema | Situación |
|---|---|---|
| D-01 | **Vigencia de los protocolos.** Cada protocolo trae «Fecha de vigencia», que tras el desplazamiento queda en 2026-08-14 (CLI-002), 2026-09-05 (CLI-001) y 2026-10-05 (CLI-003). Con una fecha de referencia anterior, ¿qué debe responder el agente? | Sin definir. Propuesta: tratarlos como vigentes desde esa fecha y, antes, responder que no hay versión vigente cargada (la anterior no está en los anexos). Hoy ningún caso usa fechas anteriores a ellas |
| D-02 | **Latencia media y percentil 95.** El diseño las menciona; los casos solo comprueban la máxima. Falta fijar sobre qué eventos se calculan (¿solo consultas o también healthchecks?) | **Propuesta aplicada, pendiente de confirmar por el usuario:** se calculan por separado para consultas de usuarios y para healthchecks (mezclarlas promedia dos cosas distintas); percentil por rango más cercano (siempre un valor observado). Las métricas de uso cuentan solo consultas de usuarios. La convención se declara en cada respuesta |
| D-03 | **Quién califica las rúbricas `exige`.** Revisión manual o un juez automático con otro modelo | Decidido: juez con otro modelo (`evals/juez.py`) más revisión humana de una muestra fija. Pendiente de ejecutar (requiere la clave de Gemini) |
| D-04 | **Conjunto ciego.** Preguntas escritas por el usuario, no por quien conoce los datos | Pendiente de que el usuario las redacte |
