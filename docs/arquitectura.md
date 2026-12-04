# Arquitectura en detalle: el grafo de estados

El README muestra la vista de componentes y el ciclo de una consulta. Aquí está el grafo real del orquestador (`src/agente/grafo.py`), con sus 14 transiciones entre nodos, comprobadas contra `Agente.grafo.get_graph()`. Las líneas punteadas son salidas tempranas.

```mermaid
flowchart LR
    U([Persona]) --> N[normalizar]
    N --> P[planificar<br/>LLM]
    P --> V[validar plan]
    V --> X[ejecutar plan<br/>sub-agentes]
    X --> SI[sintetizar<br/>LLM]
    SI --> C[verificar]
    C --> R[responder<br/>+ traza]
    C -- falla: 1 reparación --> SI
    X -- acción --> H[aprobación<br/>humana] --> R
    N -. rechazo, cortesía .-> R
    P -. conversación, fuera de alcance .-> R
    P -. seguimiento .-> SI
    V -. falta un dato .-> R
    X -. sin información .-> R
```

| Nodo | Qué hace | ¿Usa LLM? |
|---|---|---|
| normalizar | Filtra inyecciones (rechazo), responde la cortesía («hola», «gracias», «ok») y, si la persona responde una aclaración pendiente («San Rafael», «la primera», «sí»), la une a la pregunta original | No |
| planificar | Arma el plan con el catálogo de herramientas. «No entiendo» y «¿y para otro cliente?» se resuelven sin LLM con la sesión. Las preguntas sobre el asistente («¿qué puedes hacer?») se redactan con el LLM sin datos de las fuentes | Sí |
| validar plan | Resuelve el cliente desde la pregunta (nunca desde el LLM), comprueba fechas, temas y secciones, sugiere clientes con nombre parecido, agrega el protocolo si el plan solo consultó circulares para un cliente y replanifica una vez si no queda ningún paso válido | Solo si replanifica |
| ejecutar plan | El supervisor corre los pasos como un DAG (`@p1.servicio` toma el resultado de un paso anterior) en los sub-agentes; el de logs hace *handoff* al de circulares para escalar un incidente; las acciones van a aprobación humana | Solo si un sub-agente está configurado como `llm` |
| sintetizar | Redacta solo con las evidencias numeradas | Sí |
| verificar | Citas existentes, ningún dato de otro cliente (nombre, contactos, direcciones, frases propias de su protocolo), cada cifra con su unidad y cada correo presentes en la evidencia, falta de vigencia y convención del calendario declaradas. Si falla, una reparación; si vuelve a fallar, se muestran las evidencias sin redactar | No |
| responder | Arma la respuesta, actualiza la sesión y escribe la traza | No |

## Estado y memoria

- El estado del grafo es JSON puro, guardado por el punto de control de LangGraph (`InMemorySaver`); por eso la aprobación humana pausa el grafo con `interrupt` y lo reanuda con la decisión.
- La memoria de la conversación (`src/agente/sesion.py`) guarda solo slots: cliente activo, último tema, última respuesta (sus evidencias), aclaración pendiente y los últimos 3 turnos. El historial solo lo ve el planificador, para entender referencias («¿y los sábados?»); el redactor no lo recibe, así que no puede ser fuente de datos.

## Plan estricto

El planificador no devuelve texto libre: devuelve un plan con un esquema en el que cada paso es una de las 21 herramientas, con sus parámetros por nombre, y los temas de circulares y las secciones de protocolo como listas cerradas.

- Con Qwen3-4B se impone con una gramática GBNF propia (`src/agente/llm/gramatica.py`), que además fuerza JSON compacto.
- Con Gemini se impone con la salida estructurada; se envía sin límites de largo de listas ni títulos, porque con ellos el servicio respondió «too many states». Si Gemini rechazara el esquema, se usa el genérico.
- Con el esquema genérico (parámetros libres), Qwen dejó vacíos los parámetros en 6 de 8 planes; con el estricto, 7 de 8 planes fueron correctos (`evals/plan_esquema_*.json`).
