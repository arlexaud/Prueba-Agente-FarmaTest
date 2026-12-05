@echo off
rem Doble clic para instalar (solo la primera vez) y abrir Faro en el navegador.
rem Usa -ExecutionPolicy Bypass porque Windows bloquea los scripts de PowerShell por defecto; solo aplica a esta ejecuci?n.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\iniciar.ps1"
