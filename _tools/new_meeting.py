"""Crea la carpeta de una reunión a partir de la plantilla.

Convención de nombres:

    YYYY-MM-DD-<tema-corto>        primera reunión del día
    YYYY-MM-DD-<tema-corto>-2      segunda reunión del mismo día

Minúsculas, con guiones, sin acentos. Si la carpeta del día ya existe, agrega
-2, -3... automáticamente.

La carpeta de reuniones, en orden:
    1. --reuniones
    2. MEETING_REUNIONES_DIR
    3. reuniones_dir en la config del workspace
    4. <cwd>/01-REUNIONES

Usage:
    python new_meeting.py --tema "revision-features"
    python new_meeting.py --tema "reunion-1" --fecha 2026-12-07 --reuniones ./01-REUNIONES

Exit code 0 = creada, 2 = error de uso.
"""
import argparse
import datetime
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import REPO_ROOT, load_config, resolve_reuniones_dir  # noqa: E402


def slugify(text: str) -> str:
    """minúsculas, sin acentos, solo [a-z0-9-]."""
    text = text.lower()
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    cleaned = []
    for char in stripped:
        if char.isalnum() and char.isascii():
            cleaned.append(char)
        elif char in " -_/":
            cleaned.append("-")
    slug = "".join(cleaned)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-")


def next_name(base_dir: Path, base: str) -> str:
    """Primer nombre libre: base, base-2, base-3..."""
    if not (base_dir / base).exists():
        return base
    suffix = 2
    while (base_dir / f"{base}-{suffix}").exists():
        suffix += 1
    return f"{base}-{suffix}"


def create(fecha: str, tema: str, reuniones: Path | None) -> Path:
    template = REPO_ROOT / "_plantilla-carpeta"
    if not template.is_dir():
        raise SystemExit(f"ERROR: no existe la plantilla en {template}")

    slug = slugify(tema)
    if not slug:
        raise SystemExit(f"ERROR: el tema '{tema}' no produce un nombre válido")

    if reuniones is None:
        reuniones = Path.cwd() / "01-REUNIONES"

    reuniones.mkdir(parents=True, exist_ok=True)

    name = next_name(reuniones, f"{fecha}-{slug}")
    target = reuniones / name
    target.mkdir()

    for source in sorted(template.glob("*.md")):
        content = source.read_text(encoding="utf-8")
        content = content.replace("YYYY-MM-DD", fecha).replace("<tema>", slug)
        (target / source.name).write_text(content, encoding="utf-8")

    return target


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--tema", default="reunion-1", help="tema corto de la reunión")
    parser.add_argument(
        "--fecha",
        default=datetime.date.today().isoformat(),
        help="YYYY-MM-DD (default: hoy)",
    )
    parser.add_argument("--reuniones", default=None, help="carpeta donde crear la reunión")
    args = parser.parse_args()

    try:
        datetime.date.fromisoformat(args.fecha)
    except ValueError:
        print(f"ERROR: '{args.fecha}' no es una fecha YYYY-MM-DD válida")
        return 2

    config = load_config()
    reuniones = Path(args.reuniones) if args.reuniones else resolve_reuniones_dir(config)

    if reuniones is None:
        reuniones = Path.cwd() / "01-REUNIONES"
        print(f"AVISO: reuniones_dir no declarado; usando {reuniones}")

    target = create(args.fecha, args.tema, reuniones)

    print("Carpeta creada:")
    print(f"  {target}")
    print()
    print("Siguiente paso: copiar la grabación ahí y correr el prevuelo.")
    print(f"  python _tools{chr(92)}verify_preflight.py <audio>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
