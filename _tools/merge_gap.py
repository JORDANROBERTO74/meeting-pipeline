"""Merge a re-transcribed gap into a raw transcription JSON.

Whisper can drop a stretch of audio; the fix is to re-transcribe just that
stretch and splice it back. This is that splice, done mechanically so the
timestamps stay exact.

The PIPELINE used to say "sumar el offset a cada segmento" by hand. That is
where timestamps drift, and a drifted timestamp breaks every citation.

Usage:
    python merge_gap.py <base.json> <gap.json> --offset <s> --end <s> --out <merged.json>

  <base.json>  raw JSON of the main pass
  <gap.json>   raw JSON of the re-transcribed gap (starts at 0.0)
  --offset     audio second where the gap begins
  --end        audio second where the gap ends (end of the replaced stretch)

Any base segment touching [offset, end) is dropped; the gap segments,
shifted by offset, take its place. Everything else is untouched.
"""
import argparse
import json


def merge(base: dict, gap: dict, offset: float, end: float) -> tuple[dict, int, int]:
    kept = [s for s in base["segments"] if not (s["end"] > offset and s["start"] < end)]
    dropped = len(base["segments"]) - len(kept)

    shifted = [
        {
            "start": round(s["start"] + offset, 2),
            "end": round(s["end"] + offset, 2),
            "text": s["text"],
        }
        for s in gap["segments"]
    ]

    merged = sorted(kept + shifted, key=lambda s: s["start"])

    payload = dict(base)
    payload["segments"] = merged
    payload["duration"] = max(base["duration"], gap.get("duration", 0.0) + offset)
    return payload, dropped, len(shifted)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_json")
    parser.add_argument("gap_json")
    parser.add_argument("--offset", type=float, required=True)
    parser.add_argument("--end", type=float, required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.base_json, encoding="utf-8") as handle:
        base = json.load(handle)
    with open(args.gap_json, encoding="utf-8") as handle:
        gap = json.load(handle)

    payload, dropped, added = merge(base, gap, args.offset, args.end)

    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)

    print(
        f"fusion {args.offset:.0f}s-{args.end:.0f}s: -{dropped} del pase principal, "
        f"+{added} del re-pase -> {len(payload['segments'])} segmentos en {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
