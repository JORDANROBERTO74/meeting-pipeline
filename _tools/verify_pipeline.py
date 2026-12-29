"""Puerta única de verificación de una reunión.

Corre TODAS las verificaciones y devuelve un solo código de salida. La regla del
PIPELINE dice que la verificación es obligatoria; hasta ahora era un acto de
disciplina recordar cuatro comandos. Esto lo vuelve una propiedad del sistema.

Checks:
  1. Cobertura  — ¿se perdió audio?            (solo con --raw)
  2. Bucles     — ¿hay texto inventado?        (solo con --raw)
  3. Citas      — ¿toda [CITA] existe?
  4. ADR-001    — ¿el resumen nombra al cliente?
  5. Pendientes — ¿los abiertos están en el registro?

Las dos primeras miden cosas DISTINTAS: la cobertura dice dónde falta audio,
los bucles dicen dónde el audio es falso. El 2026-12-07 pasó la cobertura con
91,86 % y tenía 17 segmentos alucinados. Por eso van juntas.

Usage:
    python verify_pipeline.py <carpeta-reunion> [--raw <raw.json>] [--strict-loops]
                              [--pendientes <path>] [--allow-docx]

Exit code 0 = OK, 1 = FALLA, 2 = uso incorrecto.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_loops  # noqa: E402
import verify_coverage  # noqa: E402
import verify_meeting  # noqa: E402
from pipeline_config import (  # noqa: E402
    load_config,
    resolve_pendientes,
    resolve_raw,
    resolve_work_dir,
)

WARN = "⚠ SALTADO"
OK = "✅ OK"
FAIL = "❌ FALLA"


def check_coverage(raw_path: Path, config: dict) -> tuple[bool, list[str], str]:
    """Devuelve (aplicado, problemas, resumen en una linea)."""
    import json

    try:
        with open(raw_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return False, [f"no existe el raw: {raw_path}"], "no se pudo leer el raw"

    result = verify_coverage.analyze(
        data,
        float(config["min_coverage"]),
        float(config["max_gap_seconds"]),
    )
    if result.get("empty"):
        return True, ["la transcripción está vacía"], "vacía"

    problems = []
    if result["coverage"] < result["min_coverage"]:
        problems.append(
            f"cobertura {result['coverage']:.2%} < mínimo {result['min_coverage']:.0%}"
        )
    for start, end, gap in result["big_gaps"]:
        problems.append(
            f"hueco de {gap:.0f}s entre {verify_coverage.hhmmss(start)} y {verify_coverage.hhmmss(end)}"
        )

    basis_label = " (VAD)" if result.get("basis") == "vad" else ""
    summary = (
        f"{result['coverage']:.2%} cobertura{basis_label} · hueco máx "
        f"{max((g[2] for g in result['gaps']), default=0):.0f}s · "
        f"{len(result['big_gaps'])} huecos > {result['max_gap']:.0f}s"
    )
    return True, problems, summary


def verify_loops(raw_path: Path, config: dict, strict: bool) -> tuple[bool, list[str], str]:
    import json

    try:
        with open(raw_path, encoding="utf-8") as handle:
            segments = json.load(handle)["segments"]
    except FileNotFoundError:
        return False, [f"no existe el raw: {raw_path}"], "no se pudo leer el raw"

    threshold = int(config["max_repeat_run"])
    runs = check_loops.find_loops(segments, threshold)

    if not runs:
        return True, [], f"0 rachas de >= {threshold} segmentos idénticos"

    problems = []
    if strict:
        for run in runs:
            problems.append(
                f"bucle en {int(run['start'])}s: «{run['text'][:50]}» x{run['count']}"
            )
    summary = f"{len(runs)} rachas de >= {threshold} segmentos idénticos"
    return True, problems, summary


def check_docx(folder: Path, allow_docx: bool) -> list[str]:
    """Avisa si hay un .docx entregable sin que el resumen haya sido verificado.

    El .docx se genera DESDE resumen.md y nunca se edita a mano; si se edita, el
    .md deja de ser la fuente de verdad. No podemos detectar ediciones, pero si
    avisamos cuando aparece uno sin permiso explícito.
    """
    docx_files = sorted(folder.glob("entregable-*.docx"))
    if docx_files and not allow_docx:
        return [
            f"{f.name}: el .docx se genera desde resumen.md, no se edita a mano "
            f"(pasá --allow-docx si ya lo revisaste)"
        ]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("meeting_folder")
    parser.add_argument(
        "--raw",
        default=None,
        help="raw JSON para cobertura y bucles. OBLIGATORIO salvo con --docs-only",
    )
    parser.add_argument(
        "--docs-only",
        action="store_true",
        help="verifica solo los .md, saltando cobertura y bucles a sabiendas",
    )
    parser.add_argument(
        "--strict-loops",
        action="store_true",
        help="los bucles fallan la verificación en vez de solo avisar",
    )
    parser.add_argument("--pendientes", default=None)
    parser.add_argument("--allow-docx", action="store_true")
    args = parser.parse_args()

    folder = Path(args.meeting_folder)
    if not folder.is_dir():
        print(f"No es una carpeta: {folder}")
        return 2

    # Un OK sin haber mirado el audio es peor que ninguna verificación: la
    # disciplina de recordar cuatro comandos volveria por la puerta de atras.
    if not args.raw and not args.docs_only:
        print("USO INCORRECTO: falta --raw.")
        print("  Las dos verificaciones más importantes (¿se perdió audio? ¿hay texto")
        print("  inventado?) necesitan el raw.json. Sin ellas el OK no significa nada.")
        print("")
        print("  Correcto:   verify_pipeline.py <carpeta> --raw <raw.json>")
        print("              (--raw acepta ruta absoluta, o relativa a work_dir)")
        print("  Consciente: verify_pipeline.py <carpeta> --docs-only   (solo los .md)")
        return 2

    if args.docs_only and args.raw:
        print("USO INCORRECTO: --docs-only y --raw son excluyentes.")
        return 2

    config = load_config()
    raw_path = resolve_raw(args.raw, config) if args.raw else None
    if raw_path and not raw_path.exists() and not args.docs_only:
        print(f"USO INCORRECTO: no existe el raw: {raw_path}")
        print(f"  Se buscó '{args.raw}' tal cual y dentro de work_dir ({resolve_work_dir(config)})")
        return 2

    results: list[tuple[str, str, str, list[str]]] = []

    # 1 y 2 — dependen del raw
    if raw_path:
        applied, problems, summary = check_coverage(raw_path, config)
        results.append(("Cobertura", OK if not problems else FAIL, summary, problems))

        applied, problems, summary = verify_loops(raw_path, config, args.strict_loops)
        state = OK if not problems else (FAIL if args.strict_loops else "⚠ ADVERTENCIA")
        results.append(("Bucles", state, summary, problems))
    else:
        results.append(("Cobertura", WARN, "docs-only", []))
        results.append(("Bucles", WARN, "docs-only", []))

    # 3, 4, 5 — dependen de los .md
    pendientes = resolve_pendientes(folder, config, args.pendientes)
    print("── verificaciones de documentos ──")
    doc_problems = verify_meeting.run(folder, pendientes, quiet=False)
    results.append(("Citas + ADR-001 + Pendientes", OK if not doc_problems else FAIL, "", doc_problems))

    # Aviso del .docx
    docx_problems = check_docx(folder, args.allow_docx)
    if docx_problems:
        results.append(("Entregable .docx", "⚠ AVISO", "", docx_problems))

    # Resumen
    print("\n" + "=" * 70)
    print(f"{'CHECK':<32} {'ESTADO':<14} DETALLE")
    print("-" * 70)
    for name, state, summary, _ in results:
        print(f"{name:<32} {state:<14} {summary}")

    failures = [(n, p) for n, s, _, p in results if s == FAIL and p]
    print("=" * 70)

    if failures:
        print("\nRESULTADO: FALLA")
        for name, problems in failures:
            for problem in problems:
                print(f"  [{name}] {problem}")
        return 1

    skipped = [n for n, s, _, _ in results if s == WARN]
    if skipped:
        print(f"\nRESULTADO: OK (parcial — {', '.join(skipped)} sin verificar)")
        return 0

    warnings = [(n, p) for n, s, _, p in results if s.startswith("⚠") and p]
    if warnings:
        print("\nRESULTADO: OK con ADVERTENCIAS (usá --strict-loops para que fallen)")
        for name, problems in warnings:
            for problem in problems:
                print(f"  [{name}] {problem}")
        return 0

    print("\nRESULTADO: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
