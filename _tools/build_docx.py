"""Convierte el resumen.md de una reunión en un entregable .docx.

Regla de fuente de verdad: el .docx se genera DESDE resumen.md y nunca se edita a
mano. Si alguien lo edita, el .md deja de ser la fuente y la verificación pierde
sentido. Por eso este script se niega a correr si verify_pipeline no pasó.

Conversión determinista, sin LLM:
    # / ## / ###      -> Heading 1/2/3
    tablas markdown   -> tabla Word con encabezado en negrita y bordes
    **texto**         -> negrita
    [CITA HH:MM:SS]   -> enlace interno al bloque de la transcripción
    - item            -> viñeta
    ---               -> separador

Usage:
    python build_docx.py <carpeta-reunion> [--raw <raw.json>] [--force] [--out <path>]

Exit code 0 = generado, 1 = bloqueado por verificación, 2 = error de uso.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import load_config, resolve_output_dir  # noqa: E402

CITA_LINK_RE = re.compile(r"\[CITA (\d{2}:\d{2}:\d{2})\]")
CITA_RANGE_RE = re.compile(r"\[CITA (\d{2}:\d{2}:\d{2})\s*[–-]\s*(\d{2}:\d{2}:\d{2})\]")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
CODE_RE = re.compile(r"`([^`]+)`")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

ACCENT = RGBColor(0x1F, 0x3B, 0x57)


# ── formato de bajo nivel ────────────────────────────────────────────────────

def _set_cell_shading(cell, hex_color: str = "E8EDF2") -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().append(shd)


def _add_table_borders(table) -> None:
    tbl = table._tbl
    tblPr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:color"), "BFC9D4")
        borders.append(element)
    tblPr.append(borders)


def _add_internal_link(paragraph, anchor: str, text: str) -> None:
    """Hipervínculo interno a un bookmark de la transcripción."""
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("w:anchor"), anchor)
    run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F5FA9")
    rPr.append(color)

    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rPr.append(underline)

    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "18")
    rPr.append(size)

    run.append(rPr)
    text_el = OxmlElement("w:t")
    text_el.text = text
    run.append(text_el)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


# ── texto con formato inline ────────────────────────────────────────────────

def add_inline(paragraph, text: str, transcript_anchors: set[str] | None = None) -> None:
    """Interpreta negritas, código, links markdown y citas."""
    anchors = transcript_anchors or set()

    # Partimos por citas exactas: son las que se vuelven enlaces internos.
    position = 0
    for match in CITA_LINK_RE.finditer(text):
        if match.start() > position:
            _add_styled(paragraph, text[position:match.start()])
        stamp = match.group(1)
        label = f"[CITA {stamp}]"
        if stamp in anchors:
            _add_internal_link(paragraph, f"_Toc{cita_anchor(stamp)}", label)
        else:
            _add_styled(paragraph, label)
        position = match.end()

    if position < len(text):
        _add_styled(paragraph, text[position:])


def cita_anchor(stamp: str) -> str:
    return "cita_" + stamp.replace(":", "")


def _add_styled(paragraph, text: str) -> None:
    if not text:
        return
    # Citas de rango van como texto plano (el ancla solo vale para timestamp exacto).
    text = CITA_RANGE_RE.sub(lambda m: f"[CITA {m.group(1)} – {m.group(2)}]", text)

    pos = 0
    for match in BOLD_RE.finditer(text):
        if match.start() > pos:
            _add_plain(paragraph, text[pos:match.start()])
        run = paragraph.add_run(match.group(1))
        run.bold = True
        pos = match.end()
    if pos < len(text):
        _add_plain(paragraph, text[pos:])


def _add_plain(paragraph, text: str) -> None:
    pos = 0
    for match in CODE_RE.finditer(text):
        if match.start() > pos:
            _clean_links(paragraph, text[pos:match.start()])
        run = paragraph.add_run(match.group(1))
        run.font.name = "Consolas"
        run.font.size = Pt(9.5)
        pos = match.end()
    if pos < len(text):
        _clean_links(paragraph, text[pos:])


def _clean_links(paragraph, text: str) -> None:
    """Links markdown -> 'texto (url)' para no arrastrar sintaxis cruda."""
    if not text:
        return
    pos = 0
    for match in LINK_RE.finditer(text):
        if match.start() > pos:
            paragraph.add_run(text[pos:match.start()])
        paragraph.add_run(f"{match.group(1)} ({match.group(2)})")
        pos = match.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


# ── parsing markdown ────────────────────────────────────────────────────────

def parse_table_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def is_separator_row(line: str) -> bool:
    return bool(re.fullmatch(r"\|?[\s:|-]+\|?", line.strip())) and "-" in line


def collect_transcript_anchors(transcript_path: Path) -> set[str]:
    """Timestamps que existen en transcripcion.md."""
    if not transcript_path.exists():
        return set()
    text = transcript_path.read_text(encoding="utf-8")
    return set(re.findall(r"\*\*\[(\d{2}:\d{2}:\d{2})\]\*\*", text))


# ── construcción del documento ──────────────────────────────────────────────

def build(folder: Path, output_dir: str | None = None) -> Path:
    config = load_config()
    resumen = folder / "resumen.md"
    if not resumen.exists():
        raise SystemExit(f"ERROR: no existe {resumen}")

    anchors = collect_transcript_anchors(folder / "transcripcion.md")
    lines = resumen.read_text(encoding="utf-8").splitlines()

    doc = Document()

    # Estilo base
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    style.paragraph_format.space_after = Pt(6)

    for level in (1, 2, 3):
        heading = doc.styles[f"Heading {level}"]
        heading.font.color.rgb = ACCENT
        heading.font.name = "Calibri"

    # Pie
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = (
        f"Documento generado desde resumen.md — no editar a mano. "
        f"Fuente: transcripcion.md · {folder.name}"
    )
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in footer.runs:
        run.font.size = Pt(7.5)
        run.font.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)

    i = 0
    first_heading_done = False

    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        # Separador horizontal
        if stripped == "---":
            i += 1
            continue

        # Tabla
        if stripped.startswith("|") and i + 1 < len(lines) and is_separator_row(lines[i + 1]):
            header = parse_table_row(stripped)
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append(parse_table_row(lines[j]))
                j += 1

            table = doc.add_table(rows=1, cols=len(header))
            table.style = "Table Grid"
            _add_table_borders(table)

            for idx, cell_text in enumerate(header):
                cell = table.rows[0].cells[idx]
                cell.text = ""
                paragraph = cell.paragraphs[0]
                run = paragraph.add_run(cell_text.replace("**", ""))
                run.bold = True
                run.font.size = Pt(9.5)
                _set_cell_shading(cell)

            for row in rows:
                cells = table.add_row().cells
                for idx in range(len(header)):
                    value = row[idx] if idx < len(row) else ""
                    cells[idx].text = ""
                    paragraph = cells[idx].paragraphs[0]
                    add_inline(paragraph, value, anchors)
                    for run in paragraph.runs:
                        run.font.size = Pt(9.5)

            doc.add_paragraph()
            i = j
            continue

        # Títulos
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
            i += 1
            continue
        if stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
            i += 1
            continue
        if stripped.startswith("# "):
            if not first_heading_done:
                title = doc.add_heading(stripped[2:], level=0)
                title.alignment = WD_ALIGN_PARAGRAPH.LEFT
                first_heading_done = True
            else:
                doc.add_heading(stripped[2:], level=1)
            i += 1
            continue

        # Viñetas
        if stripped.startswith("- "):
            paragraph = doc.add_paragraph(style="List Bullet")
            add_inline(paragraph, stripped[2:], anchors)
            i += 1
            continue

        # Cita en bloque
        if stripped.startswith(">"):
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            add_inline(paragraph, stripped.lstrip("> ").strip(), anchors)
            for run in paragraph.runs:
                run.italic = True
                run.font.color.rgb = RGBColor(0x44, 0x4B, 0x52)
            i += 1
            continue

        # Párrafo normal
        if stripped:
            paragraph = doc.add_paragraph()
            add_inline(paragraph, stripped, anchors)
        i += 1

    out_dir = resolve_output_dir(folder, config, output_dir)
    out = out_dir / f"entregable-{folder.name[:10]}.docx"
    doc.save(out)
    return out


def verification_passes(folder: Path, raw: str | None, pendientes: str | None) -> tuple[bool, str]:
    """Corre verify_pipeline y devuelve (pasó, salida)."""
    cmd = [sys.executable, str(Path(__file__).with_name("verify_pipeline.py")), str(folder)]
    if raw:
        cmd += ["--raw", raw]
    if pendientes:
        cmd += ["--pendientes", pendientes]
    cmd += ["--allow-docx"]

    completed = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    return completed.returncode == 0, (completed.stdout or "") + (completed.stderr or "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("meeting_folder")
    parser.add_argument("--raw", default=None)
    parser.add_argument("--pendientes", default=None)
    parser.add_argument("--force", action="store_true", help="genera aunque la verificación falle")
    parser.add_argument(
        "--out",
        default=None,
        help="carpeta de salida (default: output_dir de la config, o la carpeta de la reunión)",
    )
    args = parser.parse_args()

    folder = Path(args.meeting_folder)
    if not folder.is_dir():
        print(f"No es una carpeta: {folder}")
        return 2

    passed, output = verification_passes(folder, args.raw, args.pendientes)
    if not passed and not args.force:
        print("BLOQUEADO: la verificación no pasó. El .docx sale DESDE resumen.md,")
        print("y un documento contaminado no puede salir del estudio.\n")
        tail = [line for line in output.splitlines() if line.strip()][-15:]
        print("\n".join(tail))
        print("\nUsá --force solo si ya revisaste por qué falla.")
        return 1
    if not passed:
        print("AVISO: la verificación falló pero se fuerza la generación (--force).\n")

    out = build(folder, args.out)
    print(f"generado: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
