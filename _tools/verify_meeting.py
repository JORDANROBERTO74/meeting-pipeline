"""Verify a meeting's documents against its transcript.

Checks:
  1. Every [CITA hh:mm:ss] in analisis.md and resumen.md exists in transcripcion.md.
  2. resumen.md is free of the terms listed in pipeline.config.json (promotion test).
  3. Every "Quedó abierto" row in analisis.md has a matching P-NN in _pendientes.md.

The forbidden terms are per workspace configuration, NOT code: what counts as a
client name differs between projects. Put them in pipeline.config.local.json.

Usage:
    python verify_meeting.py <meeting_folder> [--pendientes <path>]

Exit code 0 = passes, 1 = fails, 2 = bad input.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import load_config, resolve_pendientes  # noqa: E402

CITA_RE = re.compile(r"\[CITA (\d{2}:\d{2}:\d{2})\]")
RANGE_CITA_RE = re.compile(r"\[CITA \d{2}:\d{2}:\d{2}(?: – | – |-)\d{2}:\d{2}:\d{2}\]")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def check_citations(folder: Path, transcript: str) -> list[str]:
    problems = []
    for name in ("analisis.md", "resumen.md"):
        path = folder / name
        if not path.exists():
            problems.append(f"{name}: no existe")
            print(f"  {name}: NO EXISTE")
            continue
        cited = sorted(set(CITA_RE.findall(read(path))))
        missing = [ts for ts in cited if f"[{ts}]" not in transcript]
        print(f"  {name}: {len(cited)} citas · {len(missing)} no existen en la transcripción")
        for ts in missing:
            problems.append(f"{name}: [CITA {ts}] no está en transcripcion.md")
    return problems


def check_contamination(folder: Path, forbidden: list[str]) -> list[str]:
    problems = []
    path = folder / "resumen.md"
    if not path.exists():
        return problems
    if not forbidden:
        print("  resumen.md: SIN VERIFICAR — forbidden_terms vacío en la configuración del workspace")
        return problems
    text = read(path)
    hits = [term for term in forbidden if term.lower() in text.lower()]
    if hits:
        for term in hits:
            problems.append(f"resumen.md: contiene «{term}» (falla la prueba de promoción)")
        print(f"  resumen.md: CONTAMINADO — {', '.join(hits)}")
    else:
        print(f"  resumen.md: limpio de {len(forbidden)} términos prohibidos")
    return problems


def check_pendientes(folder: Path, pendientes: Path) -> list[str]:
    problems = []
    analisis = folder / "analisis.md"
    if not analisis.exists():
        return problems
    if not pendientes.exists():
        print(f"  AVISO: no existe el registro {pendientes}")
        return problems

    text = read(analisis)
    marker = "## Quedó abierto"
    if marker not in text:
        print("  analisis.md: sin sección 'Quedó abierto'")
        return problems

    section = text.split(marker, 1)[1]
    rows = len(re.findall(r"^\| \d+ \|", section, re.MULTILINE))

    # El registro es vivo (crece con otras reuniones y encoge cuando un pendiente se
    # cierra), asi que se comprueba COBERTURA, no igualdad: ningun P-NN de esta
    # reunion puede faltar del registro.
    registry = read(pendientes)
    registered_ids = set(re.findall(r"^\| (P-\d+) \|", registry, re.MULTILINE))

    # Fecha de la reunion, en los dos formatos que usa el registro: 2026-12-03 y 03/12/2026.
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", folder.name)
    if m:
        y, mo, d = m.groups()
        stamps = (f"{y}-{mo}-{d}", f"{d}/{mo}/{y}", f"{int(d)}/{int(mo)}/{y}")
    else:
        stamps = ()

    origin_ids = set()
    for line in registry.splitlines():
        pid = re.match(r"^\| (P-\d+) \|", line)
        if pid and any(s in line for s in stamps):
            origin_ids.add(pid.group(1))

    missing = origin_ids - registered_ids
    print(
        f"  analisis: {rows} abiertos · registro: {len(registered_ids)} pendientes · "
        f"de esta reunion: {len(origin_ids)}"
    )
    if rows and not origin_ids:
        problems.append(
            "el analisis abre pendientes pero el registro no tiene ninguno con la fecha de esta reunion"
        )
    if missing:
        problems.append(f"pendientes de esta reunion sin fila en el registro: {sorted(missing)}")
    return problems


def run(folder: Path, pendientes: Path | None = None, quiet: bool = False) -> list[str]:
    """Corre las tres verificaciones y devuelve la lista de problemas."""
    def out(msg: str = "") -> None:
        if not quiet:
            print(msg)

    if not folder.is_dir():
        print(f"No es una carpeta: {folder}")
        return [f"no es una carpeta: {folder}"]

    transcript_path = folder / "transcripcion.md"
    if not transcript_path.exists():
        print("FALLA: falta transcripcion.md")
        return ["falta transcripcion.md"]

    config = load_config()
    forbidden = config.get("forbidden_terms") or []

    # "auto" (default) = <reunion>/../_pendientes.md; la config puede fijar otra ruta.
    pendientes = resolve_pendientes(folder, config, pendientes) if pendientes is None else Path(pendientes)
    if not pendientes.exists():
        pendientes = None

    out("Citas:")
    problems = check_citations(folder, read(transcript_path))

    out("")
    out("Prueba de promoción (ADR-001):")
    problems += check_contamination(folder, forbidden)

    out("")
    out("Pendientes:")
    if pendientes is None:
        out("  AVISO: no se encontró _pendientes.md; check omitido")
    else:
        problems += check_pendientes(folder, Path(pendientes))

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("meeting_folder")
    parser.add_argument("--pendientes", default=None)
    args = parser.parse_args()

    folder = Path(args.meeting_folder)
    if not folder.is_dir():
        print(f"No es una carpeta: {folder}")
        return 2

    pendientes = Path(args.pendientes) if args.pendientes else None
    problems = run(folder, pendientes)

    if problems:
        print("\nRESULTADO: FALLA")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nRESULTADO: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
