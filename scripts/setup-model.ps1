<#
.SYNOPSIS
    Descarga el modelo de faster-whisper. Atajo de Windows.

.DESCRIPTION
    Delega en _tools/setup_model.py: una sola implementacion para todas las
    plataformas. Este script solo traduce parametros.

    En Linux o macOS, usar directamente:
        python _tools/setup_model.py

.EXAMPLE
    .\scripts\setup-model.ps1
    .\scripts\setup-model.ps1 -Destino "D:\models\faster-whisper-medium"
#>
[CmdletBinding()]
param(
    [string]$Model = "medium",
    [string]$Destino
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $python) { throw "No se encontro python en el PATH" }

$args = @((Join-Path $root "_tools\setup_model.py"), "--model", $Model)
if ($Destino) { $args += @("--destino", $Destino) }

& $python.Source @args
exit $LASTEXITCODE
