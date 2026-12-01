<#
  Instala la voz local de Keko (reconocimiento con faster-whisper + voz con Kokoro). Se puede repetir sin problema.
  Crea un entorno aparte en voz\.venv (no toca tu Python) y descarga los modelos en voz\modelos.
  Uso:  powershell -ExecutionPolicy Bypass -File instalar_voz.ps1
#>
param([string[]]$Whisper = @('base', 'small'), [string]$Kokoro = 'int8')
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Raiz = $PSScriptRoot
$Venv = Join-Path $Raiz 'voz\.venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'

function Paso($t) { Write-Host "`n=== $t" -ForegroundColor Cyan }

Paso 'Python base (el tuyo, solo para crear el entorno)'
$py = (& python -c "import sys; print(sys.executable)").Trim()
Write-Host "  $py"
if (-not (Test-Path $VPy)) {
    Paso 'Creando el entorno virtual voz\.venv'
    & $py -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw 'No pude crear el entorno virtual.' }
}
Write-Host "  entorno: $VPy"

Paso 'Instalando librerias (unos 114 MB) en el entorno'
& $VPy -m pip install --disable-pip-version-check --only-binary=:all: faster-whisper==1.2.1 kokoro-onnx==0.4.7 cryptography==50.0.2 2>&1 | ForEach-Object { "  $_" }
if ($LASTEXITCODE -ne 0) { throw 'Fallo la instalacion de librerias.' }

Paso "Descargando modelos (whisper: $($Whisper -join ', '); kokoro: $Kokoro)"
& $VPy (Join-Path $Raiz 'voz_descargar.py') --whisper @Whisper --kokoro $Kokoro
if ($LASTEXITCODE -ne 0) { throw 'Fallo la descarga de modelos.' }

Paso 'Proteger la carpeta de certificados (solo tu usuario)'
$certs = Join-Path $Raiz 'certs'
if (Test-Path $certs) { & icacls $certs /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null; Write-Host '  ok' }

Write-Host "`nVoz local instalada. Reinicia Keko (detener_keko.bat y iniciar_keko_oculto.bat) para usarla." -ForegroundColor Green
