"""Find the exact segment timestamps for quoted phrases.

Citations must exist literally in transcripcion.md. This locates a phrase in the
raw JSON and prints the timestamp(s) where it appears, so the cita is COPIED
instead of written from memory.

On 2026-12-07 the first draft of analisis.md had 23 of 109 citations pointing at
timestamps that did not exist. This script is how they were found and fixed.

Usage:
    python find_quotes.py <raw.json> <quotes.txt> [--json]

quotes.txt: one fragment per line; lines starting with # are ignored.
Matching is accent- and case-insensitive.
"""
import argparse
import json
import sys
import unicodedata


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def hhmmss(value: float) -> str:
    value = int(value)
    return "%02d:%02d:%02d" % (value // 3600, (value % 3600) // 60, value % 60)


def find(segments: list[dict], quote: str) -> list[dict]:
    needle = fold(quote)
    return [s for s in segments if needle in fold(s.get("text") or "")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw_json")
    parser.add_argument("quotes_txt")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    with open(args.raw_json, encoding="utf-8") as handle:
        segments = json.load(handle)["segments"]
    with open(args.quotes_txt, encoding="utf-8") as handle:
        quotes = [line.strip() for line in handle if line.strip() and not line.startswith("#")]

    results = []
    for quote in quotes:
        hits = find(segments, quote)
        results.append({
            "quote": quote,
            "timestamps": [hhmmss(s["start"]) for s in hits],
            "found": bool(hits),
        })

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return 0

    missing = 0
    for item in results:
        if not item["found"]:
            missing += 1
            print("NO ENCONTRADO  | %s" % item["quote"])
        else:
            print("%s | %s" % (", ".join(item["timestamps"]), item["quote"]))

    if missing:
        print(f"\n{missing} de {len(results)} no se encontraron en el audio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
