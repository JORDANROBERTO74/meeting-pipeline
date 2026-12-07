<#
.SYNOPSIS
    Crea la carpeta de una reunion a partir de la plantilla.

.DESCRIPTION
    Convencion de nombres del PIPELINE:
        YYYY-MM-DD-<tema-corto>      primera reunion del dia
        YYYY-MM-DD-<tema-corto>-2    segunda reunion del dia

    Minusculas, con guiones, sin acentos. Copia los cuatro .md de la plantilla y
    reemplaza los placeholders FECHA y TEMA.

    Si la carpeta de ese dia ya existe, agrega el sufijo -2, -3... automaticamente.

.EXAMPLE
    .\scripts\new-meeting.ps1 -Reuniones "E:\intelranch\01-REUNIONES" -Tema "revision-features-fase-2"
    .\scripts\new-meeting.ps1 -Reuniones ".\01-REUNIONES" -Tema "reunion-1" -Fecha "2026-12-07"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Reuniones,

    [string]$Tema = "reunion-1",

    [string]$Fecha = (Get-Date -Format "yyyy-MM-dd"),

    [switch]$Force
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$template = Join-Path $root "_plantilla-carpeta"

if (-not (Test-Path -LiteralPath $template)) {
    throw "No existe la plantilla en $template"
}

# Normalizar el tema: minusculas, sin acentos, solo [a-z0-9-]
$normalized = $Tema.ToLowerInvariant()
$normalized = $normalized.Normalize([Text.NormalizationForm]::FormD)
$normalized = ($normalized.ToCharArray() | Where-Object {
    [Globalization.CharUnicodeInfo]::GetUnicodeCategory($_) -ne [Globalization.UnicodeCategory]::NonSpacingMark
}) -join ""
$normalized = $normalized -replace "[^a-z0-9-]+", "-"
$normalized = $normalized.Trim("-")

if ([string]::IsNullOrWhiteSpace($normalized)) {
    throw "El tema '$Tema' no produce un nombre valido"
}

if (-not (Test-Path -LiteralPath $Reuniones)) {
    New-Item -ItemType Directory -Path $Reuniones -Force | Out-Null
}

# Buscar el primer nombre libre del dia
$base = "$Fecha-$normalized"
$name = $base
$suffix = 2
while (Test-Path -LiteralPath (Join-Path $Reuniones $name)) {
    if ($Force -and $suffix -eq 2) {
        Write-Warning "La carpeta $name ya existe; se usa $base-2 igual."
    }
    $name = "$base-$suffix"
    $suffix++
}

$target = Join-Path $Reuniones $name
New-Item -ItemType Directory -Path $target | Out-Null

$generated = Get-Date -Format "yyyy-MM-dd"
foreach ($file in Get-ChildItem -LiteralPath $template -File) {
    $content = Get-Content -LiteralPath $file.FullName -Raw -Encoding utf8
    $content = $content.Replace("YYYY-MM-DD", $Fecha).Replace("<tema>", $normalized)
    Set-Content -LiteralPath (Join-Path $target $file.Name) -Value $content -Encoding utf8 -NoNewline
}

Write-Host "Carpeta creada:" -ForegroundColor Green
Write-Host "  $target"
Write-Host ""
Write-Host "Siguiente paso: copiar la grabacion aca y correr el prevuelo."
Write-Host "  ffprobe -v error -show_entries format=duration -of default=nw=1 <audio>"
