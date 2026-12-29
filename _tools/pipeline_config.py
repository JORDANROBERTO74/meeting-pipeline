"""Configuración del pipeline por workspace, y resolución de todas las rutas.

Ninguna ruta a datos vive en el código. La precedencia es siempre:

    flag de línea de comandos  >  variable de entorno  >  config local  >  default relativo al repo

`pipeline.config.json` (versionado) trae valores genéricos.
`pipeline.config.local.json` (NO versionado) guarda lo de cada workspace: dónde
están las reuniones, dónde el modelo, y los nombres que no pueden salir en un
resumen.

Ese archivo también puede llamarse `meeting-pipeline.config.json` en la raíz del
proyecto que consume el pipeline, y definirse por `MEETING_PIPELINE_CONFIG`.

Rutas soportadas en la config:

    reuniones_dir     carpeta donde viven las carpetas de reunión
    work_dir          temporales (wav, raw.json). Default: <repo>/_work
    model_dir         el modelo de whisper. Default: <repo>/_models/faster-whisper-medium
    pendientes_file   el registro de pendientes. "auto" (default) = <reunion>/../_pendientes.md
    output_dir        dónde escribe build_docx.py. "auto" (default) = la carpeta de la reunión

Las rutas relativas se resuelven contra la raíz del repo, salvo `pendientes_file`
y `output_dir` en "auto", que son relativas a la reunión.

Los defaults de abajo son los medidos sobre audio real y documentados en PIPELINE.md.
"""
import json
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

AUTO = "auto"

DEFAULTS = {
    "language": "es",
    "min_coverage": 0.85,
    "max_gap_seconds": 45.0,
    "max_repeat_run": 3,
    "preflight_min_words": 15,
    "forbidden_terms": [],
    "subtitle_prefix": "Reunión",
    # Rutas. Vacío o "auto" = default relativo al repo.
    "reuniones_dir": "",
    "work_dir": "",
    "model_dir": "",
    "pendientes_file": AUTO,
    "output_dir": AUTO,
    # Transcripción. El repo es portable: el default es local; un workspace que
    # quiera Groq lo declara en su config local (o por variable de entorno).
    "transcription_provider": "local",
    "groq_model": "whisper-large-v3-turbo",
    "groq_api_url": "https://api.groq.com/openai/v1/audio/transcriptions",
    "groq_max_upload_bytes": 25000000,
    "groq_chunk_seconds": 600,
    "groq_chunk_overlap_seconds": 2,
    "groq_requests_per_minute": 20,
    "groq_requests_per_day": 2000,
    "groq_audio_seconds_per_hour": 7200,
    "groq_audio_seconds_per_day": 28800,
}

# Variables de entorno equivalentes, para CI o para no tocar archivos.
ENV = {
    "reuniones_dir": "MEETING_REUNIONES_DIR",
    "work_dir": "MEETING_WORK_DIR",
    "model_dir": "WHISPER_MODEL",
    "pendientes_file": "MEETING_PENDIENTES_FILE",
    "output_dir": "MEETING_OUTPUT_DIR",
    "transcription_provider": "MEETING_TRANSCRIPTION_PROVIDER",
    "groq_model": "GROQ_MODEL",
    "groq_api_url": "GROQ_API_URL",
}

CONFIG_NAMES = (
    "pipeline.config.json",
    "pipeline.config.local.json",
    "meeting-pipeline.config.json",
)


def _read_json(path: Path) -> dict:
    try:
        # utf-8-sig: tolera el BOM que agregan Notepad y PowerShell al guardar.
        with open(path, encoding="utf-8-sig") as handle:
            loaded = json.load(handle)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"ERROR: {path} no es JSON valido: {exc}") from exc
    if not isinstance(loaded, dict):
        raise SystemExit(f"ERROR: {path} debe contener un objeto JSON")
    return loaded


def load_config(repo_root: Path | None = None) -> dict:
    """Configuración efectiva: defaults < config del repo < config del workspace."""
    root = Path(repo_root) if repo_root else REPO_ROOT
    config = dict(DEFAULTS)

    search: list[Path] = [root / name for name in CONFIG_NAMES]

    # Un proyecto que consume el pipeline puede apuntar a su propio archivo.
    extra = os.environ.get("MEETING_PIPELINE_CONFIG")
    if extra:
        search.append(Path(extra))
    else:
        search.append(Path.cwd() / "meeting-pipeline.config.json")

    seen: set[Path] = set()
    for path in search:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen or not path.exists():
            continue
        seen.add(resolved)
        config.update(_read_json(path))

    return config


def _as_path(value: str, config: dict) -> Path:
    """Resuelve una ruta de config: absoluta tal cual, relativa contra el repo."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else (REPO_ROOT / path)


def _resolution_order(key: str, cli: str | None, config: dict) -> tuple[Path | None, str]:
    """Aplica flag > env > config para una ruta. Devuelve (ruta | None, origen)."""
    if cli:
        return _as_path(cli, config), "flag"
    env_value = os.environ.get(ENV.get(key, ""))
    if env_value:
        return _as_path(env_value, config), f"env {ENV[key]}"
    config_value = config.get(key)
    if isinstance(config_value, str) and config_value.strip() and config_value != AUTO:
        return _as_path(config_value, config), "config"
    return None, "default"


def resolve_work_dir(config: dict | None = None, cli: str | None = None) -> Path:
    """Carpeta de temporales."""
    config = config or load_config()
    path, _ = _resolution_order("work_dir", cli, config)
    return path if path else REPO_ROOT / "_work"


def resolve_reuniones_dir(config: dict | None = None, cli: str | None = None) -> Path | None:
    """Carpeta donde viven las reuniones. None si no se declaró."""
    config = config or load_config()
    path, _ = _resolution_order("reuniones_dir", cli, config)
    return path


def resolve_model_path(config: dict | None = None, cli: str | None = None) -> Path:
    """Ruta del modelo de whisper."""
    config = config or load_config()
    path, _ = _resolution_order("model_dir", cli, config)
    return path if path else REPO_ROOT / "_models" / "faster-whisper-medium"


def resolve_pendientes(folder: Path, config: dict | None = None, cli: str | None = None) -> Path:
    """Registro de pendientes: "auto" = junta a la carpeta de reunión."""
    config = config or load_config()
    path, origin = _resolution_order("pendientes_file", cli, config)
    if path:
        return path
    return Path(folder).parent / "_pendientes.md"


def resolve_output_dir(folder: Path, config: dict | None = None, cli: str | None = None) -> Path:
    """Dónde escribe build_docx.py. "auto" = la carpeta de la reunión."""
    config = config or load_config()
    path, origin = _resolution_order("output_dir", cli, config)
    if path:
        path.mkdir(parents=True, exist_ok=True)
        return path
    return Path(folder)


def resolve_raw(raw: str | None, config: dict | None = None) -> Path | None:
    """El raw.json: absoluto, relativo al cwd, o relativo a work_dir."""
    if not raw:
        return None
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path
    if path.exists():
        return path
    # No está donde dice el cwd: probamos contra work_dir de la config.
    candidate = resolve_work_dir(config) / path
    return candidate if candidate.exists() else path


def _string_value(key: str, config: dict | None = None, cli: str | None = None) -> str:
    """Valor de texto no-ruta: flag > env > config > default."""
    config = config or load_config()
    if cli is not None and str(cli).strip():
        return str(cli).strip()
    env_name = ENV.get(key)
    if env_name:
        env_value = (os.environ.get(env_name) or "").strip()
        if env_value:
            return env_value
    value = config.get(key, DEFAULTS.get(key))
    if value is not None and str(value).strip():
        return str(value).strip()
    return str(DEFAULTS.get(key, ""))


def resolve_transcription_provider(config: dict | None = None, cli: str | None = None) -> str:
    """Proveedor efectivo: ``local`` o ``groq``. Falla ante un valor inválido."""
    value = _string_value("transcription_provider", config, cli).lower()
    if value not in ("local", "groq"):
        raise SystemExit(
            f"ERROR: transcription_provider inválido: {value!r}. Usá 'local' o 'groq'."
        )
    return value


def resolve_groq_setting(key: str, config: dict | None = None, cli: str | None = None):
    """Resuelve una clave de Groq (texto o número) con la precedencia habitual."""
    config = config or load_config()
    if cli is not None and str(cli).strip():
        raw = cli
    else:
        env_name = ENV.get(key)
        env_value = (os.environ.get(env_name) or "").strip() if env_name else ""
        raw = env_value if env_value else config.get(key, DEFAULTS.get(key))
    if isinstance(DEFAULTS.get(key), int):
        try:
            return int(raw)
        except (TypeError, ValueError):
            raise SystemExit(f"ERROR: {key} debe ser un número entero: {raw!r}")
    return str(raw).strip()


def describe_paths(config: dict | None = None) -> list[tuple[str, str, str]]:
    """Para diagnóstico: (clave, ruta efectiva, origen de la resolución)."""
    config = config or load_config()
    rows = []

    work, work_origin = _resolution_order("work_dir", None, config)
    rows.append(("work_dir", str(work or REPO_ROOT / "_work"), work_origin))

    model, model_origin = _resolution_order("model_dir", None, config)
    rows.append(("model_dir", str(model or REPO_ROOT / "_models" / "faster-whisper-medium"), model_origin))

    reuniones, reuniones_origin = _resolution_order("reuniones_dir", None, config)
    rows.append(("reuniones_dir", str(reuniones) if reuniones else "(no declarada)", reuniones_origin))

    pend, pend_origin = _resolution_order("pendientes_file", None, config)
    rows.append(("pendientes_file", str(pend) if pend else "(auto: <reunion>/../_pendientes.md)", pend_origin))

    out, out_origin = _resolution_order("output_dir", None, config)
    rows.append(("output_dir", str(out) if out else "(auto: carpeta de la reunión)", out_origin))

    return rows
