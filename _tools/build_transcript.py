"""Render a raw transcription JSON as transcripcion.md.

Blocks of N minutes, plus an HTML comment block listing every timestamp that
exists in the transcription. That block is the point: citas are COPIED from it
instead of written from memory. On 2026-12-03, 15 of 75 citations were wrong
because the analyst wrote timestamps by hand.

Neither verify_meeting.py nor this script parses HTML comments, so the block is
free of side effects on verification.

Usage:
    python build_transcript.py <raw.json> --out transcripcion.md [--header <header.md>] [--block-minutes 5]
"""
import argparse
import json


def hhmmss(value: float) -> str:
    value = int(value)
    return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"


def build(data: dict, header: str = "", block_minutes: int = 5) -> str:
    duration = float(data["duration"])
    block = block_minutes * 60

    buckets: dict[int, list[dict]] = {}
    for seg in data["segments"]:
        buckets.setdefault(int(seg["start"] // block), []).append(seg)

    lines = []
    if header.strip():
        lines += [header.rstrip(), ""]

    lines.append("## Transcripción completa")
    lines.append("")
    model_label = data.get("model_label") or "medium · CPU int8"
    lines.append(f"*{len(data['segments'])} segmentos · duración {hhmmss(duration)} · modelo {model_label}*")
    lines.append("")
    lines.append("> Timestamp = inicio del segmento. **No se corrigió ni se completó nada por inferencia.**")

    lines.append("")
    lines.append("<!-- TIMESTAMPS: solo estos existen en esta transcripción. Copiar de acá, no de memoria.")
    for start in sorted(hhmmss(s["start"]) for s in data["segments"]):
        lines.append(f"[{start}]")
    lines.append("-->")
    lines.append("")

    for key in sorted(buckets):
        start, end = key * block, min((key + 1) * block, duration)
        lines.append(f"### {hhmmss(start)} – {hhmmss(end)}")
        lines.append("")
        for seg in buckets[key]:
            lines.append(f"**[{hhmmss(seg['start'])}]** {seg['text']}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw_json")
    parser.add_argument("--out", default=None)
    parser.add_argument("--header", default=None, help="markdown que va arriba de la transcripción")
    parser.add_argument("--block-minutes", type=int, default=5)
    args = parser.parse_args()

    with open(args.raw_json, encoding="utf-8") as handle:
        data = json.load(handle)

    header = ""
    if args.header:
        with open(args.header, encoding="utf-8") as handle:
            header = handle.read()

    text = build(data, header, args.block_minutes)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
        blocks = len({int(s["start"] // (args.block_minutes * 60)) for s in data["segments"]})
        print(f"escrito {args.out}: {blocks} bloques, {len(data['segments'])} segmentos")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
