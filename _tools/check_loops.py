"""Detect Whisper repetition loops in a raw transcription JSON.

Whisper sometimes loops on a stretch of noise or a cut in the audio: it repeats
the same phrase many times and skips real content. Coverage verification does
NOT catch this — coverage measures where audio is missing, not where the text is
fake. On 2026-12-07 the main pass reported 91.86 % coverage with 0 gaps > 45 s
and still contained 17 hallucinated segments.

The signal is a run of identical consecutive segments.

Usage:
    python check_loops.py <raw.json> [--threshold 3] [--json]

Exit code 0 = no loops, 1 = loops found, 2 = bad arguments.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import load_config  # noqa: E402


def find_loops(segments: list[dict], threshold: int = 3) -> list[dict]:
    """Devuelve las rachas de `threshold` o mas segmentos consecutivos identicos."""
    runs: list[dict] = []
    current = None

    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            current = None
            continue
        if current is not None and current["text"] == text:
            current["count"] += 1
            current["end"] = seg["end"]
        else:
            if current is not None and current["count"] >= threshold:
                runs.append(current)
            current = {"text": text, "count": 1, "start": seg["start"], "end": seg["end"]}

    if current is not None and current["count"] >= threshold:
        runs.append(current)

    return runs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw_json")
    parser.add_argument("--threshold", type=int, default=None, help="segmentos identicos para considerarlo bucle")
    parser.add_argument("--json", action="store_true", help="salida JSON para consumo por otro script")
    args = parser.parse_args()

    threshold = args.threshold if args.threshold is not None else int(load_config()["max_repeat_run"])

    try:
        with open(args.raw_json, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        print(f"ERROR: no existe {args.raw_json}", file=sys.stderr)
        return 2

    segments = data.get("segments", [])
    runs = find_loops(segments, threshold)
    empty = sum(1 for s in segments if not (s.get("text") or "").strip())

    if args.json:
        print(json.dumps({
            "loops": runs,
            "threshold": threshold,
            "segments": len(segments),
            "empty": empty,
            "duration_covered": int(sum(s["end"] - s["start"] for s in segments)),
        }, ensure_ascii=False, indent=1))
        return 1 if runs else 0

    print(f"umbral        : rachas de >= {threshold} segmentos identicos")
    print(f"segmentos     : {len(segments)}")
    print(f"sin texto     : {empty}")
    print(f"bucles        : {len(runs)}")

    if runs:
        print("\nRachas detectadas:")
        for run in runs:
            print(f"  {int(run['start'])}-{int(run['end'])}  x{run['count']}  {run['text'][:70]}")
            print(f"      duracion de la racha: {int(run['end'] - run['start'])}s")
        print("\nRESULTADO: FALLA — re-transcribir el tramo con vad_filter=True")
        print("  Los bucles aparecen sobre ruido o sobre un corte de audio.")
        print("  Casi siempre hay que conservar solo los segmentos con habla real.")
        return 1

    print("\nRESULTADO: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
