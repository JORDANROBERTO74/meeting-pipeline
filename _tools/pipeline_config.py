"""Configuración del pipeline por workspace.

Lee `pipeline.config.json` de la raíz del repo y lo superpone con
`pipeline.config.local.json` si existe. Asi el repo portable trae valores
genericos y cada workspace guarda los suyos (nombres del cliente, umbrales).

Los defaults de abajo son los del PIPELINE.md v1.1 medidos sobre audio real.
"""
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULTS = {
    "language": "es",
    "min_coverage": 0.85,
    "max_gap_seconds": 45.0,
    "max_repeat_run": 3,
    "preflight_min_words": 15,
    "forbidden_terms": [],
    "subtitle_prefix": "Reunión",
}


def load_config(repo_root: Path | None = None) -> dict:
    """Devuelve la configuracion efectiva: defaults < pipeline.config.json < .local.json."""
    root = Path(repo_root) if repo_root else REPO_ROOT
    config = dict(DEFAULTS)

    for name in ("pipeline.config.json", "pipeline.config.local.json"):
        path = root / name
        if not path.exists():
            continue
        try:
            # utf-8-sig: tolera el BOM que agregan Notepad y PowerShell al guardar.
            with open(path, encoding="utf-8-sig") as handle:
                loaded = json.load(handle)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"ERROR: {path} no es JSON valido: {exc}") from exc
        if not isinstance(loaded, dict):
            raise SystemExit(f"ERROR: {path} debe contener un objeto JSON")
        config.update(loaded)

    return config


def resolve_model_path() -> Path:
    """Ruta del modelo: WHISPER_MODEL, o _models/ relativo al repo."""
    import os

    env = os.environ.get("WHISPER_MODEL")
    if env:
        return Path(env)
    return REPO_ROOT / "_models" / "faster-whisper-medium"
