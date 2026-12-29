"""Verify that a transcription covers the whole audio (or all detected speech).

Whisper can silently skip stretches of audio. This checks the union of the
segments against the real duration, or against the speech intervals detected by
Silero VAD when the raw includes ``speech_vad`` (proveedor Groq).

Why the VAD basis: Groq devuelve el fin de cada frase, no rellena las pausas.
Medir contra la duración total penalizaría el silencio y obligaría a inflar los
``end``. Con ``speech_vad`` la cobertura mide exactamente "¿falta habla?".
Los raw legados sin ``speech_vad`` siguen usando duración total, sin cambios.

The real signal is NOT a high coverage number by itself: the model leaves small
gaps at every pause between phrases. The signal is a SINGLE LARGE gap, which is
what happened on 2026-12-03 (Whisper dropped 5 minutes in one piece). Hence the
defaults below: coverage 85 %, max-gap 45 s.

Usage:
    python verify_coverage.py <raw.json> [--min-coverage 0.85] [--max-gap 45] [--json]

Exit code 0 = passes, 1 = fails, 2 = bad input.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import load_config  # noqa: E402


def hhmmss(value: float) -> str:
    value = int(value)
    return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"


def _merge(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cleaned = sorted((float(a), float(b)) for a, b in intervals if float(b) > float(a))
    merged: list[list[float]] = []
    for a, b in cleaned:
        if not merged or a > merged[-1][1] + 1e-6:
            merged.append([a, b])
        else:
            merged[-1][1] = max(merged[-1][1], b)
    return [(a, b) for a, b in merged]


def _span_analysis(duration: float, segments: list[dict]) -> tuple[float, list[tuple[float, float, float]]]:
    covered = 0.0
    gaps: list[tuple[float, float, float]] = []
    cursor = 0.0
    for seg in segments:
        if seg["start"] > cursor:
            gap = seg["start"] - cursor
            if gap > 0.5:
                gaps.append((cursor, seg["start"], gap))
        if seg["end"] > cursor:
            covered += seg["end"] - max(cursor, seg["start"])
            cursor = seg["end"]
    if duration > cursor:
        gap = duration - cursor
        if gap > 0.5:
            gaps.append((cursor, duration, gap))
    return covered, gaps


def _speech_analysis(
    duration: float, segments: list[dict], speech_raw
) -> tuple[list[tuple[float, float]], float, list[tuple[float, float, float]]]:
    speech: list[tuple[float, float]] = []
    if isinstance(speech_raw, list):
        for item in speech_raw:
            try:
                a, b = float(item[0]), float(item[1])
            except (TypeError, ValueError, IndexError):
                continue
            a, b = max(0.0, a), min(duration, b)
            if b > a:
                speech.append((a, b))
    speech = _merge(speech)
    if not speech:
        return [], 0.0, []

    seg_intervals: list[tuple[float, float]] = []
    for seg in segments:
        a, b = max(0.0, float(seg["start"])), min(duration, float(seg["end"]))
        if b > a:
            seg_intervals.append((a, b))
    seg_intervals = _merge(seg_intervals)

    # Intersección habla ∩ segmentos, para cubrir correctamente solapamientos.
    pieces: list[tuple[float, float]] = []
    for s, e in seg_intervals:
        for a, b in speech:
            lo, hi = max(s, a), min(e, b)
            if hi > lo:
                pieces.append((lo, hi))
    covered_intervals = _merge(pieces)
    total_speech = sum(b - a for a, b in speech)
    covered = sum(b - a for a, b in covered_intervals)

    gaps: list[tuple[float, float, float]] = []
    for a, b in speech:
        cursor = a
        for s, e in covered_intervals:
            if e <= cursor or s >= b:
                continue
            if s > cursor:
                gap = s - cursor
                if gap > 0.5:
                    gaps.append((cursor, s, gap))
            cursor = max(cursor, e)
            if cursor >= b:
                break
        if cursor < b:
            gap = b - cursor
            if gap > 0.5:
                gaps.append((cursor, b, gap))

    return speech, covered, gaps


def analyze(data: dict, min_coverage: float, max_gap: float) -> dict:
    """Calcula cobertura y huecos. Devuelve un dict listo para imprimir o serializar.

    Si el raw trae ``speech_vad`` la base es el habla detectada por VAD; si no,
    la duración total (compatibilidad con raw de faster-whisper y ejemplos).
    """
    duration = float(data["duration"])
    segments = sorted(data["segments"], key=lambda s: s["start"])
    if not segments:
        return {"empty": True, "duration": duration}

    span_covered, span_gaps = _span_analysis(duration, segments)
    span_coverage = span_covered / duration if duration else 0.0

    has_vad = "speech_vad" in data and isinstance(data.get("speech_vad"), list)
    if has_vad:
        speech, covered, gaps = _speech_analysis(duration, segments, data.get("speech_vad"))
        total_speech = sum(b - a for a, b in speech)
        coverage = covered / total_speech if total_speech else 0.0
        basis = "vad"
    else:
        gaps = span_gaps
        coverage = span_coverage
        total_speech = None
        basis = "duration"

    big_gaps = [g for g in gaps if g[2] > max_gap]
    result = {
        "empty": False,
        "duration": duration,
        "segments": len(segments),
        "coverage": coverage,
        "min_coverage": min_coverage,
        "max_gap": max_gap,
        "gaps": gaps,
        "big_gaps": big_gaps,
        "ok": coverage >= min_coverage and not big_gaps,
        "basis": basis,
        "span_coverage": span_coverage,
    }
    if total_speech is not None:
        result["speech_seconds"] = total_speech
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw_json")
    parser.add_argument("--min-coverage", type=float, default=None)
    parser.add_argument("--max-gap", type=float, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="solo el veredicto")
    args = parser.parse_args()

    config = load_config()
    min_coverage = args.min_coverage if args.min_coverage is not None else float(config["min_coverage"])
    max_gap = args.max_gap if args.max_gap is not None else float(config["max_gap_seconds"])

    try:
        with open(args.raw_json, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        print(f"ERROR: no existe {args.raw_json}", file=sys.stderr)
        return 2

    result = analyze(data, min_coverage, max_gap)

    if result.get("empty"):
        print("FALLA: la transcripción está vacía")
        return 1

    if args.json:
        payload = dict(result)
        payload["gaps"] = [{"start": s, "end": e, "gap": g} for s, e, g in result["gaps"]]
        payload["big_gaps"] = [{"start": s, "end": e, "gap": g} for s, e, g in result["big_gaps"]]
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0 if result["ok"] else 1

    if not args.quiet:
        basis_label = (
            f"habla detectada por VAD ({result.get('speech_seconds', 0):.2f}s)"
            if result.get("basis") == "vad"
            else "duración total del audio"
        )
        print(f"duración      : {hhmmss(result['duration'])}")
        print(f"segmentos     : {result['segments']}")
        print(f"base          : {basis_label}")
        if result.get("basis") == "vad":
            print(f"cobertura VAD : {result['coverage']:.2%} (mínimo {min_coverage:.0%})")
            print(f"span (info)   : {result.get('span_coverage', 0):.2%} sobre duración total")
        else:
            print(f"cobertura     : {result['coverage']:.2%} (mínimo {min_coverage:.0%})")
        print(f"huecos > 0.5s : {len(result['gaps'])}")
        print(f"huecos > {max_gap:.0f}s : {len(result['big_gaps'])}")
        if result["gaps"] and not args.quiet:
            print("\nHuecos:")
            for start, end, gap in result["gaps"]:
                flag = "  <-- REVISAR" if gap > max_gap else ""
                print(f"  {hhmmss(start)} – {hhmmss(end)}  ({gap:.0f}s){flag}")

    if not result["ok"]:
        print("\nRESULTADO: FALLA — re-transcribir los huecos marcados")
        print("  ffmpeg -y -i <audio> -ss <inicio> -t <duración> -ac 1 -ar 16000 -c:a pcm_s16le _work\\gap.wav")
        return 1

    print("\nRESULTADO: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
