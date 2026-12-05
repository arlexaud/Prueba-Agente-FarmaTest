# Levanta el servidor llama.cpp (CPU) con Qwen3-4B-Instruct-2507 Q4_K_M en http://127.0.0.1:8080/v1.
# El modelo NO se versiona (modelos/ está en .gitignore). Se busca en -Modelos <carpeta>, en $env:LLM_MODELOS_DIR o en .\modelos.
#
# Configuración por defecto (medida en evals/latencia_*.json):
#   2 ranuras: una conserva en caché el prompt del planificador (~2.750 tokens) y la otra redacta. Con 1 ranura, cada
#              redacción expulsaba ese prompt y la pregunta siguiente lo releía entero (~95 s en este equipo).
#   contexto total 16384 = 8192 por ranura (el prompt del planificador no cabe en 4096).
#   caché KV en q8_0 (requiere flash attention): ocupa lo mismo que 8192 tokens en f16, es decir, la misma memoria que antes.
#   caché de prompts (--cache-ram) acotada a 1024 MiB. El defecto de llama.cpp es 8192 MiB, más que toda la memoria de la
#              VM de Docker (7,6 GiB): tras 6 h de uso el contenedor ocupaba 6,5 GiB, la swap estaba llena y la generación
#              cayó de 6,2 a 0,3 tokens/s. Un prompt del planificador ocupa ~220 MB en q8_0, así que caben ~4.
# Configuración anterior, para reproducir la línea base:  -Ranuras 1 -Contexto 8192 -TipoKV f16
param(
    # carpeta del .gguf: -Modelos <carpeta>, o la variable LLM_MODELOS_DIR, o .\modelos en la raíz del repositorio
    [string]$Modelos = $(if ($env:LLM_MODELOS_DIR) { $env:LLM_MODELOS_DIR } else { Join-Path (Split-Path $PSScriptRoot -Parent) "modelos" }),
    [string]$Archivo = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    [int]$Hilos = 4,
    [int]$Ranuras = 2,
    [int]$Contexto = 16384,
    [ValidateSet("f16", "q8_0")][string]$TipoKV = "q8_0",
    [int]$CacheRamMiB = 1024,
    # imagen de llama.cpp fijada por digest (la probada); la etiqueta «server» cambia con cada versión
    [string]$Imagen = "ghcr.io/ggml-org/llama.cpp@sha256:b24873ae66a4732e0b4b66dd7dc658066ccad6e8c63524278e92eebc767aacbe"
)
if (-not (Test-Path (Join-Path $Modelos $Archivo))) { throw "No existe el modelo $Archivo en $Modelos" }
# si quedó un contenedor anterior, se elimina; «no existe» no es un error
if (docker ps -aq --filter "name=^faro-llm$") { docker rm -f faro-llm | Out-Null }
$extra = @()
if ($TipoKV -ne "f16") { $extra = @("-fa", "on", "-ctk", $TipoKV, "-ctv", $TipoKV) }
docker run --rm --name faro-llm -p 127.0.0.1:8080:8080 -v "${Modelos}:/models:ro" `
    $Imagen -m "/models/$Archivo" --offline --host 0.0.0.0 --port 8080 `
    -t $Hilos -c $Contexto -np $Ranuras --cache-ram $CacheRamMiB @extra
