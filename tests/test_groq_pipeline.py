"""Pruebas offline del proveedor Groq y de la cobertura por VAD.

Se ejecutan con unittest (sin red, sin API key real):
    python -m unittest discover -s tests -v
"""
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "_tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import check_loops  # noqa: E402
import transcribe_groq as tg  # noqa: E402
import verify_coverage  # noqa: E402
import verify_preflight  # noqa: E402
from build_transcript import build as build_transcript_text  # noqa: E402
from pipeline_config import DEFAULTS, resolve_transcription_provider  # noqa: E402


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None, text=""):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeClock:
    def __init__(self, start=0.0):
        self.now = start
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def write_silent_wav(path: Path, seconds: float = 1.0) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))


def base_config(work_dir: Path) -> dict:
    config = dict(DEFAULTS)
    config.update({
        "language": "es",
        "work_dir": str(work_dir),
        "groq_api_url": "https://example.invalid/transcriptions",
        "groq_max_upload_bytes": 25_000_000,
        "groq_chunk_seconds": 600,
        "groq_chunk_overlap_seconds": 2,
        "groq_requests_per_minute": 20,
        "groq_requests_per_day": 2000,
        "groq_audio_seconds_per_hour": 7200,
        "groq_audio_seconds_per_day": 28800,
    })
    return config


class ConfigTests(unittest.TestCase):
    def test_provider_precedence(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_transcription_provider(dict(DEFAULTS), None), "local")
            self.assertEqual(
                resolve_transcription_provider(dict(DEFAULTS, transcription_provider="groq"), None),
                "groq",
            )
            self.assertEqual(resolve_transcription_provider(dict(DEFAULTS), "groq"), "groq")
        with patch.dict(os.environ, {"MEETING_TRANSCRIPTION_PROVIDER": "groq"}):
            self.assertEqual(resolve_transcription_provider(dict(DEFAULTS), None), "groq")

    def test_provider_invalid(self):
        with self.assertRaises(SystemExit):
            resolve_transcription_provider(dict(DEFAULTS, transcription_provider="otro"), None)


class KeyTests(unittest.TestCase):
    def test_key_from_file_and_env_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            env_file = Path(temp) / ".env"
            env_file.write_text("OTRA=1\nGROQ_API_KEY=gsk_file\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(tg.load_api_key(str(env_file)), "gsk_file")
            with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_env"}, clear=True):
                self.assertEqual(tg.load_api_key(str(env_file)), "gsk_env")

    def test_missing_key_message(self):
        with tempfile.TemporaryDirectory() as temp:
            old = Path.cwd()
            os.chdir(temp)
            try:
                with patch.dict(os.environ, {}, clear=True):
                    with self.assertRaises(tg.GroqError) as ctx:
                        tg.load_api_key(None)
            finally:
                os.chdir(old)
        self.assertIn("GROQ_API_KEY", str(ctx.exception))


class HttpTests(unittest.TestCase):
    def test_retry_after_and_success(self):
        with tempfile.TemporaryDirectory() as temp:
            audio = Path(temp) / "a.wav"
            audio.write_bytes(b"RIFF....")
            clock = FakeClock()
            responses = [
                FakeResponse(429, headers={"Retry-After": "3"}),
                FakeResponse(429, headers={"Retry-After": "2"}),
                FakeResponse(200, {"segments": [{"start": 0, "end": 1, "text": "ok"}]}),
            ]
            seen = []

            def transport(url, **kwargs):
                seen.append(kwargs)
                return responses.pop(0)

            payload = tg.post_audio(
                audio, key="gsk_test", api_url="https://example.invalid",
                model="m", language="es", transport=transport,
                sleep=clock.sleep, verbose=False,
            )
        self.assertEqual(payload["segments"][0]["text"], "ok")
        self.assertEqual(clock.sleeps, [3.0, 2.0])
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[0]["headers"]["Authorization"], "Bearer gsk_test")

    def test_401_does_not_retry_or_leak_key(self):
        with tempfile.TemporaryDirectory() as temp:
            audio = Path(temp) / "a.wav"
            audio.write_bytes(b"x")
            calls = []

            def transport(url, **kwargs):
                calls.append(url)
                return FakeResponse(401, text="invalid key gsk_secret")

            with self.assertRaises(tg.GroqError) as ctx:
                tg.post_audio(
                    audio, key="gsk_secret", api_url="https://example.invalid",
                    model="m", language="es", transport=transport,
                    sleep=lambda _: None, verbose=False,
                )
        self.assertEqual(len(calls), 1)
        self.assertNotIn("gsk_secret", str(ctx.exception))
        self.assertIn("GROQ_API_KEY", str(ctx.exception))

    def test_400_does_not_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            audio = Path(temp) / "a.wav"
            audio.write_bytes(b"x")
            calls = []

            def transport(url, **kwargs):
                calls.append(url)
                return FakeResponse(400, text="bad request")

            with self.assertRaises(tg.GroqError):
                tg.post_audio(
                    audio, key="gsk", api_url="https://example.invalid",
                    model="m", language="es", transport=transport,
                    sleep=lambda _: None, verbose=False,
                )
        self.assertEqual(len(calls), 1)


class RateLimiterTests(unittest.TestCase):
    def test_rpm_waits_until_window_expires(self):
        with tempfile.TemporaryDirectory() as temp:
            clock = FakeClock()
            limiter = tg.RateLimiter(
                Path(temp) / "usage.json", requests_per_minute=1, requests_per_day=10,
                audio_seconds_per_hour=100, audio_seconds_per_day=1000,
                clock=clock.clock, sleep=clock.sleep, verbose=False,
            )
            limiter.reserve(10)
            limiter.reserve(10)
            self.assertEqual(clock.now, 60.0)
            self.assertTrue((Path(temp) / "usage.json").is_file())

    def test_hour_audio_budget_waits(self):
        with tempfile.TemporaryDirectory() as temp:
            clock = FakeClock()
            limiter = tg.RateLimiter(
                Path(temp) / "usage.json", requests_per_minute=100, requests_per_day=1000,
                audio_seconds_per_hour=10, audio_seconds_per_day=1000,
                clock=clock.clock, sleep=clock.sleep, verbose=False,
            )
            limiter.reserve(6)
            limiter.reserve(6)
            self.assertEqual(clock.now, 3600.0)

    def test_ledger_persists(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "usage.json"
            clock = FakeClock()
            limiter = tg.RateLimiter(
                path, requests_per_minute=1, requests_per_day=10,
                audio_seconds_per_hour=100, audio_seconds_per_day=1000,
                clock=clock.clock, sleep=clock.sleep, verbose=False,
            )
            limiter.reserve(1)
            other = tg.RateLimiter(
                path, requests_per_minute=1, requests_per_day=10,
                audio_seconds_per_hour=100, audio_seconds_per_day=1000,
                clock=clock.clock, sleep=clock.sleep, verbose=False,
            )
            self.assertEqual(len(other.events), 1)
            self.assertAlmostEqual(other.events[0]["audio_seconds"], 1.0)


class ChunkTests(unittest.TestCase):
    def test_prefers_silence_and_computes_overlap(self):
        chunks = tg.plan_chunks(
            100.0, [(0, 35), (42, 75), (80, 100)],
            chunk_seconds=40, overlap_seconds=2,
        )
        self.assertEqual([c.core_start for c in chunks], [0.0, 40.0, 77.5])
        self.assertEqual([c.core_end for c in chunks], [40.0, 77.5, 100.0])
        self.assertEqual((chunks[0].audio_start, chunks[0].audio_end), (0.0, 42.0))
        self.assertEqual((chunks[1].audio_start, chunks[1].audio_end), (38.0, 79.5))
        self.assertEqual((chunks[2].audio_start, chunks[2].audio_end), (75.5, 100.0))
        self.assertAlmostEqual(sum(c.core_end - c.core_start for c in chunks), 100.0)

    def test_fallback_fixed_cuts(self):
        chunks = tg.plan_chunks(100.0, [(0, 100)], chunk_seconds=40, overlap_seconds=2)
        self.assertEqual([c.core_start for c in chunks], [0.0, 40.0, 80.0])
        self.assertEqual([c.core_end for c in chunks], [40.0, 80.0, 100.0])

    def test_single_chunk_small_audio(self):
        chunks = tg.plan_chunks(10.0, [(0, 10)], chunk_seconds=40, overlap_seconds=2)
        self.assertEqual(len(chunks), 1)
        self.assertIsNone(chunks[0].path)

    def test_overlap_ownership_prevents_duplicates(self):
        first = tg.Chunk(1, 0.0, 40.0, 0.0, 42.0)
        second = tg.Chunk(2, 40.0, 77.5, 38.0, 79.5)
        resp1 = {"segments": [
            {"start": 10.0, "end": 12.0, "text": "uno"},
            {"start": 39.0, "end": 41.0, "text": "frase cruza"},
        ]}
        resp2 = {"segments": [
            {"start": 1.0, "end": 3.0, "text": "frase cruza"},   # abs 39 -> ya estuvo
            {"start": 2.0, "end": 4.0, "text": "dos"},           # abs 40 -> del bloque 2
            {"start": 41.0, "end": 42.0, "text": "fuera"},       # abs 79 -> fuera del core
        ]}
        rows = tg._parse_response_segments(resp1, first) + tg._parse_response_segments(resp2, second)
        self.assertEqual([r["text"] for r in rows], ["uno", "frase cruza", "dos"])
        self.assertEqual([r["start"] for r in rows], [10.0, 39.0, 40.0])
        self.assertEqual(sum(1 for r in rows if r["text"] == "frase cruza"), 1)


class CleanupTests(unittest.TestCase):
    def test_drop_only_silence_generic_and_merge_real_repeats(self):
        speech = [(10.0, 20.0), (21.0, 26.0), (40.0, 50.0)]
        segments = [
            {"start": 0.0, "end": 1.0, "text": "Gracias."},
            {"start": 10.0, "end": 11.0, "text": "Gracias."},
            {"start": 21.0, "end": 22.0, "text": "si"},
            {"start": 22.0, "end": 23.0, "text": "si"},
            {"start": 23.0, "end": 24.0, "text": "si"},
            {"start": 30.0, "end": 31.0, "text": "no"},
            {"start": 31.0, "end": 32.0, "text": "no"},
            {"start": 32.0, "end": 33.0, "text": "no"},
            {"start": 40.0, "end": 41.0, "text": "texto cualquiera."},
        ]
        cleaned, info = tg.clean_segments(segments, speech, max_repeat_run=3)
        texts = [s["text"] for s in cleaned]
        self.assertEqual(texts.count("Gracias."), 1)  # el que sí está sobre habla
        self.assertIn("si, si, si", texts)
        self.assertIn("texto cualquiera.", texts)
        self.assertEqual(len(info["dropped_silence_hallucinations"]), 1)
        self.assertEqual(len(info["merged_repetition_runs"]), 1)
        # La racha sobre silencio NO se fusiona: check_loops la sigue detectando.
        self.assertEqual(len(check_loops.find_loops(cleaned, 3)), 1)
        self.assertEqual(check_loops.find_loops(cleaned, 3)[0]["text"], "no")

    def test_no_text_modification_outside_rules(self):
        speech = [(0.0, 10.0)]
        segments = [{"start": 1.0, "end": 2.0, "text": "texto literal Raro"}]
        cleaned, info = tg.clean_segments(segments, speech)
        self.assertEqual(cleaned, segments)
        self.assertEqual(info["dropped_silence_hallucinations"], [])


class CoverageTests(unittest.TestCase):
    def test_vad_basis(self):
        data = {
            "duration": 100.0,
            "segments": [
                {"start": 10.0, "end": 19.0, "text": "a"},
                {"start": 30.0, "end": 39.0, "text": "b"},
            ],
            "speech_vad": [[10.0, 20.0], [30.0, 40.0]],
        }
        result = verify_coverage.analyze(data, 0.85, 5.0)
        self.assertEqual(result["basis"], "vad")
        self.assertAlmostEqual(result["coverage"], 0.9)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["gaps"]), 2)
        self.assertEqual(result["big_gaps"], [])

    def test_vad_fails_on_large_gap_in_speech(self):
        data = {
            "duration": 100.0,
            "segments": [
                {"start": 0.0, "end": 10.0, "text": "a"},
                {"start": 60.0, "end": 100.0, "text": "b"},
            ],
            "speech_vad": [[0.0, 100.0]],
        }
        result = verify_coverage.analyze(data, 0.85, 45.0)
        self.assertEqual(result["basis"], "vad")
        self.assertFalse(result["ok"])
        self.assertTrue(result["big_gaps"])
        self.assertGreater(max(g[2] for g in result["big_gaps"]), 45.0)

    def test_legacy_without_vad_keeps_duration_basis(self):
        data = {
            "duration": 10.0,
            "segments": [{"start": 0.0, "end": 10.0, "text": "hola"}],
        }
        result = verify_coverage.analyze(data, 0.85, 45.0)
        self.assertEqual(result["basis"], "duration")
        self.assertAlmostEqual(result["coverage"], 1.0)
        self.assertTrue(result["ok"])


class PreflightTests(unittest.TestCase):
    def test_preflight_provider_groq_uses_smoke_function_without_local_model(self):
        with tempfile.TemporaryDirectory() as temp:
            audio = Path(temp) / "audio.wav"
            write_silent_wav(audio, seconds=31.0)
            calls = []

            def fake_smoke(wav, language, config, env_file):
                calls.append((Path(wav), language, env_file))
                return " ".join(["palabra"] * 20)

            argv = ["verify_preflight.py", str(audio), "--provider", "groq", "--seconds", "10"]
            output = io.StringIO()
            with patch.object(sys, "argv", argv), \
                    patch.object(verify_preflight, "smoke_transcribe_groq", side_effect=fake_smoke), \
                    contextlib.redirect_stdout(output):
                code = verify_preflight.main()
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "es")
        self.assertIn("RESULTADO: OK", output.getvalue())


class TranscriptAndIntegrationTests(unittest.TestCase):
    def test_build_transcript_model_label_and_legacy(self):
        groq = build_transcript_text({
            "duration": 10.0,
            "segments": [{"start": 0.0, "end": 5.0, "text": "hola"}],
            "model_label": "modelo-x · Groq",
        })
        self.assertIn("modelo modelo-x · Groq", groq)
        legacy = build_transcript_text({
            "duration": 10.0,
            "segments": [{"start": 0.0, "end": 5.0, "text": "hola"}],
        })
        self.assertIn("modelo medium · CPU int8", legacy)

    def test_transcribe_file_single_pass_end_to_end_offline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / "audio.wav"
            write_silent_wav(audio)
            env_file = root / ".env"
            env_file.write_text("GROQ_API_KEY=gsk_test_offline\n", encoding="utf-8")
            config = base_config(root / "work")
            out = root / "raw-test.json"
            calls = []

            def transport(url, **kwargs):
                calls.append(kwargs)
                return FakeResponse(200, {
                    "duration": 1.0,
                    "segments": [
                        {"start": 0.0, "end": 0.4, "text": "Hola"},
                        {"start": 0.4, "end": 1.0, "text": "mundo."},
                    ],
                })

            def fake_extract(src, dst):
                dst.write_bytes(src.read_bytes())

            with patch.object(tg, "extract_mono_16k", side_effect=fake_extract), \
                    patch.object(tg, "detect_speech_intervals", return_value=[(0.0, 1.0)]):
                payload = tg.transcribe_file(
                    audio, out, config=config, env_file=str(env_file),
                    transport=transport, verbose=False,
                )

            self.assertTrue(out.is_file())
            self.assertTrue((root / "raw-test-groq-response.json").is_file())
            self.assertEqual(payload["provider"], "groq")
            self.assertEqual(payload["model_label"], "whisper-large-v3-turbo · Groq")
            self.assertEqual(len(payload["segments"]), 2)
            self.assertEqual(payload["segments"][0]["text"], "Hola")
            self.assertEqual(payload["speech_vad"], [[0.0, 1.0]])
            self.assertEqual(len(payload["chunking"]), 1)
            self.assertEqual(payload["chunking"][0]["audio_start"], 0.0)
            self.assertEqual(calls[0]["headers"]["Authorization"], "Bearer gsk_test_offline")
            self.assertTrue((root / "work" / "groq-usage.json").is_file())
            self.assertNotIn("gsk_test_offline", json.dumps(payload))

    def test_transcribe_file_chunked_reassembles_with_offsets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / "audio.wav"
            write_silent_wav(audio)
            env_file = root / ".env"
            env_file.write_text("GROQ_API_KEY=gsk_test_offline\n", encoding="utf-8")
            config = base_config(root / "work")
            config.update({"groq_max_upload_bytes": 10_000, "groq_chunk_seconds": 10})
            out = root / "raw-chunk.json"
            clock = FakeClock(1_000_000.0)
            seen_chunks = []

            def transport(url, **kwargs):
                filename = kwargs["files"]["file"][0]
                index = int(Path(filename).stem.split("-")[-1])
                seen_chunks.append(index)
                local_start = 0.5 if index == 1 else 2.5
                return FakeResponse(200, {
                    "segments": [{
                        "start": local_start, "end": local_start + 1.0,
                        "text": f"segmento {index}",
                    }],
                })

            def fake_extract(src, dst):
                dst.write_bytes(src.read_bytes())

            def fake_encode(wav_path, chunk, work, maxb):
                path = work / f"chunk-{chunk.index:03d}.flac"
                path.write_bytes(b"fake-flac")
                return path

            with patch.object(tg, "probe_audio", return_value=(100.0, True)), \
                    patch.object(tg, "extract_mono_16k", side_effect=fake_extract), \
                    patch.object(tg, "detect_speech_intervals", return_value=[(0.0, 100.0)]), \
                    patch.object(tg, "_encode_chunk", side_effect=fake_encode):
                payload = tg.transcribe_file(
                    audio, out, config=config, env_file=str(env_file),
                    transport=transport, sleep=clock.sleep, clock=clock.clock, verbose=False,
                )

            self.assertEqual(seen_chunks, list(range(1, 11)))
            self.assertEqual(len(payload["chunking"]), 10)
            self.assertEqual([s["text"] for s in payload["segments"]],
                             [f"segmento {i}" for i in range(1, 11)])
            self.assertEqual([s["start"] for s in payload["segments"]],
                             [0.5 + 10.0 * i for i in range(10)])
            self.assertAlmostEqual(payload["chunking"][1]["audio_start"], 8.0)
            self.assertAlmostEqual(payload["chunking"][1]["core_start"], 10.0)
            self.assertEqual(sum(1 for name in payload["response_files"]
                                 if name.startswith("raw-chunk-groq-response-")), 10)

            # Con --resume no se vuelve a llamar a la API: usa las respuestas guardadas.
            def forbidden_transport(url, **kwargs):
                raise AssertionError("no debería llamar a la API con --resume")

            seen_chunks.clear()
            with patch.object(tg, "probe_audio", return_value=(100.0, True)), \
                    patch.object(tg, "extract_mono_16k", side_effect=fake_extract), \
                    patch.object(tg, "detect_speech_intervals", return_value=[(0.0, 100.0)]), \
                    patch.object(tg, "_encode_chunk", side_effect=fake_encode):
                resumed = tg.transcribe_file(
                    audio, out, config=config, env_file=str(env_file),
                    transport=forbidden_transport, sleep=clock.sleep, clock=clock.clock,
                    verbose=False, resume=True,
                )
            self.assertEqual(seen_chunks, [])
            self.assertEqual(len(resumed["segments"]), 10)
            self.assertTrue(all(c["reused"] for c in resumed["chunking"]))


if __name__ == "__main__":
    unittest.main()
