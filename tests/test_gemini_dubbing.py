import base64
import io
from types import SimpleNamespace

import pytest

from app.services.gemini_dubbing import GeminiDubbingService


@pytest.mark.asyncio
async def test_transcribe_requests_word_timestamps_and_speaker_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = object.__new__(GeminiDubbingService)
    monkeypatch.setattr(
        GeminiDubbingService,
        "_compress_for_stt",
        staticmethod(lambda _path: (b"audio-data", "audio/mp3")),
    )
    request: dict = {}

    class FakeInteractions:
        def create(self, **kwargs):
            request.update(kwargs)
            word = SimpleNamespace(
                type="word_info",
                text="Salom",
                start_offset="0.1s",
                end_offset="0.5s",
                speaker="spk_1",
            )
            content = SimpleNamespace(annotations=[word])
            step = SimpleNamespace(type="model_output", content=[content])
            return SimpleNamespace(output_text="Salom dunyo", steps=[step])

    class FakeClient:
        interactions = FakeInteractions()

    async def run_with_model_fallback(_primary, _fallbacks, build_call):
        return build_call("gemini-3.5-transcribe")(FakeClient())

    monkeypatch.setattr(service, "_run_with_model_fallback", run_with_model_fallback)

    result = await service.transcribe("chunk.wav")

    assert result == {
        "text": "Salom dunyo",
        "words": [
            {
                "text": "Salom",
                "start_offset": "0.1s",
                "end_offset": "0.5s",
                "speaker": "spk_1",
            }
        ],
    }
    audio_block = request["input"][0]["content"][0]
    assert audio_block["type"] == "audio"
    assert audio_block["mime_type"] == "audio/mp3"
    assert isinstance(audio_block["data"], io.BytesIO)
    assert audio_block["data"].getvalue() == b"audio-data"
    assert request["generation_config"]["transcription_config"]["mode"] == {
        "type": "verbatim",
        "diarization_mode": "speaker",
        "timestamp_granularities": ["word"],
    }


@pytest.mark.asyncio
async def test_synthesize_uses_interactions_speech_metadata_and_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = object.__new__(GeminiDubbingService)
    request: dict = {}
    audio = b"wav-audio"

    class FakeInteractions:
        def create(self, **kwargs):
            request.update(kwargs)
            output_audio = SimpleNamespace(
                data=base64.b64encode(audio).decode("ascii"),
                mime_type="audio/wav",
            )
            return SimpleNamespace(output_audio=output_audio)

    class FakeClient:
        interactions = FakeInteractions()

    async def run_with_model_fallback(_primary, _fallbacks, build_call, fallback=True):
        return build_call("gemini-3.8-flash-tts")(FakeClient())

    monkeypatch.setattr(service, "_run_with_model_fallback", run_with_model_fallback)

    result = await service.synthesize(
        "Assalomu alaykum",
        voice_id="Kore",
        style="warm and clear",
    )

    assert result == audio
    assert request["input"][0]["content"][0]["text"] == "Assalomu alaykum"
    assert request["input"][0]["content"][0]["annotations"] == [
        {"type": "speech_metadata", "style": "warm and clear"}
    ]
    assert request["response_format"] == {"type": "audio"}
    assert request["generation_config"]["speech_config"] == [{"voice": "Kore"}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model_label", "expected"),
    [("male", "male"), ("female", "female"), ("not sure", "unknown")],
)
async def test_detect_vocal_presentation_uses_audio_and_validates_label(
    monkeypatch: pytest.MonkeyPatch,
    model_label: str,
    expected: str,
) -> None:
    service = object.__new__(GeminiDubbingService)
    monkeypatch.setattr(
        GeminiDubbingService,
        "_compress_for_stt",
        staticmethod(lambda _path: (b"audio-data", "audio/mp3")),
    )
    request: dict = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            request.update(kwargs)
            return SimpleNamespace(text=model_label)

    class FakeClient:
        models = FakeModels()

    async def run_with_model_fallback(_primary, _fallbacks, build_call):
        return build_call("gemini-3.5-flash-lite")(FakeClient())

    monkeypatch.setattr(service, "_run_with_model_fallback", run_with_model_fallback)

    result = await service.detect_vocal_presentation("chunk.wav")

    assert result == expected
    assert request["contents"][0].startswith("Listen only to the dominant speaking voice")
    assert request["contents"][1].inline_data.mime_type == "audio/mp3"
