"""Transcripción con Groq (Whisper hospedado) para el pipeline.

La interfaz pública es ``transcribe_file(audio, out_json, ...)`` y se invoca desde
``transcribe.py --provider groq``. También puede usarse como módulo importable.

Características:
  - Un pase si el archivo entra en el límite de subida; si no, trocea en cortes
    cercanos a silencios y recompone con offsets exactos.
  - Reintentos con Retry-After/backoff y rate limiter local persistente.
  - Limpieza de alucinaciones sobre silencio con Silero VAD, dejando registro.
  - Guarda la respuesta cruda de Groq junto al raw normalizado.

La API key se lee de GROQ_API_KEY o de --env-file (o .env/.env.txt/.env.local
del directorio actual) y nunca se imprime.
"""
from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_config import (  # noqa: E402
    load_config,
    resolve_groq_setting,
    resolve_work_dir,
)

DEFAULT_API_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
DEFAULT_MODEL = "whisper-large-v3-turbo"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Palabras/frases genéricas que Whisper suele alucinar en pausas largas.
# Solo se descartan si caen enteras fuera del habla detectada por VAD.
GENERIC_SILENCE_HALLUCINATIONS = frozenset({"gracias", "ya", "ah", "baja"})
VAD_OPTIONS = {"threshold": 0.5, "min_silence_duration_ms": 1000, "speech_pad_ms": 200}
VAD_ENGINE = (
    "faster-whisper Silero VAD (threshold 0.5, min_silence_duration_ms 1000, "
    "speech_pad_ms 200)"
)
# FLAC de PCM 16 kHz mono nunca ocupa más que el PCM original (32 KB/s).
PCM_BYTES_PER_SECOND = 16000 * 2


class GroqError(RuntimeError):
    """Error de configuración, red, API o audio con mensaje accionable."""


# ---------------------------------------------------------------------------
# API key


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    return values


def load_api_key(explicit: str | None = None) -> str:
    """Lee GROQ_API_KEY del entorno o de un archivo; nunca la loguea."""
    value = (os.environ.get("GROQ_API_KEY") or "").strip()
    if value:
        return value

    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    else:
        cwd = Path.cwd()
        for name in (".env", ".env.txt", ".env.local"):
            candidates.append(cwd / name)

    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen or not path.is_file():
            continue
        seen.add(resolved)
        key = (parse_env_file(path).get("GROQ_API_KEY") or "").strip()
        if key:
            return key
    raise GroqError(
        "No se encontró GROQ_API_KEY. Definila en el entorno, en un .env/.env.txt "
        "del directorio actual, o pasá --env-file <ruta>."
    )


# ---------------------------------------------------------------------------
# Audio / VAD


def _run(cmd: list[str], *, what: str) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[:400]
        raise GroqError(f"ffmpeg/ffprobe falló al {what}: {detail}")


def probe_audio(path: Path) -> tuple[float, bool]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-show_entries", "stream=codec_type",
        "-of", "json", str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[:300]
        raise GroqError(f"ffprobe no pudo leer {path}: {detail}")
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise GroqError(f"ffprobe devolvió algo que no es JSON para {path}") from exc
    has_audio = any(s.get("codec_type") == "audio" for s in payload.get("streams", []))
    try:
        duration = float(payload.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return duration, has_audio


def extract_mono_16k(src: Path, out_wav: Path) -> None:
    _run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav),
        ],
        what="extraer el audio mono 16 kHz",
    )
    if not out_wav.exists() or out_wav.stat().st_size == 0:
        raise GroqError("ffmpeg no produjo el WAV temporal")


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cleaned = sorted((float(a), float(b)) for a, b in intervals if float(b) > float(a))
    merged: list[list[float]] = []
    for a, b in cleaned:
        if not merged or a > merged[-1][1] + 1e-6:
            merged.append([a, b])
        else:
            merged[-1][1] = max(merged[-1][1], b)
    return [(a, b) for a, b in merged]


def detect_speech_intervals(wav_path: Path) -> list[tuple[float, float]]:
    """Devuelve intervalos de habla (segundos) usando el Silero VAD ya incluido."""
    import numpy as np  # llega con faster-whisper

    from faster_whisper.vad import VadOptions, get_speech_timestamps

    with wave.open(str(wav_path), "rb") as handle:
        sr = handle.getframerate()
        frames = handle.getnframes()
        audio = np.frombuffer(handle.readframes(frames), dtype=np.int16).astype(np.float32) / 32768.0
    options = VadOptions(
        threshold=VAD_OPTIONS["threshold"],
        min_silence_duration_ms=VAD_OPTIONS["min_silence_duration_ms"],
        speech_pad_ms=VAD_OPTIONS["speech_pad_ms"],
    )
    stamps = get_speech_timestamps(audio, options, sampling_rate=sr)
    return _merge_intervals([(x["start"] / sr, x["end"] / sr) for x in stamps])


def overlap_seconds(a: float, b: float, intervals: list[tuple[float, float]]) -> float:
    if b <= a:
        return 0.0
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in intervals)


def _speech_coverage(segments: list[dict], speech: list[tuple[float, float]]) -> float:
    total = sum(y - x for x, y in speech)
    if total <= 0:
        return 0.0
    pieces: list[tuple[float, float]] = []
    for seg in segments:
        for x, y in speech:
            lo, hi = max(seg["start"], x), min(seg["end"], y)
            if hi > lo:
                pieces.append((lo, hi))
    return sum(y - x for x, y in _merge_intervals(pieces)) / total


# ---------------------------------------------------------------------------
# Limpieza de alucinaciones sobre silencio


def _text_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", stripped)


def clean_segments(
    segments: list[dict],
    speech: list[tuple[float, float]],
    *,
    max_repeat_run: int = 3,
) -> tuple[list[dict], dict]:
    """Descarta genéricos sobre silencio y fusiona repeticiones reales.

    Devuelve (segmentos_limpios, metadata_auditable). No modifica otros textos.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    for seg in segments:
        key = _text_key(seg["text"])
        overlap = overlap_seconds(seg["start"], seg["end"], speech)
        if key in GENERIC_SILENCE_HALLUCINATIONS and overlap < 0.05:
            dropped.append({
                "start": round(seg["start"], 2),
                "end": round(seg["end"], 2),
                "text": seg["text"],
                "vad_overlap_s": round(overlap, 3),
            })
            continue
        kept.append(dict(seg))

    merged: list[dict] = []
    merged_runs: list[dict] = []
    i = 0
    while i < len(kept):
        j = i
        key = _text_key(kept[i]["text"])
        while j + 1 < len(kept) and _text_key(kept[j + 1]["text"]) == key:
            j += 1
        run = kept[i:j + 1]
        if key and len(run) >= max_repeat_run:
            run_overlap = overlap_seconds(run[0]["start"], run[-1]["end"], speech)
            if run_overlap >= 0.5:
                merged.append({
                    "start": round(run[0]["start"], 2),
                    "end": round(run[-1]["end"], 2),
                    "text": ", ".join(x["text"].strip() for x in run),
                })
                merged_runs.append({
                    "start": round(run[0]["start"], 2),
                    "end": round(run[-1]["end"], 2),
                    "count": len(run),
                    "text": run[0]["text"],
                    "vad_overlap_s": round(run_overlap, 2),
                })
                i = j + 1
                continue
        merged.extend(run)
        i = j + 1

    info = {
        "dropped_silence_hallucinations": dropped,
        "merged_repetition_runs": merged_runs,
        "vad_engine": VAD_ENGINE,
        "vad_options": VAD_OPTIONS,
    }
    return merged, info


# ---------------------------------------------------------------------------
# Troceado


@dataclass
class Chunk:
    index: int
    core_start: float
    core_end: float
    audio_start: float
    audio_end: float
    path: Path | None = None

    @property
    def upload_seconds(self) -> float:
        return max(0.0, self.audio_end - self.audio_start)


def _silences(speech: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    gaps: list[tuple[float, float]] = []
    prev = 0.0
    for a, b in _merge_intervals(speech):
        if a > prev:
            gaps.append((prev, a))
        prev = max(prev, b)
    if prev < duration:
        gaps.append((prev, duration))
    return gaps


def plan_chunks(
    duration: float,
    speech: list[tuple[float, float]],
    *,
    chunk_seconds: float,
    overlap_seconds: float,
) -> list[Chunk]:
    """Elige cortes preferentemente en silencios; si no, corta por tiempo."""
    if duration <= 0:
        raise GroqError("La duración del audio es inválida")
    if chunk_seconds <= 0:
        raise GroqError("groq_chunk_seconds debe ser mayor que cero")
    if duration <= chunk_seconds:
        return [Chunk(1, 0.0, duration, 0.0, duration)]
    effective_overlap = max(0.0, min(overlap_seconds, chunk_seconds / 4.0))
    gaps = _silences(speech, duration)
    boundaries = [0.0]
    current = 0.0
    while duration - current > chunk_seconds:
        target = current + chunk_seconds
        lo = current + max(10.0, chunk_seconds * 0.5)
        hi = min(duration, current + chunk_seconds * 1.25)
        candidates: list[tuple[float, float, float]] = []
        for g0, g1 in gaps:
            a, b = max(g0, lo), min(g1, hi)
            if b - a <= 0.2:
                continue
            if a + 0.2 < target < b - 0.2:
                cut = target
            else:
                # Si el objetivo cae pegado a un borde del silencio, cortar en
                # el centro del tramo disponible en vez de sobre el inicio del habla.
                cut = (a + b) / 2.0
            if cut <= current + 1.0 or cut >= duration - 0.01:
                continue
            candidates.append((abs(cut - target), -(b - a), cut))
        if candidates:
            candidates.sort()
            cut = candidates[0][2]
        else:
            cut = target
        boundaries.append(round(cut, 3))
        current = cut
    boundaries.append(round(duration, 3))

    chunks: list[Chunk] = []
    last = len(boundaries) - 2
    for i in range(len(boundaries) - 1):
        core_start, core_end = boundaries[i], boundaries[i + 1]
        audio_start = 0.0 if i == 0 else max(0.0, core_start - effective_overlap)
        audio_end = duration if i == last else min(duration, core_end + effective_overlap)
        chunks.append(Chunk(i + 1, core_start, core_end, round(audio_start, 3), round(audio_end, 3)))
    return chunks


def _encode_chunk(wav_path: Path, chunk: Chunk, work_dir: Path, max_bytes: int) -> Path:
    base = work_dir / f"chunk-{chunk.index:03d}"
    flac = base.with_suffix(".flac")
    try:
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{chunk.audio_start:.3f}", "-t", f"{chunk.upload_seconds:.3f}",
                "-i", str(wav_path), "-ac", "1", "-ar", "16000",
                "-c:a", "flac", str(flac),
            ],
            what=f"codificar el bloque {chunk.index}",
        )
    except GroqError:
        raise
    if flac.exists() and flac.stat().st_size <= max_bytes:
        return flac
    # En condiciones normales el FLAC de 16 kHz mono entra siempre. Si el
    # config pidió bloques enormes, se intenta MP3 48 kbps antes de rendirse.
    mp3 = base.with_suffix(".mp3")
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{chunk.audio_start:.3f}", "-t", f"{chunk.upload_seconds:.3f}",
            "-i", str(wav_path), "-ac", "1", "-ar", "16000",
            "-c:a", "libmp3lame", "-b:a", "48k", str(mp3),
        ],
        what=f"recomprimir el bloque {chunk.index}",
    )
    if mp3.exists() and mp3.stat().st_size <= max_bytes:
        return mp3
    raise GroqError(
        f"El bloque {chunk.index} sigue superando {max_bytes} bytes aun recomprimido. "
        "Reducí groq_chunk_seconds."
    )


# ---------------------------------------------------------------------------
# Rate limiter persistente


class RateLimiter:
    """Ventanas móviles de 60 s, 1 h y 24 h sobre un ledger JSON local."""

    def __init__(
        self,
        ledger_path: Path,
        *,
        requests_per_minute: int = 20,
        requests_per_day: int = 2000,
        audio_seconds_per_hour: int = 7200,
        audio_seconds_per_day: int = 28800,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        verbose: bool = True,
    ) -> None:
        self.path = Path(ledger_path)
        self.rpm = int(requests_per_minute)
        self.rpd = int(requests_per_day)
        self.ash = int(audio_seconds_per_hour)
        self.asd = int(audio_seconds_per_day)
        self.clock = clock
        self.sleep = sleep
        self.verbose = verbose
        self.events: list[dict] = []
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("events"), list):
                    self.events = [
                        {"at": float(e["at"]), "audio_seconds": float(e.get("audio_seconds", 0))}
                        for e in loaded["events"]
                        if "at" in e
                    ]
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise GroqError(f"No se pudo leer el registro de cuota {self.path}: {exc}") from exc
        for limit, label in (
            (self.rpm, "groq_requests_per_minute"),
            (self.rpd, "groq_requests_per_day"),
            (self.ash, "groq_audio_seconds_per_hour"),
            (self.asd, "groq_audio_seconds_per_day"),
        ):
            if limit <= 0:
                raise GroqError(f"{label} debe ser mayor que cero")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(
            json.dumps({"events": self.events}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def _wait_needed(self, now: float, audio_seconds: float) -> float:
        events = [e for e in self.events if 0 <= now - e["at"] < 86400]
        waits = [0.0]
        minute = [e for e in events if now - e["at"] < 60]
        if len(minute) >= self.rpm:
            waits.append(min(e["at"] for e in minute) + 60 - now)
        if len(events) >= self.rpd:
            waits.append(min(e["at"] for e in events) + 86400 - now)
        for window, limit, key in (
            (3600, self.ash, "hour"),
            (86400, self.asd, "day"),
        ):
            inside = sorted(
                (e for e in events if now - e["at"] < window),
                key=lambda e: e["at"],
            )
            total = sum(e["audio_seconds"] for e in inside)
            if total + audio_seconds <= limit:
                continue
            need = total + audio_seconds - limit
            acc = 0.0
            for e in inside:
                acc += e["audio_seconds"]
                if acc >= need - 1e-9:
                    waits.append(e["at"] + window - now)
                    break
        return max(waits)

    def reserve(self, audio_seconds: float) -> None:
        audio_seconds = float(audio_seconds)
        if audio_seconds <= 0:
            audio_seconds = 0.0
        if audio_seconds > self.ash or audio_seconds > self.asd:
            raise GroqError(
                f"Un solo request de {audio_seconds:.0f}s supera la cuota configurada. "
                "Reducí groq_chunk_seconds."
            )
        while True:
            now = self.clock()
            # Poda defensiva; _wait_needed vuelve a filtrar las ventanas.
            self.events = [e for e in self.events if now - e["at"] < 86400]
            wait = self._wait_needed(now, audio_seconds)
            if wait <= 0:
                self.events.append({"at": now, "audio_seconds": round(audio_seconds, 3)})
                self._save()
                return
            wait = max(wait, 1.0)
            if self.verbose:
                print(f"[cuota Groq] esperando {wait:.0f}s para el próximo bloque ...", flush=True)
            self.sleep(wait)


# ---------------------------------------------------------------------------
# HTTP


def _auth_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def post_audio(
    audio: Path,
    *,
    key: str,
    api_url: str,
    model: str,
    language: str,
    response_format: str = "verbose_json",
    timeout_s: int = 900,
    max_attempts: int = 5,
    sleep: Callable[[float], None] = time.sleep,
    transport: Callable | None = None,
    verbose: bool = True,
) -> dict:
    """Envía un archivo a Groq con reintentos; nunca imprime la key."""
    mime = mimetypes.guess_type(audio.name)[0] or "application/octet-stream"
    data: list[tuple[str, str]] = [
        ("model", model),
        ("language", language),
        ("temperature", "0"),
        ("response_format", response_format),
    ]
    if response_format == "verbose_json":
        data.append(("timestamp_granularities[]", "segment"))
    headers = _auth_headers(key)
    send = transport or requests.post

    for attempt in range(1, max_attempts + 1):
        try:
            with open(audio, "rb") as handle:
                files = {"file": (audio.name, handle, mime)}
                response = send(
                    api_url, headers=headers, data=data, files=files,
                    timeout=(30, timeout_s),
                )
        except (requests.RequestException, OSError) as exc:
            if attempt >= max_attempts:
                raise GroqError(f"Falló la conexión con Groq: {type(exc).__name__}") from exc
            wait = min(60, 5 * attempt)
            if verbose:
                print(f"[reintento {attempt}/{max_attempts}] error de red; espero {wait}s ...", flush=True)
            sleep(wait)
            continue

        status = int(response.status_code)
        if status == 200:
            try:
                payload = response.json()
            except ValueError as exc:
                raise GroqError("Groq devolvió una respuesta que no es JSON") from exc
            if not isinstance(payload, dict):
                raise GroqError("Respuesta inesperada de Groq: no es un objeto JSON")
            return payload

        if status in RETRYABLE_STATUS and attempt < max_attempts:
            retry_after = response.headers.get("Retry-After")
            try:
                wait = float(retry_after) if retry_after else min(60, 5 * attempt)
            except (TypeError, ValueError):
                wait = min(60, 5 * attempt)
            wait = max(1.0, min(wait, 300.0))
            if verbose:
                print(
                    f"[reintento {attempt}/{max_attempts}] HTTP {status}; espero {wait:.0f}s ...",
                    flush=True,
                )
            sleep(wait)
            continue

        detail = (getattr(response, "text", "") or "")[:400].replace(key, "***")
        if status in (401, 403):
            raise GroqError(
                f"Groq rechazó la autenticación (HTTP {status}). Revisá GROQ_API_KEY: {detail}"
            )
        if status in (400, 404, 413, 422):
            raise GroqError(f"Groq rechazó el request (HTTP {status}): {detail}")
        raise GroqError(f"Groq devolvió HTTP {status}: {detail}")

    raise GroqError("Groq agotó los reintentos")


# ---------------------------------------------------------------------------
# Orquestación


def _response_path(out_path: Path, index: int, total: int) -> Path:
    if total == 1:
        return out_path.with_name(out_path.stem + "-groq-response.json")
    return out_path.with_name(f"{out_path.stem}-groq-response-{index:03d}.json")


def _parse_response_segments(response: dict, chunk: Chunk) -> list[dict]:
    raw_segments = response.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise GroqError(
            "Groq no devolvió segmentos con timestamps. "
            f"Claves recibidas: {sorted(response.keys())}"
        )
    rows: list[dict] = []
    for seg in raw_segments:
        try:
            start = float(seg["start"])
            end = float(seg["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GroqError("Un segmento de Groq no tiene start/end numéricos") from exc
        text = str(seg.get("text") or "").strip()
        if not text or not math.isfinite(start) or not math.isfinite(end):
            continue
        if end < start:
            end = start
        # Con solapamiento entre bloques, cada segmento pertenece al bloque cuyo
        # intervalo core contiene su inicio. Así no se duplica ni se pierde texto.
        absolute_start = chunk.audio_start + start
        if not (chunk.core_start - 1e-6 <= absolute_start < chunk.core_end - 1e-6):
            continue
        rows.append({
            "start": round(absolute_start, 2),
            "end": round(chunk.audio_start + end, 2),
            "text": text,
        })
    return rows


def _as_int(config: dict, key: str, default: int) -> int:
    value = config.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise GroqError(f"{key} debe ser un número entero: {value!r}") from exc


def transcribe_file(
    audio: str | Path,
    out_json: str | Path,
    *,
    config: dict | None = None,
    model: str | None = None,
    env_file: str | None = None,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
    verbose: bool = True,
    resume: bool = False,
) -> dict:
    """Transcribe un audio con Groq y escribe el raw normalizado para el pipeline."""
    config = config or load_config()
    audio = Path(audio)
    out_path = Path(out_json)
    if not audio.is_file():
        raise GroqError(f"No existe el audio: {audio}")

    model_id = model or resolve_groq_setting("groq_model", config)
    api_url = resolve_groq_setting("groq_api_url", config)
    language = str(config.get("language", "es"))
    max_bytes = _as_int(config, "groq_max_upload_bytes", 25000000)
    chunk_seconds = float(config.get("groq_chunk_seconds", 600))
    overlap_seconds = float(config.get("groq_chunk_overlap_seconds", 2))
    if max_bytes <= 0:
        raise GroqError("groq_max_upload_bytes debe ser mayor que cero")
    # Garantiza que un bloque FLAC 16 kHz mono entre siempre en el límite.
    safe_by_size = max(10.0, max_bytes / PCM_BYTES_PER_SECOND - 2.0)
    chunk_seconds = min(chunk_seconds, safe_by_size)

    duration, has_audio = probe_audio(audio)
    if not has_audio or duration <= 0:
        raise GroqError("El archivo no tiene una pista de audio decodificable")
    key = load_api_key(env_file)

    size = audio.stat().st_size
    if verbose:
        print(f"archivo : {audio}")
        print(f"tamaño  : {size / 1e6:.2f} MB (límite {max_bytes / 1e6:.0f} MB)")
        print(f"duración: {duration:.2f}s")
        print(f"proveedor: groq · modelo {model_id} · idioma {language}")

    work_dir = resolve_work_dir(config)
    ledger = RateLimiter(
        work_dir / "groq-usage.json",
        requests_per_minute=_as_int(config, "groq_requests_per_minute", 20),
        requests_per_day=_as_int(config, "groq_requests_per_day", 2000),
        audio_seconds_per_hour=_as_int(config, "groq_audio_seconds_per_hour", 7200),
        audio_seconds_per_day=_as_int(config, "groq_audio_seconds_per_day", 28800),
        clock=clock,
        sleep=sleep,
        verbose=verbose,
    )

    started = time.time()
    responses: list[dict] = []
    rows: list[dict] = []
    chunk_meta: list[dict] = []
    response_files: list[str] = []

    with tempfile.TemporaryDirectory(prefix="groq-transcribe-") as temp_dir:
        td = Path(temp_dir)
        wav_path = td / "audio-16k.wav"
        extract_mono_16k(audio, wav_path)
        speech = detect_speech_intervals(wav_path)

        if size <= max_bytes:
            chunks = [Chunk(1, 0.0, duration, 0.0, duration, audio)]
        else:
            chunks = plan_chunks(
                duration, speech, chunk_seconds=chunk_seconds, overlap_seconds=overlap_seconds,
            )
            for chunk in chunks:
                chunk.path = _encode_chunk(wav_path, chunk, td, max_bytes)
                if verbose:
                    print(
                        f"bloque {chunk.index}/{len(chunks)}: "
                        f"{chunk.core_start:.1f}s–{chunk.core_end:.1f}s "
                        f"(subida {chunk.upload_seconds:.1f}s, {chunk.path.stat().st_size / 1e6:.2f} MB)",
                        flush=True,
                    )

        total = len(chunks)
        for chunk in chunks:
            if chunk.path is None:
                raise GroqError("Bloque sin archivo para subir")
            response_path = _response_path(out_path, chunk.index, total)
            reused = bool(resume and response_path.is_file())
            if reused:
                try:
                    response = json.loads(response_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise GroqError(
                        f"No se pudo reutilizar la respuesta guardada {response_path}: {exc}"
                    ) from exc
                if not isinstance(response, dict):
                    raise GroqError(f"La respuesta guardada {response_path} no es un objeto JSON")
                if verbose:
                    print(f"  bloque {chunk.index}/{total}: reutilizando respuesta guardada", flush=True)
            else:
                ledger.reserve(chunk.upload_seconds)
                try:
                    response = post_audio(
                        chunk.path,
                        key=key,
                        api_url=api_url,
                        model=model_id,
                        language=language,
                        timeout_s=900,
                        sleep=sleep,
                        transport=transport,
                        verbose=verbose,
                    )
                except GroqError as exc:
                    done = ", ".join(str(item["index"]) for item in chunk_meta) or "ninguno"
                    raise GroqError(
                        f"{exc} · Falló el bloque {chunk.index}/{total}; bloques completados: {done}. "
                        f"Las respuestas ya guardadas están en {out_path.parent}. "
                        "Repetí el mismo comando con --resume para no reenviarlos."
                    ) from exc
            responses.append(response)
            chunk_rows = _parse_response_segments(response, chunk)
            rows.extend(chunk_rows)
            response_path.parent.mkdir(parents=True, exist_ok=True)
            if not reused:
                response_path.write_text(
                    json.dumps(response, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
            response_files.append(response_path.name)
            if verbose:
                print(f"  bloque {chunk.index}/{total}: {len(chunk_rows)} segmentos", flush=True)
            chunk_meta.append({
                "index": chunk.index,
                "core_start": round(chunk.core_start, 3),
                "core_end": round(chunk.core_end, 3),
                "audio_start": round(chunk.audio_start, 3),
                "audio_end": round(chunk.audio_end, 3),
                "segments": len(chunk_rows),
                "response_file": response_path.name,
                "reused": reused,
            })

    rows.sort(key=lambda row: row["start"])
    max_repeat_run = _as_int(config, "max_repeat_run", 3)
    cleaned, cleanup = clean_segments(rows, speech, max_repeat_run=max_repeat_run)
    speech_total = sum(y - x for x, y in speech)
    payload = {
        "duration": round(duration, 3),
        "language": language,
        "language_probability": None,
        "model": model_id,
        "model_label": f"{model_id} · Groq",
        "provider": "groq",
        "source_file": audio.name,
        "segments": cleaned,
        "speech_vad": [[round(a, 3), round(b, 3)] for a, b in speech],
        "speech_vad_seconds": round(speech_total, 2),
        "speech_vad_coverage": round(_speech_coverage(cleaned, speech), 4),
        "groq_cleanup": cleanup,
        "chunking": chunk_meta,
        "response_files": response_files,
    }
    if len(responses) == 1:
        payload["groq_duration"] = responses[0].get("duration")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    elapsed = time.time() - started
    if verbose:
        print(f"[FIN] {len(cleaned)} segmentos en {elapsed:.1f}s -> {out_path}")
    return payload
