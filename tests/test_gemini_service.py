import asyncio
import base64
import io
from pathlib import Path
from types import SimpleNamespace
import wave

import pytest

from app.services.gemini_dubbing import GeminiDubbingService


def test_gemini_service_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.gemini_dubbing.settings.gemini_api_key",
        "",
    )

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        GeminiDubbingService()


def test_aq_key_uses_vertexai_without_project_or_location(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []

    def fake_client(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr("app.services.gemini_dubbing.genai.Client", fake_client)
    svc = GeminiDubbingService(api_key="AQ.test-key-123")

    assert len(svc._clients) == 2
    assert calls[0] == {"vertexai": True, "api_key": "AQ.test-key-123"}
    assert "location" not in calls[0] and "project" not in calls[0]
    assert calls[1]["api_key"] == "AQ.test-key-123"
    assert calls[1]["http_options"].api_version == "v1beta"


def test_ensure_wav_bytes_adds_24khz_mono_header_for_pcm() -> None:
    pcm = b"\x00\x01" * 100
    wav_bytes = GeminiDubbingService._ensure_wav_bytes(pcm, "audio/L16;rate=24000")
    assert wav_bytes.startswith(b"RIFF")
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.readframes(100) == pcm


@pytest.mark.asyncio
async def test_synthesize_falls_back_to_flagship_tts(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_models: list[str] = []

    class FakeInteractions:
        def create(self, *, model: str, **_kwargs):
            seen_models.append(model)
            if model == "gemini-3.8-flash-lite-tts":
                raise RuntimeError("primary overloaded")
            return SimpleNamespace(
                output_audio=SimpleNamespace(
                    data=base64.b64encode(b"\x01\x00" * 10).decode("ascii"),
                    mime_type="audio/pcm",
                )
            )

    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(interactions=FakeInteractions()),
    )
    svc = GeminiDubbingService(api_key="AQ.test-key-123")
    audio = await svc.synthesize("Salom", voice_id="Kore")

    assert seen_models == ["gemini-3.8-flash-lite-tts"] * 4 + ["gemini-3.8-flash-tts"]
    assert audio.startswith(b"RIFF")


@pytest.mark.asyncio
async def test_run_with_client_enforces_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant_wait_for(coro, timeout: float):
        coro.close()
        assert timeout == 45.0
        raise TimeoutError()

    monkeypatch.setattr("app.services.gemini_dubbing.asyncio.wait_for", instant_wait_for)
    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )

    svc = GeminiDubbingService(api_key="AIza-test-key")
    with pytest.raises(RuntimeError, match="timed out after 45s"):
        await svc._run_with_client(lambda _c: "never", retries=1)


@pytest.mark.asyncio
async def test_audio_to_uzbek_script_and_dub_chunk(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    audio_file = tmp_path / "chunk.wav"
    audio_file.write_bytes(b"RIFFdummy")
    called_models: list[str] = []

    class FakeModels:
        def generate_content(self, *, model: str, contents, config=None):
            called_models.append(model)
            return SimpleNamespace(text="Salom, bugun FastAPI haqida gaplashamiz.")

    class FakeInteractions:
        def create(self, *, model: str, **_kwargs):
            called_models.append(model)
            if model == "gemini-3.5-transcribe":
                return SimpleNamespace(output_text="Hello, today we discuss FastAPI.", steps=[])
            return SimpleNamespace(
                output_audio=SimpleNamespace(
                    data=base64.b64encode(b"\x01\x00" * 8).decode("ascii"),
                    mime_type="audio/pcm",
                )
            )

    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(models=FakeModels(), interactions=FakeInteractions()),
    )
    monkeypatch.setattr(
        GeminiDubbingService,
        "_compress_for_stt",
        staticmethod(lambda _p: (b"mp3data", "audio/mp3")),
    )

    svc = GeminiDubbingService(api_key="AIza-test-key")
    script = await svc.audio_to_uzbek_script(str(audio_file), target_seconds=45)
    assert script == "Salom, bugun FastAPI haqida gaplashamiz."

    dubbed = await svc.dub_chunk(str(audio_file), voice_id="Kore", style="warm", target_seconds=45)
    assert dubbed.startswith(b"RIFF")
    assert called_models == [
        "gemini-3.5-transcribe",
        "gemini-3.5-flash-lite",
        "gemini-3.5-transcribe",
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash-lite-tts",
    ]


@pytest.mark.asyncio
async def test_run_with_client_parses_retry_in_delay_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []

    async def fake_sleep(sec: float) -> None:
        slept.append(sec)

    monkeypatch.setattr("app.services.gemini_dubbing.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )

    svc = GeminiDubbingService(api_key="AIza-test-key")
    attempts = 0

    def flaky_call(_client) -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 32.5s.")
        if attempts == 2:
            raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 120s.")
        return "ok"

    result = await svc._run_with_client(flaky_call, retries=3)
    assert result == "ok"
    assert slept == [32.5, 60.0]


@pytest.mark.asyncio
async def test_429_uses_configured_text_and_tts_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    slept: list[float] = []
    called_models: list[str] = []

    async def fake_sleep(sec: float) -> None:
        slept.append(sec)

    class FakeModels:
        def generate_content(self, *, model: str, contents, config=None):
            called_models.append(model)
            if model in ("gemini-3.5-flash-lite", "gemini-3.8-flash-lite-tts"):
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 35s.")
            if model == "gemini-3.6-flash":
                return SimpleNamespace(text="Salom dunyo!")
            return SimpleNamespace(text="Salom dunyo!")

    class FakeInteractions:
        def create(self, *, model: str, **_kwargs):
            called_models.append(model)
            if model == "gemini-3.5-transcribe":
                return SimpleNamespace(output_text="Hello world", steps=[])
            if model == "gemini-3.8-flash-lite-tts":
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 35s.")
            return SimpleNamespace(
                output_audio=SimpleNamespace(
                    data=base64.b64encode(b"\x01\x00" * 4).decode("ascii"),
                    mime_type="audio/pcm",
                )
            )

    monkeypatch.setattr("app.services.gemini_dubbing.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(models=FakeModels(), interactions=FakeInteractions()),
    )
    monkeypatch.setattr(
        GeminiDubbingService,
        "_compress_for_stt",
        staticmethod(lambda _p: (b"mp3data", "audio/mp3")),
    )

    audio_file = tmp_path / "chunk.wav"
    audio_file.write_bytes(b"RIFFdummy")

    svc = GeminiDubbingService(api_key="AIza-test-key")
    audio = await svc.dub_chunk(str(audio_file), voice_id="Kore", style="warm", target_seconds=45)

    assert audio.startswith(b"RIFF")
    assert called_models == [
        "gemini-3.5-transcribe",
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
        "gemini-3.8-flash-lite-tts",
        "gemini-3.8-flash-tts",
    ]
    assert slept == []


@pytest.mark.asyncio
async def test_audio_script_uses_last_configured_text_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    called_models: list[str] = []

    class FakeModels:
        def generate_content(self, *, model: str, contents, config=None):
            called_models.append(model)
            if model == "gemini-3.8-flash":
                return SimpleNamespace(text="Oxirgi zaxira model ishladi.")
            raise RuntimeError("404 model not found")

    class FakeInteractions:
        def create(self, *, model: str, **_kwargs):
            assert model == "gemini-3.5-transcribe"
            return SimpleNamespace(output_text="Hello there", steps=[])

    monkeypatch.setattr(
        "app.services.gemini_dubbing.genai.Client",
        lambda **kwargs: SimpleNamespace(models=FakeModels(), interactions=FakeInteractions()),
    )
    monkeypatch.setattr(
        GeminiDubbingService,
        "_compress_for_stt",
        staticmethod(lambda _p: (b"audio", "audio/mp3")),
    )

    audio_file = tmp_path / "chunk.wav"
    audio_file.write_bytes(b"RIFFdummy")
    service = GeminiDubbingService(api_key="AIza-test-key")

    result = await service.audio_to_uzbek_script(str(audio_file))

    assert result == "Oxirgi zaxira model ishladi."
    assert called_models == [
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
        "gemini-3.8-flash",
    ]



