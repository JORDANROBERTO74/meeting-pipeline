"""Genera el audio de ejemplo del repo (voz sintética, contenido ficticio).

El audio no se versiona (es un .wav de ~1,6 MB y se regenera en segundos). Este
script lo produce de forma portable:

  1. En Windows usa SAPI (System.Speech) vía PowerShell, si hay voces instaladas.
  2. Si no, intenta espeak-ng / espeak.
  3. Si no hay TTS, lo dice y sale con código 1.

El texto está en `examples/texto-ejemplo.txt` para que no viva dentro del código.

Usage:
    python make_example_audio.py [--out examples/audio-ejemplo.wav]

Exit code 0 = generado, 1 = no hay TTS disponible.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "examples" / "audio-ejemplo.wav"
TEXT_FILE = REPO_ROOT / "examples" / "texto-ejemplo.txt"


def with_sapi(text: str, out: Path) -> bool:
    """Windows: System.Speech. Instantáneo y sin dependencias externas."""
    if sys.platform != "win32":
        return False

    script = f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices()
if ($v.Count -eq 0) {{ exit 2 }}
$s.SelectVoice($v[0].VoiceInfo.Name)
$s.Rate = -1
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile('{str(out).replace(chr(92), chr(92) * 2)}', $fmt)
$s.Speak([System.IO.File]::ReadAllText('{str(TEXT_FILE).replace(chr(92), chr(92) * 2)}'))
$s.Dispose()
exit 0
"""

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False

    return result.returncode == 0 and out.exists() and out.stat().st_size > 0


def with_espeak(text: str, out: Path) -> bool:
    for binary in ("espeak-ng", "espeak"):
        if not shutil.which(binary):
            continue
        try:
            result = subprocess.run(
                [binary, "-v", "es", "-s", "150", "-w", str(out), text],
                capture_output=True, text=True, timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    if not TEXT_FILE.exists():
        print(f"ERROR: falta {TEXT_FILE}")
        return 1

    text = TEXT_FILE.read_text(encoding="utf-8").strip()

    if with_sapi(text, out):
        print(f"generado con SAPI: {out} ({out.stat().st_size / 1e6:.1f} MB)")
        return 0

    if with_espeak(text, out):
        print(f"generado con espeak: {out} ({out.stat().st_size / 1e6:.1f} MB)")
        return 0

    print("ERROR: no hay TTS disponible en esta máquina.")
    print("  Windows: viene con SAPI, pero no se encontraron voces instaladas.")
    print("  Linux:   sudo apt install espeak-ng")
    print("  macOS:   no incluido; usá un .wav propio con el mismo texto.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
