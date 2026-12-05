# Instala (solo la primera vez) y abre Faro en el navegador. Lo llama iniciar.cmd, en la raíz del proyecto.
#   1. busca Python 3.12;  2. crea el entorno .venv e instala las dependencias si no existen;
#   3. crea .env desde .env.example si no existe;  4. abre la pantalla web en http://localhost:8501.
# Se puede ejecutar varias veces: lo que ya está hecho no se repite.
$ErrorActionPreference = "Stop"
$raiz = Split-Path $PSScriptRoot -Parent
Set-Location $raiz

function Paso($texto) { Write-Host ""; Write-Host "==> $texto" -ForegroundColor Cyan }
function Falla($texto) { Write-Host ""; Write-Host "ERROR: $texto" -ForegroundColor Red; Read-Host "Presiona Enter para cerrar"; exit 1 }

$py = Join-Path $raiz ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Paso "Buscando Python 3.12"
    $base = $null
    foreach ($candidato in @(@("py", "-3.12"), @("python"), @("python3"))) {
        try {
            $exe, $args0 = $candidato[0], @($candidato | Select-Object -Skip 1)
            $version = & $exe @args0 --version 2>&1
            if ("$version" -match "Python 3\.12\.") { $base = $candidato; break }
        } catch { }
    }
    if (-not $base) {
        Falla "no encontré Python 3.12. Instálalo desde https://www.python.org/downloads/release/python-31210/ (marca «Add python.exe to PATH») y vuelve a ejecutar iniciar.cmd."
    }
    Write-Host "Usando: $($base -join ' ')"
    Paso "Creando el entorno de Python (.venv)"
    $exe, $args0 = $base[0], @($base | Select-Object -Skip 1)
    & $exe @args0 -m venv .venv
    if ($LASTEXITCODE -ne 0) { Falla "no se pudo crear el entorno .venv." }
    Paso "Instalando las dependencias (la primera vez tarda de 1 a 5 minutos, según la conexión)"
    # reintentos y espera más larga: en la prueba del .zip una descarga se cortó por tiempo con la red lenta
    & $py -m pip install --disable-pip-version-check -q --retries 10 --timeout 60 -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -Recurse -Force .venv -ErrorAction SilentlyContinue
        Falla "falló la instalación de dependencias. Revisa la conexión a internet y vuelve a ejecutar iniciar.cmd."
    }
}

if (-not (Test-Path ".env")) {
    Paso "Creando el archivo de configuración .env (abre con el modelo simulado, sin clave)"
    Copy-Item ".env.example" ".env"
    Write-Host "Para usar Gemini, escribe tu clave en .env (GEMINI_API_KEY=...) y vuelve a ejecutar iniciar.cmd."
}

Paso "Abriendo Faro en http://localhost:8501 (para cerrarlo, cierra esta ventana o presiona Ctrl+C)"
if (-not $env:FARO_NO_ABRIR_NAVEGADOR) {      # las pruebas automáticas lo desactivan
    Start-Job -ScriptBlock { Start-Sleep 6; Start-Process "http://localhost:8501" } | Out-Null
}
& $py -m streamlit run ui/app.py --server.port 8501
