<#
.SYNOPSIS
    Descarga faster-whisper-medium a _models\ si no esta.

.DESCRIPTION
    Usa curl y no el cliente de HuggingFace: el cliente se cuelga 30 minutos sin
    avanzar con CPU casi en cero (documentado en PIPELINE.md). curl es directo.

    Idempotente: si model.bin ya existe y pesa mas de 1 GB, no hace nada.

.EXAMPLE
    .\scripts\setup-model.ps1
    .\scripts\setup-model.ps1 -Model large-v3
#>
[CmdletBinding()]
param(
    [string]$Model = "medium",
    [string]$Repo = "Systran/faster-whisper-medium"
)

$ErrorActionPreference = "Stop"

if ($Model -ne "medium") {
    $Repo = "Systran/faster-whisper-$Model"
}

$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root "_models\faster-whisper-$Model"
$modelFile = Join-Path $target "model.bin"

Write-Host "Modelo : $Repo"
Write-Host "Destino: $target"

if (Test-Path -LiteralPath $modelFile) {
    $sizeGB = (Get-Item -LiteralPath $modelFile).Length / 1GB
    if ($sizeGB -gt 1) {
        Write-Host ("Ya esta instalado ({0:N2} GB en model.bin). Nada que hacer." -f $sizeGB) -ForegroundColor Green
        exit 0
    }
    Write-Warning "model.bin existe pero pesa solo {0:N2} GB: descarga incompleta, se re-descarga." -f $sizeGB
}

New-Item -ItemType Directory -Path $target -Force | Out-Null

$files = @(
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.txt",
    "preprocessor_config.json"
)

foreach ($file in $files) {
    $url = "https://huggingface.co/$Repo/resolve/main/$file"
    $dest = Join-Path $target $file
    Write-Host "  bajando $file ..." -NoNewline
    & curl.exe -L --fail --silent --show-error --output $dest $url
    if ($LASTEXITCODE -ne 0) {
        Write-Host " FALLO"
        throw "No se pudo descargar $file desde $url"
    }
    Write-Host (" OK ({0:N1} MB)" -f ((Get-Item -LiteralPath $dest).Length / 1MB)) -ForegroundColor Green
}

if (-not (Test-Path -LiteralPath $modelFile)) {
    throw "La descarga termino pero no existe model.bin"
}

$sizeGB = (Get-Item -LiteralPath $modelFile).Length / 1GB
if ($sizeGB -lt 1) {
    throw ("model.bin pesa {0:N2} GB: la descarga no esta completa" -f $sizeGB)
}

Write-Host ""
Write-Host ("Listo. Modelo en {0} ({1:N2} GB)" -f $target, $sizeGB) -ForegroundColor Green
Write-Host "El pipeline lo encuentra solo; tambien podes fijarlo con `$env:WHISPER_MODEL"
