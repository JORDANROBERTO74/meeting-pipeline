# Changelog

Todas las versiones notables de este proyecto. El formato sigue
[Keep a Changelog](https://keepachangelog.com/es/1.1.0/) y el versionado es
[SemVer](https://semver.org/lang/es/).

## [1.4.0] — 2026-12-07

### Agregado
- **Rutas totalmente configurables**: `reuniones_dir`, `work_dir`, `model_dir`,
  `pendientes_file`, `output_dir`. Precedencia uniforme
  `flag > variable de entorno > config > default relativo al repo`.
- `check_environment.py` imprime de dónde sale cada ruta y con qué precedencia.
- `new_meeting.py` y `setup_model.py`: equivalentes portables de los scripts de PowerShell,
  que ahora delegan en ellos.
- `examples/`: audio sintético reproducible, reunión de ejemplo verificable y CI en Linux.
- `CONTRIBUTING.md`, `CHANGELOG.md`, `LICENSE` (MIT), `pyproject.toml`.

### Cambiado
- La documentación distingue **qué pide el agente** (tema, tipo, asistentes) de **qué se configura
  una vez** (rutas, modelo, términos confidenciales).
- El caso de estudio de `PIPELINE.md` queda anonimizado.

### Corregido
- `setup_model.py` fallaba con `preprocessor_config.json`: ese archivo no existe en
  `Systran/faster-whisper-medium`. Ahora es opcional y un 404 ahí no es un error.

## [1.3.0] — 2026-12-07

### Agregado
- `verify_preflight.py`: el prevuelo deja de ser manual. Decodifica, valida duración y exige
  **voz** (no vocabulario: una lista fija de términos producía falsos negativos).
- `check_environment.py`: valida Python, dependencias con sus rangos, ffmpeg y modelo
  **antes** de transcribir.

### Cambiado
- **`--raw` es obligatorio** en `verify_pipeline.py`. Sin él devolvía `0` con cobertura y bucles
  saltados: un OK que no miró el audio es peor que ninguna verificación. Escape explícito:
  `--docs-only`.
- Los bucles sin `--strict-loops` se reportan como advertencia explícita en el resultado.

## [1.2.0] — 2026-12-07

### Agregado
- **Detección de bucles de alucinación** (`check_loops.py`) como verificación obligatoria, junto
  a la cobertura. Miden cosas distintas y hacían falta las dos.
- `verify_pipeline.py`: puerta única que corre todas las verificaciones.
- Etapa 4½: `build_docx.py` genera el entregable desde `resumen.md`, y se niega a hacerlo si la
  verificación no pasó.
- Configuración por workspace (`pipeline.config.json` / `pipeline.config.local.json`).

### Cambiado
- Re-transcripción de huecos: `-c copy` → `-ac 1 -ar 16000 -c:a pcm_s16le`. El primero no sirve
  para AAC→WAV.
- El pase principal se documenta como job en background, con el costo real medido
  (~1,4 s de cómputo por segundo de audio).

## [1.1.0] — 2026-12-04

### Agregado
- `verify_meeting.py`: verificación de citas, prueba de promoción y cruce de pendientes.

### Cambiado
- Umbral de cobertura calibrado sobre audio real (85 %, hueco máximo 45 s).
- Formato de timestamp unificado a `HH:MM:SS`.

## [1.0.0] — 2026-12-03

### Agregado
- Primera versión: cinco etapas, cinco archivos por reunión.
- `transcribe.py`, `verify_coverage.py`, `build_transcript.py`.
