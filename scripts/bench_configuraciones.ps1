# Mide la velocidad del servidor en varias configuraciones, una tras otra y en las mismas condiciones del equipo.
# Resultado en evals/bench_servidor.jsonl.
$raiz = Split-Path -Parent $PSScriptRoot
$py = Join-Path $raiz ".venv\Scripts\python.exe"
$env:PYTHONIOENCODING = "utf-8"
$configs = @(
    @{ e = "A: 1 ranura, ctx 8192, KV f16 (base)"; a = @("-Ranuras", "1", "-Contexto", "8192", "-TipoKV", "f16") },
    @{ e = "B: 2 ranuras, ctx 16384, KV f16";      a = @("-Ranuras", "2", "-Contexto", "16384", "-TipoKV", "f16") },
    @{ e = "C: 2 ranuras, ctx 16384, KV q8_0 + FA"; a = @("-Ranuras", "2", "-Contexto", "16384", "-TipoKV", "q8_0") }
)
foreach ($c in $configs) {
    $libre = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)
    $job = Start-Job -ScriptBlock { param($s, $a) & powershell -NoProfile -ExecutionPolicy Bypass -File $s @a } -ArgumentList (Join-Path $PSScriptRoot "llm_local.ps1"), $c.a
    $listo = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep 3
        try { if ((Invoke-RestMethod http://127.0.0.1:8080/health -TimeoutSec 3).status -eq "ok") { $listo = $true; break } } catch {}
    }
    if ($listo) { & $py (Join-Path $raiz "evals\bench_servidor.py") "$($c.e) | RAM libre al iniciar $libre GB" }
    else { "NO ARRANCÓ: $($c.e)" }
    docker rm -f faro-llm | Out-Null
    Stop-Job $job -ErrorAction SilentlyContinue; Remove-Job $job -Force -ErrorAction SilentlyContinue
    Start-Sleep 5
}
"FIN"
