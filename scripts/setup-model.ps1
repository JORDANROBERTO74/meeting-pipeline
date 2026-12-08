<#
.SYNOPSIS
    Descarga faster-whisper-medium al destino configurado, si no esta.

.DESCRIPTION
    Usa curl y no el cliente de HuggingFace: el cliente se cuelga 30 minutos sin
    avanzar con CPU casi en cero (documentado en PIPELINE.md). curl es directo.

    Destino, en orden: -Destino > $env:WHISPER_MODEL > model_dir de la config
    > _models\ del repo.

    Idempotente: si model.bin ya existe y pesa mas de 1 GB, no hace nada.

.EXAMPLE
    .\scripts\setup-model.ps1

.EXAMPLE
    .\scripts\setup-model.ps1 -Destino "D:\models\faster-whisper-medium"
#>
[CmdletBinding()]
param(
    [string]$Model = "medium",
    [string]$Repo = "Systran/faster-whisper-medium",
    [string]$Destino
)

$ErrorActionPreference = "Stop"

if ($Model -ne "medium") {
    $Repo = "Systran/faster-whisper-$Model"
}

$root = Split-Path -Parent $PSScriptRoot

# Resolver el destino: flag > env > config > _models del repo
if ([string]::IsNullOrWhiteSpace($Destino)) {
    if ($env:WHISPER_MODEL) {
        $Destino = $env:WHISPER_MODEL
    } else {
        foreach ($candidate in @(
            (Join-Path (Get-Location) "meeting-pipeline.config.json"),
            (Join-Path $root "pipeline.config.local.json"),
            (Join-Path $root "meeting-pipeline.config.json")
        )) {
            if ($candidate -and (Test-Path -LiteralPath $candidate)) {
                try {
                    $config = Get-Content -LiteralPath $candidate -Raw -Encoding utf8 | ConvertFrom-Json
                    if ($config.model_dir) { $Destino = $config.model_dir; break }
                } catch { }
            }
        }
    }
}

if ([string]::IsNullOrWhiteSpace($Destino)) {
    $Destino = Join-Path $root "_models\faster-whisper-$Model"
}

# Ruta relativa -> contra la raiz del repo
if (-not [System.IO.Path]::IsPathRooted($Destino)) {
    $Destino = Join-Path $root $Destino
}

$target = $Destino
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
