<#
.SYNOPSIS
    Crea la carpeta de una reunion. Atajo de Windows.

.DESCRIPTION
    Delega en _tools/new_meeting.py: una sola implementacion para todas las
    plataformas. Este script solo traduce parametros.

    En Linux o macOS, usar directamente:
        python _tools/new_meeting.py --tema "revision-features"

.EXAMPLE
    .\scripts\new-meeting.ps1 -Tema "revision-features"
    .\scripts\new-meeting.ps1 -Tema "reunion-1" -Fecha "2026-12-07" -Reuniones ".\01-REUNIONES"
#>
[CmdletBinding()]
param(
    [string]$Tema = "reunion-1",
    [string]$Fecha = (Get-Date -Format "yyyy-MM-dd"),
    [string]$Reuniones
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $python) { throw "No se encontro python en el PATH" }

$args = @((Join-Path $root "_tools\new_meeting.py"), "--tema", $Tema, "--fecha", $Fecha)
if ($Reuniones) { $args += @("--reuniones", $Reuniones) }

& $python.Source @args
exit $LASTEXITCODE
