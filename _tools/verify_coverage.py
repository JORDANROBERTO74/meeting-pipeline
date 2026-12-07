"""Verify that a transcription covers the whole audio.

Whisper can silently skip stretches of audio. This checks the union of the
segments against the real duration and reports gaps longer than max-gap.

The real signal is NOT a high coverage number: the model leaves small gaps at
every pause between phrases (1-15 s each). Those are silence, not lost content.
The signal is a SINGLE LARGE gap, which is what happened on 2026-12-03 (Whisper
dropped 5 minutes in one piece). Hence the defaults: coverage 85 %, max-gap 45 s.

Coverage is only ONE of two transparencies: it says where audio is missing.
It says nothing about where the text is fake — for that, see check_loops.py.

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


def analyze(data: dict, min_coverage: float, max_gap: float) -> dict:
    """Calcula cobertura y huecos. Devuelve un dict listo para imprimir o serializar."""
    duration = float(data["duration"])
    segments = sorted(data["segments"], key=lambda s: s["start"])
    if not segments:
        return {"empty": True, "duration": duration}

    covered = 0.0
    gaps = []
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

    coverage = covered / duration if duration else 0.0
    big_gaps = [g for g in gaps if g[2] > max_gap]

    return {
        "empty": False,
        "duration": duration,
        "segments": len(segments),
        "coverage": coverage,
        "min_coverage": min_coverage,
        "max_gap": max_gap,
        "gaps": gaps,
        "big_gaps": big_gaps,
        "ok": coverage >= min_coverage and not big_gaps,
    }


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
        print(f"duración      : {hhmmss(result['duration'])}")
        print(f"segmentos     : {result['segments']}")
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
