"""Transcribe audio with faster-whisper, writing raw segments to JSON.

Usage:
    python transcribe.py <audio> <out.json> [model_path]

Model resolution, in order:
    1. explicit <model_path> argument
    2. WHISPER_MODEL environment variable
    3. model_dir in pipeline.config.local.json
    4. _models/faster-whisper-medium, relative to this repo

device = cpu, compute_type = int8, language from pipeline.config.json
"""
import json
import os
import sys
import time
from pathlib import Path

from faster_whisper import WhisperModel

# Permite importar pipeline_config desde cualquier cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import load_config, resolve_model_path  # noqa: E402

CPU_THREADS = int(os.environ.get("WHISPER_THREADS", "8"))


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2

    audio, out_path = sys.argv[1], sys.argv[2]
    model_path = Path(sys.argv[3]) if len(sys.argv) > 3 else resolve_model_path()

    if not model_path.exists():
        print(f"ERROR: modelo no encontrado en {model_path}", file=sys.stderr)
        print("  Opcion 1: defini WHISPER_MODEL con la ruta al modelo", file=sys.stderr)
        print("  Opcion 2: corré scripts\\setup-model.ps1 para descargarlo", file=sys.stderr)
        return 3

    config = load_config()

    started = time.time()
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8", cpu_threads=CPU_THREADS)
    print(f"[modelo cargado en {time.time() - started:.1f}s]", flush=True)

    started = time.time()
    segments, info = model.transcribe(
        audio,
        language=config["language"],
        beam_size=5,
        vad_filter=False,
        condition_on_previous_text=False,
        temperature=0.0,
        log_progress=True,
    )

    rows = []
    for seg in segments:
        rows.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip()})

    payload = {
        "duration": info.duration,
        "language": info.language,
        "language_probability": info.language_probability,
        "model": str(model_path),
        "segments": rows,
    }
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)

    print(f"[FIN] {len(rows)} segmentos en {time.time() - started:.0f}s -> {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
