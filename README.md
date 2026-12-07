# meeting-pipeline

Pipeline auditable para convertir una grabación de reunión en documentos verificables:
transcripción, análisis, resumen ejecutivo y, opcionalmente, un `.docx` entregable.

El valor no está en transcribir —eso lo hace `faster-whisper`— sino en que **cada documento
se pueda verificar contra el audio**, y en que las fallas silenciosas de Whisper se detecten
antes de publicar.

---

## Qué problema resuelve

Whisper falla en dos formas distintas, y las dos son invisibles si no se mira:

| Falla | Qué hace | Cómo se detecta |
|---|---|---|
| Hueco | se salta minutos de audio sin avisar | `verify_coverage.py` |
| Bucle | repite una frase sobre un corte de audio | `check_loops.py` |

En la reunión del 03/12/2026 el pase principal se saltó **6 minutos** donde estaba definido un
requisito completo. En la del 07/12/2026 reportó **91,86 % de cobertura con 0 huecos > 45 s**
y aun así contenía **17 segmentos inventados**. Las dos cosas pasaron con la verificación en verde
de solo un check.

---

## Instalación

```powershell
git clone <repo> meeting-pipeline
cd meeting-pipeline
pip install -r requirements.txt

# el modelo (1,46 GB) — o definí WHISPER_MODEL apuntando a uno existente
.\scripts\setup-model.ps1

# ¿está todo listo? python, dependencias, ffmpeg y modelo
python _tools\check_environment.py
```

Requisitos: Python 3.9+, ffmpeg/ffprobe en el PATH.
**`av` debe ser >= 14, < 17.** `av 19` rompe faster-whisper.

---

## Uso en cuatro comandos

```powershell
# 0. ¿el audio sirve? decodifica, tiene voz, duración plausible
python _tools\verify_preflight.py <audio>

# 1. crear la carpeta de la reunión
.\scripts\new-meeting.ps1 -Reuniones ..\proyecto\01-REUNIONES -Tema "revision-features"

# 2. transcribir (en background: ~1,4 s de cómputo por segundo de audio)
python _tools\transcribe.py _work\audio.wav _work\raw-2026-12-07.json

# 3. verificar todo de una vez — --raw es OBLIGATORIO
python _tools\verify_pipeline.py ..\proyecto\01-REUNIONES\2026-12-07-revision-features `
    --raw _work\raw-2026-12-07.json
```

Sin `--raw` la puerta única **rechaza** la invocación: un `OK` que no miró el audio es peor que
ninguna verificación. Para verificar solo los `.md`, el escape explícito es `--docs-only`.

El método completo, etapa por etapa, con las lecciones medidas: **[PIPELINE.md](PIPELINE.md)**.

---

## Configuración por workspace

El repo trae valores genéricos en `pipeline.config.json`. Lo específico de cada proyecto va en
`pipeline.config.local.json` (**no versionado**):

```json
{
  "forbidden_terms": ["NombreDelCliente", "SectorLocal", "ProductoLocal"],
  "subtitle_prefix": "Reunión — NombreDelProyecto",
  "min_coverage": 0.85,
  "max_gap_seconds": 45,
  "max_repeat_run": 3
}
```

`forbidden_terms` es la prueba de promoción: el `resumen.md` no puede nombrar al cliente.
Cada proyecto tiene los suyos; por eso **no viven en el código**.

---

## Herramientas

| Script | Qué hace |
|---|---|
| `verify_pipeline.py` | **La puerta única.** Corre cobertura, bucles, citas, promoción y pendientes. `--raw` obligatorio. |
| `check_environment.py` | ¿el entorno puede correr el pipeline? (versiones, ffmpeg, modelo) |
| `verify_preflight.py` | ¿el audio sirve? Antes de invertir una hora transcribiendo. |
| `transcribe.py` | audio → JSON de segmentos |
| `verify_coverage.py` | ¿se perdió audio? |
| `check_loops.py` | ¿hay texto inventado? |
| `build_transcript.py` | JSON → `transcripcion.md` con bloque de timestamps para copiar |
| `verify_meeting.py` | citas + promoción + pendientes |
| `merge_gap.py` | fusiona un re-pase con offset exacto |
| `find_quotes.py` | frase → timestamp exacto |
| `flatten.py` | JSON → una línea por segmento, para leer |
| `build_docx.py` | `resumen.md` → `entregable.docx` |

---

## Principios

1. **La transcripción no interpreta.** No corrige nombres, no completa frases, no agrupa.
2. **Todo timestamp se copia, no se recuerda.** El bloque `<!-- TIMESTAMPS -->` existe para eso.
3. **Toda afirmación lleva `[CITA HH:MM:SS]` o `[INFERENCIA]`.**
4. **El pipeline no decide.** Prepara material; los tickets los crea una persona.
5. **Nada se inventa.** Lo que el audio no dice queda como `[NO DICHO EN REUNIÓN]`.
6. **No se atribuyen voces.** Sin diarización: asignar hablantes sería una inferencia.
7. **El registro de pendientes es de cada workspace.** No se sincroniza entre proyectos.
