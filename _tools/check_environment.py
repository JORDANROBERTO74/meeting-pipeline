"""Verifica que el entorno Python pueda correr el pipeline.

El caso que motivó esto: `av 19` rompe faster-whisper con
`TypeError: open() got an unexpected keyword argument 'metadata_errors'`.
`requirements.txt` declara `av>=14,<17`, pero si el entorno ya tenía otra versión
nada lo verifica hasta que falla la transcripción, cuarenta minutos después.

Usage:
    python check_environment.py [--provider local|groq]

Exit code 0 = listo, 1 = algo falta o está mal versionado.
"""
import argparse
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import (  # noqa: E402
    describe_paths,
    load_config,
    resolve_model_path,
    resolve_transcription_provider,
)

OK = "✅"
BAD = "❌"
WARN = "⚠️ "

REQUIRED = {
    "faster_whisper": ("1.2.1", None),
    "av": ("14", "17"),
    "requests": ("2.31", "3"),
    "docx": (None, None),
    "ctranslate2": (None, None),
}

BINARIES = ["ffmpeg", "ffprobe"]


def parse_version(text: str) -> tuple[int, ...]:
    parts = []
    for chunk in text.split(".")[:3]:
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_python() -> bool:
    major, minor = sys.version_info[:2]
    good = (major, minor) >= (3, 9)
    mark = OK if good else BAD
    print(f"{mark} python {sys.version.split()[0]}")
    if not good:
        print("     se requiere Python 3.9 o superior")
    return good


def check_package(module: str, minimum: str | None, maximum: str | None) -> bool:
    try:
        mod = importlib.import_module(module)
    except ImportError:
        print(f"{BAD} {module}: no instalado → pip install -r requirements.txt")
        return False

    version = getattr(mod, "__version__", "desconocida")
    current = parse_version(version)

    problems = []
    if minimum and current < parse_version(minimum):
        problems.append(f"se requiere >= {minimum}")
    if maximum and not current < parse_version(maximum):
        problems.append(f"se requiere < {maximum}")

    if problems:
        print(f"{BAD} {module} {version}: {' · '.join(problems)}")
        if module == "av":
            print('     av 19 rompe faster-whisper: pip install "av>=14,<17"')
        return False

    print(f"{OK} {module} {version}")
    return True


INSTALL_HINTS = {
    "ffmpeg": {
        "Windows": "winget install Gyan.FFmpeg    (o choco install ffmpeg)",
        "Darwin": "brew install ffmpeg",
        "Linux": "sudo apt install ffmpeg   (o dnf install ffmpeg)",
    },
}


def check_binary(name: str) -> bool:
    path = shutil.which(name)
    if not path:
        print(f"{BAD} {name}: no está en el PATH")
        for hint in set(INSTALL_HINTS.get(name, {}).values()):
            print(f"     {hint}")
        return False

    # Estar en el PATH no garantiza que ejecute (instalaciones rotas, wrappers).
    try:
        result = subprocess.run(
            [path, "-version"], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired):
        print(f"{BAD} {name}: está en {path} pero no ejecuta")
        return False

    if result.returncode != 0:
        print(f"{BAD} {name}: existe pero devuelve código {result.returncode}")
        return False

    version = (result.stdout or result.stderr or "").splitlines()[0][:60]
    print(f"{OK} {name}: {version}")
    return True


def check_model() -> bool:
    path = resolve_model_path()
    model_bin = path / "model.bin"

    if not path.exists():
        print(f"{BAD} modelo: no existe {path}")
        print("     python _tools/setup_model.py")
        print("     (o definí model_dir en la config / WHISPER_MODEL)")
        return False

    if not model_bin.exists():
        print(f"{BAD} modelo: falta model.bin en {path}")
        return False

    size_gb = model_bin.stat().st_size / 1e9
    if size_gb < 1:
        print(f"{BAD} modelo: model.bin pesa {size_gb:.2f} GB (descarga incompleta)")
        print("     python _tools/setup_model.py   (borra el archivo y vuelve a bajar)")
        return False

    print(f"{OK} modelo: {path} ({size_gb:.2f} GB)")
    return True


def check_groq_key() -> bool:
    """Solo verifica que haya una key; nunca imprime su valor."""
    try:
        from transcribe_groq import GroqError, load_api_key
    except ImportError as exc:
        print(f"{BAD} Groq: no se pudo importar el cliente ({exc})")
        return False
    try:
        load_api_key(None)
    except GroqError:
        print(f"{BAD} GROQ_API_KEY: no encontrada")
        print("     definila en el entorno, en .env/.env.txt del cwd, o usá --env-file al transcribir")
        return False
    print(f"{OK} GROQ_API_KEY: presente (valor oculto)")
    return True


def show_paths() -> None:
    """De dónde sale cada ruta: flag, variable de entorno, config o default."""
    print("\nRutas resueltas\n" + "-" * 50)
    for key, value, origin in describe_paths():
        print(f"  {key:<18} {value}")
        print(f"  {'':<18} ← {origin}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["local", "groq"], default=None)
    args = parser.parse_args()
    config = load_config()
    try:
        provider = resolve_transcription_provider(config, args.provider)
    except SystemExit as exc:
        print(f"ERROR: {exc}")
        return 2

    print("Entorno del pipeline\n" + "-" * 50)
    print(f"Proveedor de transcripción: {provider}")
    results = [check_python()]
    results += [check_package(m, lo, hi) for m, (lo, hi) in REQUIRED.items()]
    results += [check_binary(b) for b in BINARIES]
    if provider == "groq":
        results.append(check_groq_key())
    else:
        results.append(check_model())

    show_paths()

    print("-" * 50)
    if all(results):
        print("RESULTADO: listo para transcripción")
        return 0

    print("RESULTADO: faltan dependencias — ver arriba")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
