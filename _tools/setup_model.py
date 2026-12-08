"""Descarga el modelo de faster-whisper, si no está.

Por qué no se usa el cliente de HuggingFace: se cuelga minutos sin avanzar, con
la CPU casi en cero, en algunas redes. Por eso la descarga es directa por HTTPS
con reintentos y timeout explícito.

Destino, en orden:
    1. --destino
    2. WHISPER_MODEL
    3. model_dir en la config del workspace
    4. _models/faster-whisper-medium relativo al repo

Idempotente: si model.bin ya existe y pesa más de 1 GB, no hace nada.

Usage:
    python setup_model.py
    python setup_model.py --destino D:/models/faster-whisper-medium
    python setup_model.py --model large-v3

Exit code 0 = listo, 1 = falló la descarga, 2 = error de uso.
"""
import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import REPO_ROOT, load_config, resolve_model_path  # noqa: E402

# Archivos que el modelo necesita. Los opcionales pueden no existir en todos los
# repos de HuggingFace: un 404 ahí NO es un fallo (verificado: Systran/faster-whisper-medium
# no publica preprocessor_config.json, y el modelo funciona igual).
REQUIRED_FILES = [
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.txt",
]

OPTIONAL_FILES = [
    "preprocessor_config.json",
]

BASE_URL = "https://huggingface.co/{repo}/resolve/main/{name}"
MIN_MODEL_BYTES = 1_000_000_000  # 1 GB
CHUNK = 1024 * 1024
TIMEOUT = 60


def download(url: str, dest: Path, attempts: int = 3, optional: bool = False) -> bool:
    """Descarga con reintentos y progreso. Devuelve False si la faltaba y era opcional."""
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "meeting-pipeline/1.4"})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                with open(dest, "wb") as handle:
                    while True:
                        block = response.read(CHUNK)
                        if not block:
                            break
                        handle.write(block)
                        done += len(block)
                        if total:
                            pct = done * 100 / total
                            sys.stdout.write(f"\r    {pct:5.1f}%  {done / 1e6:7.1f} MB")
                            sys.stdout.flush()
            sys.stdout.write("\r" + " " * 40 + "\r")
            sys.stdout.flush()
            return True
        except urllib.error.HTTPError as exc:
            # Un 404 en un archivo opcional no se reintenta ni es un fallo.
            if exc.code == 404 and optional:
                return False
            last_error = exc
            if dest.exists():
                dest.unlink()
            if attempt < attempts and exc.code != 404:
                wait = 2 * attempt
                print(f"    reintento {attempt}/{attempts - 1} en {wait}s ({exc})")
                time.sleep(wait)
            elif exc.code == 404:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if dest.exists():
                dest.unlink()
            if attempt < attempts:
                wait = 2 * attempt
                print(f"    reintento {attempt}/{attempts - 1} en {wait}s ({exc})")
                time.sleep(wait)

    raise RuntimeError(f"no se pudo descargar {url}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--model", default="medium", help="tamaño del modelo (medium, large-v3, ...)")
    parser.add_argument("--destino", default=None, help="carpeta destino del modelo")
    parser.add_argument("--repo", default=None, help="repo de HuggingFace (se deduce del modelo)")
    args = parser.parse_args()

    repo = args.repo or f"Systran/faster-whisper-{args.model}"

    if args.destino:
        target = Path(args.destino).expanduser()
        if not target.is_absolute():
            target = REPO_ROOT / target
    else:
        target = resolve_model_path(load_config())

    model_file = target / "model.bin"

    print(f"Modelo : {repo}")
    print(f"Destino: {target}")

    if model_file.exists():
        size_gb = model_file.stat().st_size / 1e9
        if size_gb > 1:
            print(f"Ya está instalado ({size_gb:.2f} GB en model.bin). Nada que hacer.")
            return 0
        print(f"model.bin pesa solo {size_gb:.2f} GB: descarga incompleta, se re-descarga.")

    target.mkdir(parents=True, exist_ok=True)

    for name in REQUIRED_FILES:
        url = BASE_URL.format(repo=repo, name=name)
        dest = target / name
        print(f"  {name} ...")
        try:
            download(url, dest)
        except RuntimeError as exc:
            print(f"\nERROR: {exc}")
            print("  Verificá la conexión, o descargá el modelo a mano y definí WHISPER_MODEL.")
            return 1
        print(f"    OK ({dest.stat().st_size / 1e6:.1f} MB)")

    for name in OPTIONAL_FILES:
        url = BASE_URL.format(repo=repo, name=name)
        dest = target / name
        print(f"  {name} (opcional) ...")
        try:
            if download(url, dest, attempts=1, optional=True):
                print(f"    OK ({dest.stat().st_size / 1e6:.1f} MB)")
            else:
                print("    no está en el repo, se omite (no es necesario)")
        except RuntimeError as exc:
            print(f"    aviso: {exc}")
            print("    se continúa: es un archivo opcional")

    if not model_file.exists() or model_file.stat().st_size < MIN_MODEL_BYTES:
        print("\nERROR: model.bin no quedó completo")
        print("  La descarga terminó pero el archivo no tiene el tamaño esperado.")
        return 1

    size_gb = model_file.stat().st_size / 1e9
    print()
    print(f"Listo. Modelo en {target} ({size_gb:.2f} GB)")
    print("El pipeline lo encuentra solo; también podés fijarlo con WHISPER_MODEL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
