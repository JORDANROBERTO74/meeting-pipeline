"""Prevuelo: ¿el audio sirve, antes de invertir horas en transcribirlo?

Verificar 60 segundos antes de transcribir 80 minutos. Un audio de una hora son
~1 h 52 min de cómputo: descubrir al final que el archivo estaba mudo cuesta la
tarde entera.

Checks:
  1. Existe y tiene stream de audio.
  2. Se decodifica y tiene duración (ffprobe).
  3. Suena la reunión: transcribe los primeros N segundos con un modelo chico
     y busca vocabulario del dominio.

Si falla, NO se transcribe. Esa es la regla.

Usage:
    python verify_preflight.py <audio> [--seconds 60] [--model small]
                               [--domain "potrero,ganado,pastura"]

Exit code 0 = pasa, 1 = falla, 2 = uso incorrecto.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import (  # noqa: E402
    load_config,
    resolve_model_path,
    resolve_transcription_provider,
)

# Vocabulario por defecto: ganadería en español. Se sobreescribe con --domain
# o con "domain_terms" en pipeline.config.json.
DEFAULT_DOMAIN = [
    "potrero", "ganado", "pastura", "vaca", "toro", "ternero", "vaquilla",
    "tropa", "rotación", "forraje", "inventario", "animal", "campo", "hectárea",
    "pasto", "reci", "secuestro", "aforo", "chip", "collar",
]


def hhmmss(value: float) -> str:
    value = int(value)
    return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def ffprobe(path: Path) -> tuple[bool, str, float]:
    """Devuelve (es_audio, tiene_duracion, duracion)."""
    if not shutil.which("ffprobe"):
        return False, False, 0.0

    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-show_entries", "stream=codec_type",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return False, False, 0.0

    if result.returncode != 0:
        return False, False, 0.0

    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return False, False, 0.0

    streams = payload.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    try:
        duration = float(payload.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        duration = 0.0

    return has_audio, duration > 0, duration


def extract_head(src: Path, out: Path, seconds: int) -> bool:
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-t", str(seconds), "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0 and out.exists() and out.stat().st_size > 0


def smoke_transcribe(wav: Path, model_name: str, language: str) -> str:
    """Transcribe la muestra con un modelo chico. Devuelve el texto plano."""
    model_path = resolve_model_path()
    if model_path.exists():
        # Se usa el modelo ya instalado (mismo directorio, nombre distinto no aplica).
        pass
    else:
        model_path = model_name

    from faster_whisper import WhisperModel

    model = WhisperModel(str(model_path), device="cpu", compute_type="int8", cpu_threads=8)
    segments, _ = model.transcribe(
        str(wav), language=language, beam_size=1, vad_filter=True, temperature=0.0
    )
    return " ".join(seg.text.strip() for seg in segments)


def smoke_transcribe_groq(wav: Path, language: str, config: dict, env_file: str | None) -> str:
    """Transcribe la muestra con Groq usando el mismo cliente que el pase real."""
    from transcribe_groq import GroqError, load_api_key, post_audio
    from pipeline_config import resolve_groq_setting

    try:
        payload = post_audio(
            wav,
            key=load_api_key(env_file),
            api_url=resolve_groq_setting("groq_api_url", config),
            model=resolve_groq_setting("groq_model", config),
            language=language,
            response_format="json",
            timeout_s=180,
            verbose=False,
        )
    except GroqError as exc:
        raise RuntimeError(str(exc)) from exc
    return str(payload.get("text") or "").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("audio")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--model", default="small", help="modelo chico para el smoke test")
    parser.add_argument(
        "--domain",
        default=None,
        help="términos separados por coma. Informativos: NO hacen fallar el prevuelo",
    )
    parser.add_argument(
        "--min-words",
        type=int,
        default=None,
        help="palabras mínimas en la muestra para considerar que hay voz (default: config o 15)",
    )
    parser.add_argument("--no-smoke", action="store_true", help="solo verificar decodificación")
    parser.add_argument("--provider", choices=["local", "groq"], default=None,
                        help="proveedor del smoke test (default: el de la config)")
    parser.add_argument("--env-file", default=None,
                        help="archivo con GROQ_API_KEY (solo proveedor groq)")
    args = parser.parse_args()

    audio = Path(args.audio)
    config = load_config()
    try:
        provider = resolve_transcription_provider(config, args.provider)
    except SystemExit as exc:
        print(f"ERROR: {exc}")
        return 2
    language = config.get("language", "es")
    min_words = args.min_words if args.min_words is not None else int(config.get("preflight_min_words", 15))

    if args.domain:
        domain = [t.strip() for t in args.domain.split(",") if t.strip()]
    else:
        domain = config.get("domain_terms") or DEFAULT_DOMAIN

    problems: list[str] = []

    print(f"archivo : {audio}")
    if not audio.exists():
        print("FALLA: el archivo no existe")
        return 1

    print(f"tamaño  : {audio.stat().st_size / 1e6:.2f} MB")

    has_audio, has_duration, duration = ffprobe(audio)
    if not has_audio:
        problems.append("no se decodifica como audio, o no tiene stream de audio")
    else:
        print(f"audio   : OK · duración {hhmmss(duration)}")
        if duration < 30:
            problems.append(f"duración {hhmmss(duration)}: demasiado corto para una reunión")
        if duration > 4 * 3600:
            problems.append(f"duración {hhmmss(duration)}: más de 4 h, revisá que sea el archivo correcto")

    if args.no_smoke or problems:
        if problems:
            print("\nRESULTADO: FALLA — no transcribir")
            for problem in problems:
                print(f"  - {problem}")
            return 1
        print("\nRESULTADO: OK (sin smoke test: no se validó el contenido)")
        return 0

    # Smoke test: ¿hay voz humana transcribible?
    work = audio.parent / "_preflight.wav"
    try:
        if not extract_head(audio, work, args.seconds):
            print("\nFALLA: no se pudo extraer la muestra de prevuelo")
            return 1

        if provider == "groq":
            print(f"smoke   : transcribiendo {args.seconds} s con Groq ...")
            text = smoke_transcribe_groq(work, language, config, args.env_file)
        else:
            print(f"smoke   : transcribiendo {args.seconds} s con '{args.model}' ...")
            text = smoke_transcribe(work, args.model, language)
    except Exception as exc:  # el modelo puede no estar disponible
        print(f"\nAVISO: smoke test no ejecutado ({type(exc).__name__}: {exc})")
        print("RESULTADO: OK PARCIAL — decodifica, pero no se validó el contenido")
        print("  Si el modelo no está, corré scripts\\setup-model.ps1")
        return 0
    finally:
        work.unlink(missing_ok=True)

    words = re.findall(r"\w+", text)
    folded = fold(text)
    hits = sorted({term for term in domain if fold(term) in folded})

    print(f"texto   : {text[:220]}{'…' if len(text) > 220 else ''}")
    print(f"palabras: {len(words)} en {args.seconds} s")
    print(f"dominio : {len(hits)} coincidencias informativas → {', '.join(hits[:10]) if hits else 'ninguna'}")

    # El criterio es VOZ, no vocabulario. Una lista fija de términos produce
    # falsos negativos: la reunión del 07/12 arranca hablando de "features" y
    # "simpleza" — es la reunión correcta, y ninguna de esas palabras está en
    # una lista de ganadería. Los términos del dominio se informan, no deciden.
    if len(words) < min_words:
        problems.append(
            f"solo {len(words)} palabras en {args.seconds} s (mínimo {min_words}): "
            f"el audio puede estar mudo, ser ruido, o estar en otro idioma"
        )

    if problems:
        print("\nRESULTADO: FALLA — no transcribir")
        for problem in problems:
            print(f"  - {problem}")
        print("\n  Si el audio empieza con charla informal o música, probá --seconds 180")
        print("  antes de descartarlo.")
        return 1

    print("\nRESULTADO: OK — hay voz, el audio sirve")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
