# meeting-pipeline

[![CI](https://github.com/JORDANROBERTO74/meeting-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/JORDANROBERTO74/meeting-pipeline/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Pipeline auditable para convertir una grabación de reunión en documentos verificables:
transcripción, análisis, resumen ejecutivo y, opcionalmente, un `.docx` entregable.

El valor no está en transcribir —eso lo hace [faster-whisper](https://github.com/SYSTRAN/faster-whisper)—
sino en que **cada documento se pueda verificar contra el audio**, y en que las fallas silenciosas
de Whisper se detecten antes de publicar.

---

## Qué problema resuelve

Whisper falla de dos formas distintas, y **ninguna de las dos es visible** si solo se mira el texto:

| Falla | Qué hace | Cómo se detecta |
|---|---|---|
| **Hueco** | se salta minutos de audio sin avisar | `verify_coverage.py` |
| **Bucle** | repite una frase sobre un corte de audio | `check_loops.py` |

Casos reales medidos:

- Un pase se saltó **6 minutos** de audio. Ahí estaba definido un requisito completo.
- Otro pase reportó **91,86 % de cobertura con 0 huecos > 45 s** y aun así contenía
  **17 segmentos inventados**, porque Whisper entró en un bucle sobre un corte.

Las dos verificaciones miden cosas **distintas**: la cobertura dice dónde falta audio, los bucles
dicen dónde el audio es falso. Por eso `verify_pipeline.py` corre las dos.

Y sobre los documentos: ninguna cita puede apuntar a un timestamp que no existe, y el resumen
no puede contener los términos que cada proyecto declare confidenciales.

---

## Instalación

Requiere **Python 3.9+** y **ffmpeg** en el PATH.

```bash
git clone https://github.com/JORDANROBERTO74/meeting-pipeline.git
cd meeting-pipeline
pip install -r requirements.txt
python _tools/setup_model.py          # descarga el modelo (1,5 GB)
python _tools/check_environment.py    # ¿está todo listo?
```

<details>
<summary>ffmpeg por sistema</summary>

| Sistema | Comando |
|---|---|
| Debian/Ubuntu | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` |
| macOS | `brew install ffmpeg` |
| Windows | `winget install Gyan.FFmpeg` |

</details>

> **`av` debe ser `>= 14, < 17`.** `av 19` rompe faster-whisper con
> `TypeError: open() got an unexpected keyword argument 'metadata_errors'`.
> `requirements.txt` ya lo fija, y `check_environment.py` lo verifica.

**Si ya tenés el modelo** en otro lado, no lo descargues de nuevo:

```bash
export WHISPER_MODEL=/ruta/al/modelo      # Windows: $env:WHISPER_MODEL="D:\models\..."
```

---

## Uso

```bash
# 0. ¿el audio sirve? Decodifica, tiene voz, duración plausible.
python _tools/verify_preflight.py <audio>

# 1. crear la carpeta de la reunión
python _tools/new_meeting.py --tema "revision-features"

# 2. normalizar y transcribir  (~1,4 s de cómputo por segundo de audio)
ffmpeg -y -i <audio> -ac 1 -ar 16000 -c:a pcm_s16le _work/audio.wav
python _tools/transcribe.py _work/audio.wav _work/raw-2026-01-15.json

# 3. verificar TODO de una vez — --raw es obligatorio
python _tools/verify_pipeline.py 01-REUNIONES/2026-01-15-revision-features \
    --raw _work/raw-2026-01-15.json

# 4. (opcional) entregable .docx desde resumen.md
python _tools/build_docx.py 01-REUNIONES/2026-01-15-revision-features \
    --raw _work/raw-2026-01-15.json
```

Entre el paso 2 y el 3, **una persona** redacta `analisis.md` y `resumen.md`. El pipeline prepara
el material; no decide qué importa.

### Probarlo sin grabar nada

Hay un ejemplo completo con audio sintético y una reunión ficticia:

```bash
python examples/make_example_audio.py        # genera examples/audio-ejemplo.wav
python _tools/verify_pipeline.py examples/reuniones/2026-01-15-inventario \
    --raw examples/raw-ejemplo.json
```

---

## Qué verifica `verify_pipeline.py`

| Check | Falla si |
|---|---|
| Cobertura | menos del 85 % o algún hueco > 45 s |
| Bucles | alguna racha de ≥ 3 segmentos idénticos |
| Citas | alguna `[CITA HH:MM:SS]` no existe en la transcripción |
| Promoción | `resumen.md` contiene algún término de `forbidden_terms` |
| Pendientes | el análisis abre pendientes que no están en el registro |

Códigos de salida: `0` OK · `1` falla · `2` uso incorrecto.

**`--raw` es obligatorio.** Sin él, las dos verificaciones que miran el audio no corren y un `OK`
no significaría nada; el script rechaza la invocación en vez de aprobar a medias. Para verificar
solo los `.md`, el escape explícito es `--docs-only`.

---

## Configuración

**Ninguna ruta a datos está en el código.** La precedencia es:

```
flag de línea de comandos  >  variable de entorno  >  config local  >  default relativo al repo
```

`pipeline.config.local.json` (**no versionado**):

```json
{
  "reuniones_dir": "D:\\proyecto\\01-REUNIONES",
  "work_dir": "D:\\proyecto\\_work",
  "model_dir": "D:\\models\\faster-whisper-medium",
  "pendientes_file": "auto",
  "output_dir": "auto",
  "forbidden_terms": ["NombreDelCliente", "SectorLocal"],
  "subtitle_prefix": "Reunión — NombreDelProyecto"
}
```

| Clave | Default | Qué es |
|---|---|---|
| `reuniones_dir` | — | dónde viven las carpetas de reunión |
| `work_dir` | `<repo>/_work` | temporales; `--raw` relativo se busca acá |
| `model_dir` | `<repo>/_models/...` | el modelo de whisper |
| `pendientes_file` | `auto` = `<reunión>/../_pendientes.md` | el registro de pendientes |
| `output_dir` | `auto` = carpeta de la reunión | dónde escribe `build_docx.py` |

Variables equivalentes: `MEETING_REUNIONES_DIR`, `MEETING_WORK_DIR`, `WHISPER_MODEL`,
`MEETING_PENDIENTES_FILE`, `MEETING_OUTPUT_DIR`, `MEETING_PIPELINE_CONFIG`.

`python _tools/check_environment.py` imprime **de dónde sale cada ruta**.

---

## Estructura

```
meeting-pipeline/
├── PIPELINE.md          el método, etapa por etapa, con los casos medidos
├── _tools/              los scripts
├── _plantilla-carpeta/  el molde de una reunión
└── examples/            audio sintético + reunión de ejemplo, verificable
```

Cada reunión son cinco archivos (más el `.docx` opcional):

```
AAAA-MM-DD-<tema>/
├── README.md              ficha: fecha, duración, estado de cada etapa
├── grabacion-AAAA-MM-DD.<ext>
├── transcripcion.md       lo que se dijo       (inmutable)
├── analisis.md            lo que se entendió   (organizado)
├── resumen.md             lo que importa       (ejecutivo)
└── entregable-*.docx      opcional, generado desde resumen.md
```

---

## Limitaciones conocidas

- **Sin atribución de voces.** No hay diarización: no consta quién dijo cada cosa. Asignar
  hablantes sería una inferencia, y el pipeline las prohíbe.
- **Solo CPU.** ~1,4 s de cómputo por segundo de audio con el modelo `medium`: un audio de
  80 minutos tarda ~1 h 52 min en una máquina de 4 núcleos. Con GPU, bastante menos.
- **El análisis y el resumen los redacta una persona.** El pipeline no los genera.
- **Los `.docx` generados no incluyen índice ni numeración de páginas.**

---

## Contribuir

Ver [CONTRIBUTING.md](CONTRIBUTING.md). Lo importante: correr `verify_pipeline.py` sobre
`examples/` antes de abrir un PR, y no agregar nombres de clientes ni rutas absolutas.

---

## Licencia

[MIT](LICENSE).
