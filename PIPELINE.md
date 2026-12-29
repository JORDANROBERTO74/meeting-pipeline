# Pipeline de reuniones

Cómo entra un audio y termina convertido en un resumen ejecutivo auditable y, opcionalmente,
en un documento entregable.

**Versión 1.5** · Probado con audios reales de 20, 31, 40 y 80 minutos, en local y con Groq

> Este repo es **portable**: no contiene rutas absolutas ni nombres de clientes.
> Lo específico de cada proyecto va fuera de los archivos versionados: en
> `meeting-pipeline.config.json` del workspace que lo use, en `pipeline.config.local.json`
> (ignorado) o en el archivo que apunte `MEETING_PIPELINE_CONFIG`.

---

## Rutas: nada hardcodeado

Ninguna ruta a datos está en el código. La precedencia es siempre:

```
flag de línea de comandos  >  variable de entorno  >  config local  >  default relativo al repo
```

| Clave en la config | Variable de entorno | Default |
|---|---|---|
| `reuniones_dir` | `MEETING_REUNIONES_DIR` | no declarada (hay que pasarla) |
| `work_dir` | `MEETING_WORK_DIR` | `<repo>/_work` |
| `model_dir` | `WHISPER_MODEL` | `<repo>/_models/faster-whisper-medium` |
| `pendientes_file` | `MEETING_PENDIENTES_FILE` | `auto` = `<reunión>/../_pendientes.md` |
| `output_dir` | `MEETING_OUTPUT_DIR` | `auto` = carpeta de la reunión |
| `transcription_provider` | `MEETING_TRANSCRIPTION_PROVIDER` | `local` (también `groq`) |
| `groq_model` | `GROQ_MODEL` | `whisper-large-v3-turbo` |
| `groq_api_url` | `GROQ_API_URL` | endpoint oficial de transcripciones |

**Un proyecto que consume el pipeline** pone su `meeting-pipeline.config.json` en su raíz y
se lee antes que el del repo. `MEETING_PIPELINE_CONFIG` apunta a un archivo arbitrario.

**El registro de pendientes es del workspace.** No se sincroniza entre proyectos: dos agentes
escribiendo el mismo P-NN en dos lugares distintos es un problema que no querés tener.
`"auto"` lo resuelve junto a las reuniones, que es el único lugar donde no puede apuntar mal.

### Qué pide el agente y qué está en configuración

| Dato | Dónde |
|---|---|
| Rutas, modelo, términos prohibidos | **configuración**, se declara una vez por workspace |
| Tema de la reunión | **lo pide el agente**: de ahí sale el nombre de la carpeta |
| Tipo (requerimientos / seguimiento / revisión) | **lo pide el agente**: va en el `README.md`, no está en el audio |
| Asistentes | **lo pide el agente**: sin diarización no se pueden deducir |

Las rutas **no** se piden en cada corrida: un job de transcripción dura ~2 h en background y una
ruta que vive en la conversación se pierde con cualquier reconexión. El contexto de la reunión, sí.

---

## Requisitos

| Componente | Versión | Cómo se resuelve |
|---|---|---|
| Python | 3.9+ | — |
| `faster-whisper` | 1.2.1 | `pip install -r requirements.txt` |
| `av` | **>= 14, < 17** | `av 19` rompe faster-whisper. No actualizar. |
| `requests` | >= 2.31, < 3 | Cliente HTTP para el proveedor Groq |
| `python-docx` | >= 1.1 | Solo para el entregable |
| ffmpeg / ffprobe | cualquiera reciente | En el PATH |
| Modelo `faster-whisper-medium` | 1,5 GB | Solo para el proveedor local: `python _tools/setup_model.py`, o `WHISPER_MODEL` |

**Verificar el entorno antes de transcribir:**

```powershell
python _tools\check_environment.py
python _tools\check_environment.py --provider groq
```

Comprueba Python, las dependencias con sus rangos de versión, ffmpeg/ffprobe y el modelo local o,
si el proveedor es Groq, la presencia de `GROQ_API_KEY` (sin imprimir su valor). Falla si `av` está
fuera de rango, en vez de descubrirlo cuarenta minutos después empezada la transcripción.

**Resolución del modelo**, en orden: argumento explícito → `WHISPER_MODEL` → `_models/faster-whisper-medium` relativo al repo.

---

## Proveedores de transcripción

El repo es portable: el default es **local** (faster-whisper en CPU). Un workspace puede elegir
**Groq** (Whisper hospedado) en su configuración local o por invocación:

```powershell
python _tools\verify_preflight.py grabacion.m4a --provider groq
python _tools\transcribe.py grabacion.m4a _work\raw-YYYY-MM-DD.json --provider groq
```

| Clave | Default | Qué es |
|---|---|---|
| `transcription_provider` | `local` | `local` o `groq` |
| `groq_model` | `whisper-large-v3-turbo` | modelo hospedado (también existe `whisper-large-v3`, más preciso y más lento) |
| `groq_api_url` | endpoint oficial | sobrescribible para pruebas |
| `groq_max_upload_bytes` | `25000000` | límite por upload (25 MB decimales); por encima se trocea |
| `groq_chunk_seconds` | `600` | objetivo de duración por bloque |
| `groq_chunk_overlap_seconds` | `2` | solapamiento en cortes forzados |
| `groq_requests_per_minute` / `groq_requests_per_day` | `20` / `2000` | cupo local de requests |
| `groq_audio_seconds_per_hour` / `groq_audio_seconds_per_day` | `7200` / `28800` | cupo local de audio |

**API key:** `GROQ_API_KEY` en el entorno o en el archivo indicado con `--env-file`
(se toleran `.env`, `.env.txt` y `.env.local` del directorio actual). Esos archivos están
ignorados por git y la key nunca se imprime.

**Privacidad:** con Groq el audio se envía a un tercero. No usar este proveedor con grabaciones
confidenciales sin autorización expresa. El proveedor local no sale del equipo.

### Cómo trabaja el proveedor Groq

- El prevuelo con `--provider groq` manda una muestra corta (mismos segundos y mínimo de palabras
  que el prevuelo local) y no necesita el modelo local.
- Si el archivo original pesa ≤ `groq_max_upload_bytes`, se envía tal cual en un solo request.
  Si pesa más, se decodifica a WAV mono 16 kHz, se detectan silencios con Silero VAD, se corta
  cerca de ellos (con solapamiento si no hay silencio) y se sube cada bloque en FLAC 16 kHz.
  Los offsets se suman al recomponer; en el solapamiento cada segmento pertenece al bloque cuyo
  intervalo *core* contiene su inicio, de modo que no se duplica ni se pierde texto.
- Cada request pasa por un **rate limiter** persistente en `<work_dir>/groq-usage.json`
  (ventanas móviles de 60 s, 1 h y 24 h). Si falta cupo espera; ante 429 respeta `Retry-After`.
  Los errores 5xx o de red se reintentan con backoff; 400/401/403/413 fallan con mensaje
  accionable y sin reintentar.
- Los topes del free tier usados como default son los publicados al 2026-12: 25 MB por archivo,
  20 requests/minuto, 2 000/día, 7 200 s de audio/hora y 28 800 s/día. Son configurables y deben
  revisarse si Groq los cambia.
- Si un bloque falla definitivamente, las respuestas ya obtenidas quedan guardadas y el error
  indica qué bloques faltan. Repetir el mismo comando con `--resume` reutiliza esas respuestas
  sin volver a llamar a la API.
- Se guardan las respuestas crudas de Groq junto al raw (`<stem>-groq-response.json` o
  `<stem>-groq-response-NNN.json`). El raw normalizado conserva `provider`, `model`,
  `model_label`, `speech_vad`, `speech_vad_seconds`, `speech_vad_coverage`, `groq_cleanup` y
  `chunking`.

### Limpieza sobre silencios (solo proveedor Groq)

Groq devuelve los `end` donde termina la frase y no rellena las pausas; además Whisper puede
alucinar muletillas en silencios largos. Después de ensamblar los bloques:

1. Se detectan los intervalos de habla con Silero VAD (los parámetros y el motor quedan en
   `groq_cleanup`).
2. Se descarta un segmento solo si su texto normalizado es una muletilla genérica de la lista
   `gracias`, `ya`, `ah`, `baja` **y** su solapamiento con habla VAD es menor que 0,05 s. Cada
   descarte queda registrado.
3. Se fusionan rachas de ≥ `max_repeat_run` segmentos idénticos consecutivos **solo si** la racha
   tiene al menos 0,5 s de habla VAD (repetición real), uniendo el texto con `, `. Las rachas
   sobre silencio/música no se fusionan: `check_loops.py` debe seguir detectándolas.
4. No se corrige ni interpreta ningún otro texto.

---

## El flujo

```
   AUDIO
     │
  ①  PREVUELO          ¿el audio sirve?
     │
  ②  TRANSCRIPCIÓN     ¿qué se dijo?            (inmutable, no interpreta)
     │
  ③  ANÁLISIS          ¿cómo se organiza?       (organiza, NO prioriza)
     │
  ④  RESUMEN           ¿qué importa?            (decide)
     │
  4½ ENTREGABLE        ¿cómo sale del estudio?  (opcional, .docx)
     │
  ⑤  PENDIENTES        ¿qué quedó abierto?      (cruza con reuniones anteriores)
     │
  ⑥  TÚ DECIDES        ¿qué es un ticket?       (nunca automático)
```

**Regla madre:** cada etapa puede volver a ejecutarse sin rehacer las anteriores.
Re-resumir no requiere re-analizar. Re-analizar no requiere re-transcribir.

---

## Las dos verificaciones de transparencia

Son **distintas** y las dos son obligatorias:

| Verificación | Pregunta | Herramienta |
|---|---|---|
| **Cobertura** | ¿se perdió audio? | `verify_coverage.py` |
| **Bucles** | ¿hay texto inventado? | `check_loops.py` |

> **Caso medido:** un pase principal reportó **91,86 % de cobertura con 0 huecos > 45 s**
> y aun así contenía **17 segmentos alucinados**. La cobertura mide dónde falta audio;
> no dice nada sobre dónde el audio es falso. Whisper entró en un bucle sobre un corte de audio
> y repitió la misma frase 27 segundos seguidos.

Las dos las corre **`verify_pipeline.py`**, que es la puerta única.

---

## Etapas, artefactos y verificaciones

| # | Etapa | Ejecuta | Artefacto | Verificación |
|---|---|---|---|---|
| 0 | Ingreso | Tú | `grabacion-YYYY-MM-DD.<ext>` | Existe, se decodifica con `ffprobe` |
| 1 | Prevuelo | Automático | (sin artefacto) | Ver §1 |
| 2 | Transcripción | Automático | `transcripcion.md` | Cobertura ≥ 85 % · huecos ≤ 45 s · **0 bucles** |
| 3 | Análisis | Redactado | `analisis.md` | Toda cita existe en la transcripción |
| 4 | Resumen | Redactado | `resumen.md` | Toda afirmación con `[CITA hh:mm:ss]` o `[INFERENCIA]` |
| 4½ | Entregable | Automático | `entregable-YYYY-MM-DD.docx` | Generado **desde** `resumen.md` |
| 5 | Pendientes | Automático + revisión | `_pendientes.md` | Igual número de abiertos que en el análisis |
| 6 | Decisión | **Tú** | Sistema externo | — |

**Verificación global:** `python _tools\verify_pipeline.py <carpeta-reunion> --raw <raw.json>`

---

## 1. Prevuelo (etapa 0–1)

**Antes de transcribir 30 min, verificar 60 s.**

```powershell
python _tools\verify_preflight.py <audio>
python _tools\verify_preflight.py <audio> --seconds 180   # si arranca con charla informal
```

Chequea, en orden: existe · tiene stream de audio · se decodifica con `ffprobe` · duración
plausible (30 s a 4 h) · **hay voz** (transcribe 60 s con `small` y exige ≥ 15 palabras).

| Check | Falla si |
|---|---|
| Se decodifica | No devuelve duración |
| Es audio | No hay stream `audio` |
| Hay voz | Menos de `preflight_min_words` en la muestra |
| Idioma | Se usa el de `pipeline.config.json` |

**Si falla:** se reporta y **no se transcribe**.

> **El criterio es voz, no vocabulario.** La primera versión exigía coincidencias de una lista
> de términos de ganadería y **rechazó un audio válido**, que arrancaba hablando de "features"
> y "simpleza". Los términos del dominio (`--domain`) se informan pero **no deciden**.

> **Caso medido:** el audio empezaba con ~1 min de charla informal. El prevuelo confirma
> que el archivo es el correcto, **no** que las primeras palabras sean del tema. Por eso el
> criterio es "hay voz", y por eso existe `--seconds 180`.

---

## 2. Transcripción (etapa 2)

**Regla dura: la transcripción no interpreta.** No corrige nombres, no completa frases, no agrupa.

```powershell
# 0. crear la carpeta de la reunión
python _tools/new_meeting.py --tema "<tema-corto>"

# 1. normalizar (a _work, nunca a la carpeta de la reunión)
ffmpeg -y -i grabacion-YYYY-MM-DD.<ext> -ac 1 -ar 16000 -c:a pcm_s16le _work\audio.wav

# 2. transcribir  ← EN BACKGROUND, ver abajo
python _tools\transcribe.py _work\audio.wav _work\raw-YYYY-MM-DD.json

# 3. VERIFICAR COBERTURA Y BUCLES  ← obligatorio
python _tools\verify_coverage.py _work\raw-YYYY-MM-DD.json
python _tools\check_loops.py _work\raw-YYYY-MM-DD.json

# 4. construir el .md
python _tools\build_transcript.py _work\raw-YYYY-MM-DD-final.json --out transcripcion.md --header _work\header.md
```

**Variante Groq (recomendada para audios no confidenciales):**

```powershell
# El audio original (m4a/mp4/mp3/...) se pasa directo; no hace falta convertirlo a WAV.
# El prevuelo y la transcripción usan el mismo proveedor.
python _tools\verify_preflight.py grabacion-YYYY-MM-DD.<ext> --provider groq
python _tools\transcribe.py grabacion-YYYY-MM-DD.<ext> _work\raw-YYYY-MM-DD.json --provider groq

# El resto del pipeline es idéntico: verificar cobertura/bucles, construir el .md.
python _tools\verify_coverage.py _work\raw-YYYY-MM-DD.json
python _tools\check_loops.py _work\raw-YYYY-MM-DD.json
python _tools\build_transcript.py _work\raw-YYYY-MM-DD.json --out transcripcion.md --header _work\header.md
```

Si el workspace configuró `transcription_provider: "groq"`, se puede omitir `--provider`.
Los archivos >25 MB se trocean automáticamente; el detalle está en
[Proveedores de transcripción](#proveedores-de-transcripción). Para audios confidenciales, usar
el proveedor local.

### Duración real del pase

Medido en CPU, sin GPU: **~1,4 s de cómputo por segundo de audio.**

| Audio | Cómputo |
|---|---|
| 31 min | ~45 min |
| 80 min | **~1 h 52 min** |

Un audio de una hora **no cabe en una llamada de shell con timeout**. Se corre en background
y se espera el job. El modelo tarda 6–80 s en cargar: eso es normal, no es un error.

Con Groq, medido con estos mismos audios: 20 min se transcribieron en ~7 s y 40 min en ~12 s de
API (más la detección local de VAD, ~5–10 s por archivo). Depende de la red y de la cuota.

### Cómo interpretar la cobertura

**Una cobertura del 100 % es imposible y no es la señal.** El modelo deja huecos chicos en cada
pausa entre frases (1 a 15 s cada uno).

| Dato | Valor normal | Valor de alerta |
|---|---|---|
| Cobertura | 85 – 97 % | < 85 % |
| Huecos de 1–15 s | 15–110 (pausas) | es normal |
| **Hueco máximo** | **< 45 s** | **> 45 s → re-transcribir ese tramo** |

**Base de medición.** Si el raw trae `speech_vad` (proveedor Groq), la cobertura y los huecos se
calculan **contra los intervalos de habla detectados por Silero VAD**, no contra la duración
total. Esos intervalos se guardan en el raw y `verify_coverage.py` informa la base usada. Un raw
local o legado sin `speech_vad` se sigue midiendo contra la duración total, igual que antes.
`span_coverage` queda como dato informativo (cobertura bruta sobre la duración).

### Re-transcribir un hueco

```powershell
# -ss ANTES de -i: corte rápido y exacto (verificado sobre MP4/AAC)
ffmpeg -y -i <audio> -ss <inicio> -t <duracion> -ac 1 -ar 16000 -c:a pcm_s16le _work\gap.wav

python _tools\transcribe.py _work\gap.wav _work\gap-raw.json

# fusionar con offset exacto — no a mano
python _tools\merge_gap.py _work\raw-YYYY-MM-DD.json _work\gap-raw.json `
    --offset <inicio> --end <fin> --out _work\raw-YYYY-MM-DD-final.json

python _tools\verify_coverage.py _work\raw-YYYY-MM-DD-final.json   # repetir hasta OK
```

> **Corrección de la v1.2:** la v1.1 decía `-c copy`. **No sirve** para AAC→WAV: `-c copy` copia
> el codec original. Hay que forzar `-ac 1 -ar 16000 -c:a pcm_s16le`.

### Bucles de alucinación — sección nueva en v1.2

**Síntoma:** cientos de segmentos con la misma frase corta, sobre un tramo de 1 a 3 minutos.
Caso medido: una frase corta repetida 9 veces, más otra repetida 4 veces.

**Causa:** un **corte del audio**, silencio prolongado o ruido sin habla. Whisper no puede
emitir "silencio", así que repite la última frase.

**Confirmación:** `check_loops.py` reporta la racha con su duración.

**Solución:**

```powershell
# re-transcribir SOLO el tramo, con VAD activo
python -c "from faster_whisper import WhisperModel; ... vad_filter=True,
           vad_parameters=dict(threshold=0.35, min_silence_duration_ms=800) ..."
```

En el caso medido, el VAD devolvió **un solo segmento** sobre 112 s de audio: el 97 % era silencio.
Se conservó ese segmento y el resto del bucle se descartó. **No se perdió conversación.**

Después de corregir, **repetir `check_loops.py`** hasta 0 rachas.

### Errores conocidos (ya resueltos, no volver a chocar)

| Síntoma | Causa | Solución |
|---|---|---|
| `TypeError: open() got an unexpected keyword argument 'metadata_errors'` | `av 19` rompe faster-whisper | **Fijar `av<17`**: `pip install "av>=14,<17"` |
| El modelo "se descarga" 30 min sin avanzar (CPU casi 0) | El cliente de HuggingFace se cuelga | `python _tools/setup_model.py` (descarga directa, sin el cliente) |
| `SyntaxWarning: invalid escape sequence` | Ruta Windows dentro de un docstring | Usar `/` en el docstring |
| Carga del modelo tarda 50–80 s | Normal en CPU, sin GPU | No es un error |
| El job termina con exit 1 pero el JSON existe | PowerShell convierte el `SyntaxWarning` de stderr en error | Verificar el archivo, no el código de salida |
| `ERROR: No se encontró GROQ_API_KEY` | Falta la API key del proveedor Groq | Definir `GROQ_API_KEY` o pasar `--env-file`; con `--provider local` no hace falta |
| `Groq rechazó el request (HTTP 413)` | Bloque mayor al límite de Groq | No debería pasar con el troceado automático; reducir `groq_chunk_seconds` |

---

## 3. Análisis (etapa 3)

**`analisis.md` = el mapa de la reunión. Organiza, NO prioriza.**

| Hace | NO hace |
|---|---|
| Agrupa por tema | Decidir qué es importante |
| Extrae citas con timestamp | Redactar en prosa sin respaldo |
| Ordena cronológicamente | Proponer tickets |
| Señala vocabulario local | Cerrar dudas |
| Registra lo pospuesto | Interpretar lo que no se dijo |

### Marcas de procedencia (obligatorias)

| Marca | Significa |
|---|---|
| `[CITA 00:hh:mm]` | Está literalmente en el audio |
| `[INFERENCIA]` | Lo deduce el analista. **No se dijo.** |

**Formato del timestamp: `HH:MM:SS` completo.** Usar `[12:18]` rompe la verificación automática.

### Cómo citar sin equivocarse

`transcripcion.md` trae al principio un bloque comentado con **todos** los timestamps válidos:

```html
<!-- TIMESTAMPS: solo estos existen en esta transcripción. Copiar de acá, no de memoria.
[00:00:00]
[00:00:10]
...
-->
```

Y `find_quotes.py` localiza una frase y devuelve su timestamp exacto:

```powershell
python _tools\find_quotes.py _work\raw-YYYY-MM-DD-final.json frases.txt
```

> **Caso medido:** 15 de 75 citas tenían timestamps que no existían.
> **Caso medido:** 23 de 109 en el primer borrador. **Se detectaron y corrigieron con estas
> dos herramientas.** Nunca escribir timestamps de memoria.

### Estructura

Ver `_plantilla-carpeta/analisis.md`.

---

## 4. Resumen ejecutivo (etapa 4)

**`resumen.md` = el único documento que decide qué importa.** Se lee en 3 minutos.

### Estructura

```
En una línea · Tema 1 · Tema 2 · Transversal · Quedó abierto · Próximo paso
```

### Regla dura

> **Toda afirmación lleva `[CITA HH:MM:SS]` o va marcada `[INFERENCIA]`.**

### Prueba de promoción

`verify_meeting.py` busca en `resumen.md` los términos de `forbidden_terms` en
`pipeline.config.local.json`. Si aparecen, **falla**.

**El repo portable NO trae nombres de clientes.** Cada workspace los declara:

```json
{
  "forbidden_terms": ["<cliente>", "<sector local>", "<producto local>"],
  "subtitle_prefix": "Reunión — <proyecto>"
}
```

Si `forbidden_terms` está vacío, la verificación **avisa que no verificó** en vez de dar OK silencioso.

---

## 4½. Entregable `.docx` (etapa opcional)

```powershell
python _tools\build_docx.py <carpeta-reunion> --raw _work\raw-YYYY-MM-DD-final.json
```

- **Se niega a generar si `verify_pipeline.py` no pasó.** Un documento contaminado no sale del estudio.
- Genera `entregable-YYYY-MM-DD.docx` en la carpeta de la reunión.
- **Es el sexto archivo, opcional:** las reuniones internas no lo llevan.

### Regla de fuente de verdad

> El `.docx` se genera **desde** `resumen.md` y **nunca se edita a mano**.
> Si se edita, el `.md` deja de ser la fuente y la verificación pierde sentido.

Queda escrita en el pie de página de cada `.docx` generado. `verify_pipeline.py` avisa si
encuentra un `entregable-*.docx` (recordá regenerarlo si cambiás el `.md`).

**Conversión:** `#`→título, tablas markdown→tabla Word con bordes, `**`→negrita,
`[CITA hh:mm:ss]`→enlace interno al bloque de la transcripción, `-`→viñeta.

---

## 5. Pendientes (etapa 5)

**`_pendientes.md` es el único archivo que trasciende las reuniones.**

- Lo que quedó abierto en el análisis **sube** a `_pendientes.md` con ID `P-NN`.
- Cuando se resuelve, se marca `✅` con la reunión donde se cerró. **No se borra.**
- Al arrancar una reunión nueva, **se lee antes** de analizar el audio.

**Verificación:** el número de filas en «Quedó abierto» del análisis debe igualar el número de
`P-NN` de esa fecha en el registro. `verify_pipeline.py` lo comprueba.

**El registro es de cada workspace.** No se sincroniza entre proyectos: dos agentes escribiendo
P-33 en dos lugares distintos es un problema que no querés tener.

---

## 6. Decisión (etapa 6)

**Nunca automática.** El pipeline prepara el material; **el fundador crea los tickets**.

El pipeline **nunca escribe** en el sistema de tickets. No crea borradores, no propone alcance,
no redacta criterios de aceptación.

---

## Qué queda en cada carpeta de reunión

```
YYYY-MM-DD-<tema>[-2]\
├── README.md              ficha: fecha, duración, estado de cada etapa
├── grabacion-YYYY-MM-DD.<ext>
├── transcripcion.md       lo que se dijo       (inmutable)
├── analisis.md            lo que se entendió   (organizado)
├── resumen.md             lo que importa       (ejecutivo)
└── entregable-YYYY-MM-DD.docx    opcional, generado desde resumen.md
```

**Qué NO va en la carpeta:** WAV, JSON, scripts, temporales, borradores de ticket.

**Criterio:** un archivo pertenece a la carpeta si le sirve a un humano dentro de un año.

---

## Convención de nombres

```
YYYY-MM-DD-<tema-corto>        una reunión del día
YYYY-MM-DD-<tema-corto>-2      segunda reunión del mismo día
```

Minúsculas, con guiones, sin acentos. Si el tema no se conoce: `YYYY-MM-DD-reunion-1`.
`_tools/new_meeting.py` aplica la convención sola.

---

## Índice de reuniones

El registro vivo del workspace. Se completa al cerrar cada reunión, con los valores que devuelve
`verify_pipeline.py` — **medidos, no estimados**.

| Fecha | Carpeta | Audio | Cobertura | Bucles | Pendientes |
|---|---|---|---|---|---|
| `AAAA-MM-DD` | `AAAA-MM-DD-<tema>` | `grabacion-AAAA-MM-DD.<ext>` | `[%]` · hueco máx `[s]` | `[n]` | `[n]` P-NN |

**Caso real medido** (para referencia de valores típicos):

| Dato | Reunión corta | Reunión larga |
|---|---|---|
| Duración del audio | ~31 min | ~80 min |
| Cómputo de la transcripción | ~45 min | ~1 h 52 min |
| Cobertura | 96,2 % | 91,9 % |
| Hueco máximo | 13 s | 41 s |
| Bucles | 0 | **1 (corregido)** |

> **No ocultes un hueco de archivo.** Si una reunión figura en el registro de pendientes pero
> no tiene carpeta, anotá `[SIN CARPETA]` en vez de omitirla. Se pierde de vista solo si no
> queda escrito; no se inventa el contenido.

---

## Estructura del repo

```
meeting-pipeline\
├── PIPELINE.md              este archivo
├── README.md                instalación y uso en 3 comandos
├── requirements.txt
├── pipeline.config.json     valores genéricos
├── pipeline.config.local.json   (local, no versionado) nombres del cliente y umbrales
├── .gitignore
│
├── _tools\
│   ├── pipeline_config.py   configuración y resolución del modelo
│   ├── check_environment.py ¿el entorno puede correr el pipeline?
│   ├── verify_preflight.py  ¿el audio sirve? (antes de transcribir)
│   ├── transcribe.py        audio → JSON de segmentos (proveedor local o Groq)
│   ├── transcribe_groq.py   proveedor Groq: API, chunks, cuota, VAD y limpieza
│   ├── verify_coverage.py   ¿se perdió audio? (duración total o habla VAD)
│   ├── check_loops.py       ¿hay texto inventado?
│   ├── build_transcript.py  JSON → transcripcion.md (+ bloque de timestamps)
│   ├── verify_meeting.py    citas + promoción + pendientes
│   ├── verify_pipeline.py   PUERTA ÚNICA — corre todo
│   ├── merge_gap.py         fusión de re-pases con offset exacto
│   ├── find_quotes.py       frase → timestamp
│   ├── flatten.py           JSON → una línea por segmento (para leer)
│   ├── build_docx.py        resumen.md → entregable .docx
│   ├── new_meeting.py       crea la carpeta desde la plantilla
│   └── setup_model.py       descarga el modelo (portable, sin el cliente de HF)
│
├── scripts\                 atajos de Windows; delegan en _tools/*.py
│   ├── setup-model.ps1
│   └── new-meeting.ps1
│
├── _plantilla-carpeta\      los archivos vacíos como molde
├── examples\                audio sintético + reunión de ejemplo verificable
├── tests\                   pruebas offline del proveedor y de la cobertura VAD
├── _models\                 el modelo (ignorado por git)
└── _work\                   WAV y JSON temporales (ignorado por git)
```

---

## Verificaciones

```powershell
# la puerta única: corre todas
python _tools\verify_pipeline.py <carpeta-reunion> --raw _work\raw-YYYY-MM-DD-final.json
```

**`--raw` es obligatorio.** Sin él, las dos verificaciones que miran el audio no corren y el
`OK` no significaría nada. El script **rechaza** la invocación en vez de aprobar a medias:

```
USO INCORRECTO: falta --raw.
```

Para verificar solo los `.md` a sabiendas —por ejemplo mientras se redacta— existe el escape
explícito `--docs-only`, que marca cobertura y bucles como `⚠ SALTADO`.

| Check | Falla si |
|---|---|
| Cobertura | < 85 % o algún hueco > 45 s (sobre habla VAD si el raw trae `speech_vad`; si no, sobre duración total) |
| Bucles | alguna racha de ≥ 3 segmentos idénticos con `--strict-loops` |
| Citas | algún `[CITA]` no existe en la transcripción |
| Prueba de promoción | `resumen.md` contiene algún término de `forbidden_terms` |
| Pendientes | el análisis tiene abiertos sin fila en el registro |

Salida: una tabla con el estado de cada check y `RESULTADO: OK` o `RESULTADO: FALLA`.
Códigos: `0` OK (o OK parcial con `--docs-only`), `1` falla, `2` uso incorrecto.

---

## Lo que el pipeline NO hace

- **No escribe tickets** ni borradores de ticket.
- **No decide alcance.**
- **No modifica el sistema de tickets.**
- **No inventa:** lo que el audio no dice queda como `[NO DICHO EN REUNIÓN]`.
- **No automatiza el análisis ni el resumen:** esos los redacta el analista.
- **No atribuye voces:** sin diarización. No consta quién dijo cada cosa, y asignar hablantes
  sería una inferencia — exactamente lo que el pipeline prohíbe.

---

## Historial de versiones

| Versión | Fecha | Cambio |
|---|---|---|
| 1.0 | 03/12/2026 | Primera versión. 5 etapas, 5 archivos. |
| 1.1 | 04/12/2026 | Calibración del umbral de cobertura; formato `HH:MM:SS`; `verify_meeting.py`. |
| 1.2 | 07/12/2026 | **Bucles de alucinación** como verificación obligatoria; `verify_pipeline.py` como puerta única; `-c copy` → `pcm_s16le`; pase en background y costo real medido; etapa `.docx`; configuración por workspace; repo portable sin rutas ni nombres de cliente. |
| 1.3 | 07/12/2026 | **`--raw` obligatorio** en la puerta única (`--docs-only` como escape explícito); `verify_preflight.py` con criterio de **voz**, no de vocabulario; `check_environment.py`; el prevuelo deja de ser manual. |
| 1.4 | 07/12/2026 | **Rutas totalmente variables**: `reuniones_dir`, `work_dir`, `model_dir`, `pendientes_file`, `output_dir` en configuración, con precedencia flag > entorno > config > default. `check_environment.py` muestra de dónde sale cada ruta. Se distingue qué pide el agente (tema, tipo, asistentes) de lo que se configura una vez. |
| 1.5 | 29/12/2026 | **Proveedor Groq opcional**: `transcribe.py --provider groq`, prevuelo con Groq, troceado automático >25 MB, rate limiter persistente y reintentos; limpieza de alucinaciones sobre silencio con VAD; cobertura por habla VAD (`speech_vad`) manteniendo compatibilidad con raw local; suite de tests offline. El default del repo sigue siendo local. |
