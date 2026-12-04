# Arquitectura técnica de Faro

El [README](../README.md#2-cómo-funciona) la explica en lenguaje sencillo. Este documento es la versión técnica: componentes por capas, ciclo de una consulta, decisiones de diseño, grafo de estados, memoria y plan estricto.

Patrón: orquestador planificador–ejecutor con supervisor y sub-agentes de dominio. Principio: el LLM solo planifica y redacta; los hechos los decide código.

## Vista de componentes por capas

```mermaid
flowchart TB
    subgraph CANALES["1 · Canales"]
        direction LR
        UI["Interfaz web<br/>Streamlit"]
        CLI["Línea de<br/>comandos"]
    end

    subgraph ORQ["2 · Orquestador · LangGraph"]
        direction LR
        GE["Guardas de<br/>entrada"]
        PL["Planificador<br/>LLM"]
        VA["Validador<br/>código"]
        SUP["Supervisor<br/>DAG"]
        RED["Redactor<br/>LLM"]
        VER["Verificador<br/>código"]
        HITL["Aprobación<br/>humana"]
    end

    subgraph AG["3 · Sub-agentes de dominio"]
        direction LR
        SP["Protocolos"]
        SC["Circulares"]
        SPR["Precios"]
        SL["Logs"]
    end

    subgraph HE["4 · Herramientas deterministas"]
        TOOLS["21 funciones puras<br/>que devuelven evidencias citables"]
    end

    subgraph CON["5 · Conocimiento"]
        direction LR
        CORP[("Corpus verificado<br/>SHA-256")]
        VIG["Motor de<br/>vigencia"]
        CAL["Calendario<br/>hábil"]
    end

    subgraph TRANS["Transversales"]
        direction TB
        LLM["Pasarela de LLM<br/>Qwen3-4B · Gemini · simulado"]
        MEM[("Memoria<br/>de sesión")]
        OBS[("Trazas<br/>JSONL")]
    end

    ING["Ingesta offline<br/>sin LLM"]

    CANALES --> ORQ
    ORQ --> AG
    AG --> HE
    HE --> CON
    ING --> CON
    ORQ <-.-> TRANS
```

| Capa | Componentes | Responsabilidad | Código |
|---|---|---|---|
| 1. Canales | Interfaz web, línea de comandos | Conversación, elección del LLM, panel «Cómo lo resolví» con plan, verificación y evidencias, aprobación de tickets | `ui/app.py`, `src/agente/cli.py` |
| 2. Orquestador | Guardas de entrada, planificador, validador, supervisor, redactor, verificador, aprobación humana | Máquina de estados con punto de control. Cada consulta pasa por los mismos nodos y puede salir antes (rechazo, aclaración, sin información) | `src/agente/grafo.py`, `src/agente/nodos/` |
| 3. Sub-agentes | Protocolos, circulares, precios, logs | Interfaz común. Cada uno funciona con reglas o con LLM (`SUBAGENTE_<DOMINIO>`). El de logs hace *handoff* al de circulares para escalar un incidente | `src/agente/subagentes.py` |
| 4. Herramientas | 21 funciones puras | Calculan sobre los datos y devuelven evidencias con su fuente y su vigencia. Nunca llaman al LLM | `src/agente/herramientas/` |
| 5. Conocimiento | Corpus, motor de vigencia, calendario | Datos ingeridos y verificados contra un manifiesto SHA-256. El agente no arranca si no coinciden | `data/procesado/`, `src/agente/conocimiento/` |
| Transversales | Pasarela de LLM, memoria de sesión, trazas | LLM intercambiable sin tocar el orquestador; memoria corta por slots; una traza JSONL por consulta | `src/agente/llm/`, `src/agente/sesion.py`, `runs/trazas.jsonl` |
| Fuera de línea | Ingesta | Extrae PDF, TXT y CSV, desplaza fechas y valida, sin LLM | `ingesta/` |

## Ciclo de una consulta

```mermaid
sequenceDiagram
    autonumber
    actor P as Persona
    participant O as Orquestador
    participant L as LLM
    participant S as Supervisor y sub-agentes
    participant V as Verificador
    P->>O: pregunta en lenguaje natural
    O->>O: guardas de entrada y memoria de sesión
    O->>L: planificar con el catálogo de herramientas
    L-->>O: plan estricto (pasos y parámetros)
    O->>O: validar: cliente, fechas, temas y secciones
    O->>S: ejecutar los pasos
    S-->>O: evidencias citables
    O->>L: redactar solo con esas evidencias
    L-->>O: borrador con citas [E1]
    O->>V: verificar el borrador
    V-->>O: aprobado, o 1 reparación
    O-->>P: respuesta, fuentes y auditoría
```

Cada pregunta con consulta cuesta 2 llamadas al LLM (planificar y redactar), y como máximo 4 si hay que replanificar o reparar la redacción. Los saludos, el «gracias» y el «ok» no llaman al LLM. El grafo completo, con sus 14 transiciones y las salidas tempranas, está más abajo.

## Decisiones de arquitectura

| Decisión | Por qué | Alternativa descartada |
|---|---|---|
| Planificador–ejecutor: un plan completo y después la ejecución | Plan auditable, número fijo de llamadas al LLM y latencia predecible, algo clave con un modelo de 4B en CPU | Bucle ReAct (pensar, actuar, observar): más llamadas y más difícil de auditar |
| El LLM solo planifica y redacta | Un dato inventado o de otro cliente es el riesgo principal. Cliente, vigencia, cifras, ventanas y calendario los decide código | Dejar que el LLM lea los documentos y responda |
| Plan estricto por herramienta | Cada paso es una herramienta del catálogo con sus propios parámetros. Se impone con una gramática GBNF en Qwen y con salida estructurada en Gemini. Con parámetros libres, Qwen dejó vacíos los parámetros en 6 de 8 planes | JSON libre, o validar después y reintentar |
| Sub-agentes por dominio con interfaz común | Aíslan cada fuente y permiten cambiar reglas por LLM en un dominio sin tocar los demás; el *handoff* resuelve cruces (incidente en logs → correo y ANS de la circular vigente) | Un único agente con todas las herramientas |
| Guardas deterministas antes y después del LLM | Antes: filtro de inyección y validación del plan. Después: el verificador comprueba citas, otros clientes, cifras con su unidad, correos y vigencia. Si falla dos veces, muestra las evidencias sin redactar, nunca un texto sin verificar | Confiar en las instrucciones del prompt |
| Memoria corta por slots | Cliente activo, último tema, aclaración pendiente y últimos 3 turnos. El redactor no ve el historial, así que no puede mezclar clientes por arrastre | Reenviar el historial completo al LLM |
| Aprobación humana para acciones | El borrador de ticket se arma con datos de la evidencia y espera aprobar, editar o rechazar; el grafo se pausa (`interrupt`). El envío es simulado | Ejecutar la acción directamente |
| Pasarela de LLM intercambiable | El mismo orquestador funciona con un modelo local (privacidad, sin costo), con uno en la nube (velocidad) o sin LLM (pruebas); se cambia en la interfaz | Atarse a un proveedor |
| Corpus verificado e ingesta sin LLM | Los datos se extraen una vez, de forma reproducible, y se verifican contra elementos anotados a mano; el agente no arranca si los datos cambian | Leer los PDF en cada consulta |

## El grafo de estados

El grafo real del orquestador (`src/agente/grafo.py`), con sus 14 transiciones entre nodos, comprobadas contra `Agente.grafo.get_graph()`. Las líneas punteadas son salidas tempranas.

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
