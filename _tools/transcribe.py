"""Transcribe audio with local faster-whisper or the hosted Groq provider.

Usage:
    python transcribe.py <audio> <out.json> [model_path]
    python transcribe.py <audio> <out.json> --provider groq [--model whisper-large-v3-turbo]

El proveedor se resuelve así: --provider > MEETING_TRANSCRIPTION_PROVIDER >
transcription_provider de la config > "local" (default del repo portable).
Para Groq la API key se lee de GROQ_API_KEY o de --env-file.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import (  # noqa: E402
    load_config,
    resolve_model_path,
    resolve_transcription_provider,
)

CPU_THREADS = int(os.environ.get("WHISPER_THREADS", "8"))


def _run_local(
    audio: str,
    out_path: str,
    *,
    config: dict,
    cli_model: str | None,
) -> int:
    from faster_whisper import WhisperModel

    model_path = resolve_model_path(config, cli_model)
    if not Path(model_path).exists():
        print(f"ERROR: modelo no encontrado en {model_path}", file=sys.stderr)
        print("  Opcion 1: defini WHISPER_MODEL con la ruta al modelo", file=sys.stderr)
        print("  Opcion 2: corré scripts\\setup-model.ps1 para descargarlo", file=sys.stderr)
        return 3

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
        "provider": "local",
        "segments": rows,
    }
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)

    print(f"[FIN] {len(rows)} segmentos en {time.time() - started:.0f}s -> {out_path}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("audio")
    parser.add_argument("out_json")
    parser.add_argument("model_path", nargs="?", default=None,
                        help="ruta de modelo local (compatibilidad con la invocación vieja)")
    parser.add_argument("--provider", choices=["local", "groq"], default=None,
                        help="override del proveedor configurado")
    parser.add_argument("--model", default=None,
                        help="modelo de Groq o ruta de modelo local")
    parser.add_argument("--env-file", default=None,
                        help="archivo con GROQ_API_KEY (solo proveedor groq)")
    parser.add_argument("--resume", action="store_true",
                        help="con Groq, reutilizar respuestas por bloque ya guardadas")
    args = parser.parse_args()

    try:
        config = load_config()
        provider = resolve_transcription_provider(config, args.provider)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if provider == "groq":
        if args.model_path:
            print(
                "ERROR: el argumento posicional model_path es solo para el proveedor local. "
                "Con Groq usá --model <id>.",
                file=sys.stderr,
            )
            return 2
        from transcribe_groq import GroqError, transcribe_file

        try:
            transcribe_file(
                args.audio,
                args.out_json,
                config=config,
                model=args.model,
                env_file=args.env_file,
                resume=args.resume,
            )
        except GroqError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.env_file:
        print("AVISO: --env-file se ignora con el proveedor local", file=sys.stderr)
    if args.resume:
        print("AVISO: --resume se ignora con el proveedor local", file=sys.stderr)
    return _run_local(
        args.audio,
        args.out_json,
        config=config,
        cli_model=args.model or args.model_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
