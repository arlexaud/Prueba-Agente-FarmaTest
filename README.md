# Prueba técnica: agente conversacional multifuente (FarmaTest)

> **Estado: en construcción.** Este README se completa a medida que avanza el proyecto.

## Propósito

Sistema conversacional basado en agentes de IA que actúa como punto único de consulta para equipos internos. El agente interpreta la intención del usuario, enruta la consulta hacia la fuente correcta y consolida una respuesta precisa, transparente y contextualizada, sin que la persona tenga que decir en qué archivo o sistema buscar.

## Fuentes de datos del reto

| Fuente | Reto específico |
|---|---|
| Protocolos de entrega por cliente (3 PDF) | No mezclar contexto entre clientes; aplicar las reglas del cliente consultado |
| Circulares internas (3 PDF y 2 TXT) | Priorizar lo vigente y resolver conflictos temporales entre documentos |
| Precios y convenios (CSV) | Precio estándar y precio preferencial por cliente |
| Logs de aplicaciones (CSV) | Disponibilidad, métricas, errores por ventana de tiempo e incidentes activos |

## Orden de trabajo

1. Lectura y verificación de los anexos
2. Arquitectura y stack
3. Requisitos y criterios de aceptación
4. Datos
5. Construcción
6. Pruebas y evaluación
7. Documentación y exposición

## Convenciones

- Idioma: español latino en código, comentarios, documentación y mensajes de commit.
- Commits: formato `tipo: descripción` (`feat`, `fix`, `docs`, `test`, `chore`, `refactor`), un paso lógico por commit.
- Los secretos (claves de API) viven en variables de entorno; `.env` no se versiona.
