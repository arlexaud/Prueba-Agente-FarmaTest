# Levanta el servidor llama.cpp (CPU) con Qwen3-4B-Instruct-2507 Q4_K_M en http://127.0.0.1:8080/v1.
# El modelo NO se versiona. Por defecto se usa el que ya está descargado en el proyecto anterior; otra ruta: -Modelos <carpeta>.
# Contexto de 8192 tokens: el prompt del planificador con el catálogo de herramientas no cabe en 4096.
param(
    [string]$Modelos = "C:\Users\arlex.obando\Documents\streamlit_ui_chatbot_local\models",
    [string]$Archivo = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    [int]$Hilos = 4
)
if (-not (Test-Path (Join-Path $Modelos $Archivo))) { throw "No existe el modelo $Archivo en $Modelos" }
# si quedó un contenedor anterior, se elimina; «no existe» no es un error
if (docker ps -aq --filter "name=^faro-llm$") { docker rm -f faro-llm | Out-Null }
docker run --rm --name faro-llm -p 127.0.0.1:8080:8080 -v "${Modelos}:/models:ro" `
    ghcr.io/ggml-org/llama.cpp:server -m "/models/$Archivo" --offline --host 0.0.0.0 --port 8080 -t $Hilos -c 8192 -np 1
