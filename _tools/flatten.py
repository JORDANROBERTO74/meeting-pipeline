"""Flatten a raw JSON into one line per segment, for reading the meeting.

Reading 966 JSON objects is slow and expensive; reading one line per segment is
how the analyst actually reads a meeting.

Usage:
    python flatten.py <raw.json> [--out lectura.txt]

Without --out, writes to stdout.
"""
import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw_json")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    with open(args.raw_json, encoding="utf-8") as handle:
        data = json.load(handle)

    lines = ["[%d] %s" % (int(seg["start"]), seg["text"]) for seg in data["segments"]]
    text = "\n".join(lines) + "\n"

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
        print("escrito %s: %d lineas" % (args.out, len(lines)))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
