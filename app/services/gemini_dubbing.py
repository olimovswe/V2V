import asyncio
import base64
import io
import logging
import re
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable, Literal, TypeVar

from google import genai
from google.genai import types
from app.core.config import settings
from app.services.ffmpeg_locator import resolve_media_binary

T = TypeVar("T")
logger = logging.getLogger(__name__)


class GeminiConfigurationError(RuntimeError):
    pass


class GeminiDubbingService:
    def __init__(self, api_key: str | None = None) -> None:
        raw_key = api_key if api_key is not None else settings.gemini_api_key
        key = raw_key.strip().strip('"').strip("'")
        if not key:
            raise GeminiConfigurationError("GEMINI_API_KEY is not configured")

        self._key = key
        http_opts = types.HttpOptions(api_version=settings.gemini_api_version, timeout=45_000)
        # AQ. kalitlari uchun avval Vertex AI Express (project/location siz), zaxirada AI Studio (v1beta)
        if key.startswith("AQ."):
            self._clients = [
                genai.Client(vertexai=True, api_key=key),
                genai.Client(api_key=key, http_options=http_opts),
            ]
        else:
            self._clients = [genai.Client(api_key=key, http_options=http_opts)]

    @staticmethod
    def _is_rate_limit_error(exc: Exception) -> bool:
        msg = str(exc).upper()
        return "429" in msg or "RESOURCE_EXHAUSTED" in msg

    @staticmethod
    def _is_model_unavailable_error(exc: Exception) -> bool:
        msg = str(exc).upper()
        return "404" in msg or "NOT_FOUND" in msg or "MODEL_NOT_FOUND" in msg

    @staticmethod
    def _extract_retry_delay(exc: Exception, default_delay: float) -> float:
        match = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)\s*s", str(exc), re.IGNORECASE)
        if match:
            return min(max(0.1, float(match.group(1))), 60.0)
        return min(default_delay, 60.0)

    async def _run_with_client(
        self,
        fn: Callable[[genai.Client], T],
        retries: int = 2,
        timeout_sec: float = 45.0,
        retry_on_rate_limit: bool = True,
    ) -> T:
        last_err: Exception | None = None
        for idx, client in enumerate(list(self._clients)):
            delay = 1.0
            for attempt in range(retries):
                try:
                    result = await asyncio.wait_for(asyncio.to_thread(fn, client), timeout=timeout_sec)
                    if idx > 0:
                        self._clients = [client] + [c for c in self._clients if c is not client]
                    return result
                except TimeoutError:
                    last_err = TimeoutError(f"Gemini API request timed out after {timeout_sec:.0f}s")
                    if attempt < retries - 1:
                        await asyncio.sleep(delay)
                        delay *= 2
                except Exception as exc:
                    last_err = exc
                    msg = str(exc).upper()
                    # Kalit boshqa gateway'ga tegishli bo'lsa keyingi client'ga o'tamiz
                    if any(code in msg for code in ("401", "403", "API_KEY_INVALID", "API_KEY_SERVICE_BLOCKED")):
                        break
                    if self._is_model_unavailable_error(exc):
                        break
                    if self._is_rate_limit_error(exc):
                        if not retry_on_rate_limit:
                            detail = str(last_err) if str(last_err) else type(last_err).__name__
                            raise RuntimeError(f"Gemini API failed: {detail}") from exc
                        if attempt < retries - 1:
                            wait_sec = self._extract_retry_delay(exc, delay)
                            await asyncio.sleep(wait_sec)
                            delay *= 2
                            continue
                    elif attempt < retries - 1:
                        await asyncio.sleep(delay)
                        delay *= 2
        detail = str(last_err) if last_err and str(last_err) else type(last_err).__name__
        raise RuntimeError(f"Gemini API failed: {detail}")

    async def _run_with_model_fallback(
        self,
        primary_model: str,
        fallback_models: tuple[str, ...],
        build_call: Callable[[str], Callable[[genai.Client], T]],
        fallback: bool = True,
    ) -> T:
        models = tuple(dict.fromkeys((primary_model, *fallback_models)))
        for index, model_name in enumerate(models):
            try:
                return await self._run_with_client(
                    build_call(model_name),
                    retry_on_rate_limit=not fallback or index == len(models) - 1,
                )
            except Exception:
                if not fallback or index == len(models) - 1:
                    raise
        raise RuntimeError("No Gemini models were configured")

    @staticmethod
    def _compress_for_stt(audio_path: str) -> tuple[bytes, str]:
        src = Path(audio_path)
        try:
            ffmpeg_bin = resolve_media_binary("ffmpeg")
        except FileNotFoundError:
            return src.read_bytes(), "audio/wav"

        mp3_path = src.with_suffix(".stt.mp3")
        try:
            res = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-b:a", "32k", str(mp3_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if res.returncode == 0 and mp3_path.exists():
                return mp3_path.read_bytes(), "audio/mp3"
        finally:
            mp3_path.unlink(missing_ok=True)
        return src.read_bytes(), "audio/wav"

    @staticmethod
    def _ensure_wav_bytes(audio_bytes: bytes, mime_type: str) -> bytes:
        # Agar Gemini raw PCM (header'siz audio) qaytarsa, FFmpeg o'qiy olishi uchun WAV sarlavha qo'shamiz
        if "pcm" in mime_type.lower() or "l16" in mime_type.lower():
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(audio_bytes)
            return buf.getvalue()
        return audio_bytes

    async def transcribe(self, audio_path: str) -> dict[str, Any]:
        audio_bytes, mime_type = await asyncio.to_thread(self._compress_for_stt, audio_path)

        def build_call(model_name: str) -> Callable[[genai.Client], dict[str, Any]]:
            def call(client: genai.Client) -> dict[str, Any]:
                resp = client.interactions.create(
                    model=model_name,
                    input=[
                        {
                            "type": "user_input",
                            "content": [
                                {
                                    "type": "audio",
                                    "data": io.BytesIO(audio_bytes),
                                    "mime_type": mime_type,
                                }
                            ],
                        }
                    ],
                    generation_config={
                        "transcription_config": {
                            "mode": {
                                "type": "verbatim",
                                "diarization_mode": "speaker",
                                "timestamp_granularities": ["word"],
                            }
                        }
                    },
                )
                words: list[dict[str, str | None]] = []
                for step in getattr(resp, "steps", None) or []:
                    if getattr(step, "type", None) != "model_output":
                        continue
                    for content in getattr(step, "content", None) or []:
                        for annotation in getattr(content, "annotations", None) or []:
                            if getattr(annotation, "type", None) == "word_info":
                                words.append(
                                    {
                                        "text": getattr(annotation, "text", None),
                                        "start_offset": getattr(annotation, "start_offset", None),
                                        "end_offset": getattr(annotation, "end_offset", None),
                                        "speaker": getattr(annotation, "speaker", None),
                                    }
                                )
                return {"text": (getattr(resp, "output_text", None) or "").strip(), "words": words}

            return call

        return await self._run_with_model_fallback(
            settings.gemini_model_stt,
            (),
            build_call,
        )

    async def detect_vocal_presentation(
        self,
        audio_path: str,
    ) -> Literal["male", "female", "unknown"]:
        audio_bytes, mime_type = await asyncio.to_thread(self._compress_for_stt, audio_path)
        prompt = (
            "Listen only to the dominant speaking voice in this short audio. "
            "Classify its audible vocal presentation as male, female, or unknown; "
            "do not infer the speaker's identity or age. If speech is absent, "
            "voices are mixed, or the sound is ambiguous, answer unknown. "
            "Return exactly one lowercase word: male, female, or unknown."
        )

        def build_call(model_name: str) -> Callable[[genai.Client], str]:
            def call(client: genai.Client) -> str:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[
                        prompt,
                        types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                    ],
                )
                return (response.text or "").strip().lower().strip("` .\n\t")

            return call

        label = await self._run_with_model_fallback(
            settings.gemini_model_text,
            (settings.gemini_model_text_fallback, settings.gemini_model_text_fallback_2),
            build_call,
        )
        if label == "male":
            return "male"
        if label == "female":
            return "female"
        if label != "unknown":
            logger.warning("Gemini voice detection returned an unsupported label; using unknown")
        return "unknown"

    async def translate(self, text: str, target_seconds: int = 20) -> str:
        if not text.strip():
            return ""
        max_words = max(8, int(target_seconds * 2.4))
        prompt = (
            "Sen professional o'zbek dublyaj tarjimonisan. Quyidagi matnni tabiiy, jonli o'zbek tiliga tarjima qil.\n"
            "Qoidalar:\n"
            "1. Faqat tayyor o'zbekcha tarjima matnini qaytar (izoh yozma).\n"
            "2. Texnik atamalar (API, Python, server, function) va ismlarni to'g'ri saqla.\n"
            f"3. Matn {target_seconds} soniya ichida o'qilishiga sig'ishi uchun maksimal {max_words} ta so'zdan oshmasin.\n\n"
            f"Asl matn:\n{text}"
        )

        def build_call(model_name: str) -> Callable[[genai.Client], str]:
            def call(client: genai.Client) -> str:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return (resp.text or "").strip()

            return call

        return await self._run_with_model_fallback(
            settings.gemini_model_text,
            (settings.gemini_model_text_fallback, settings.gemini_model_text_fallback_2),
            build_call,
        )

    async def audio_to_uzbek_script(self, audio_path: str, target_seconds: int = 45) -> str:
        """Transcribe with word timing, then translate the transcript for the chunk duration."""
        transcript = await self.transcribe(audio_path)
        if not transcript["text"]:
            return ""
        return await self.translate(transcript["text"], target_seconds=target_seconds)

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        style: str = "warm and natural",
        fallback: bool = True,
    ) -> bytes:
        def build_call(model_name: str) -> Callable[[genai.Client], bytes]:
            def call_tts(client: genai.Client) -> bytes:
                resp = client.interactions.create(
                    model=model_name,
                    input=[
                        {
                            "type": "user_input",
                            "content": [
                                {
                                    "type": "text",
                                    "text": text,
                                    "annotations": [
                                        {"type": "speech_metadata", "style": style}
                                    ],
                                }
                            ],
                        }
                    ],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": voice_id}]},
                )
                output_audio = getattr(resp, "output_audio", None)
                encoded_audio = getattr(output_audio, "data", None)
                if encoded_audio:
                    audio_bytes = (
                        base64.b64decode(encoded_audio)
                        if isinstance(encoded_audio, str)
                        else encoded_audio
                    )
                    mime = getattr(output_audio, "mime_type", None) or "audio/wav"
                    return self._ensure_wav_bytes(audio_bytes, mime)
                raise RuntimeError(f"Gemini TTS ({model_name}) returned no audio")

            return call_tts

        return await self._run_with_model_fallback(
            settings.gemini_model_tts,
            (settings.gemini_model_tts_fallback,),
            build_call,
            fallback=fallback,
        )

    async def dub_chunk(
        self,
        audio_path: str,
        voice_id: str,
        style: str,
        target_seconds: int = 45,
    ) -> bytes:
        uz_text = await self.audio_to_uzbek_script(audio_path, target_seconds=target_seconds)
        if not uz_text:
            return b""
        return await self.synthesize(uz_text, voice_id=voice_id, style=style)