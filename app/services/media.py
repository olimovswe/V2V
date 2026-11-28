import asyncio
import json
import subprocess
import sys
from pathlib import Path
from app.core.config import settings
from app.services.ffmpeg_locator import resolve_media_binary


class MediaService:
    @property
    def ffmpeg_bin(self) -> str:
        return resolve_media_binary("ffmpeg")

    @property
    def ffprobe_bin(self) -> str:
        return resolve_media_binary("ffprobe")

    async def get_youtube_metadata(self, url: str) -> dict:
        command = [
            sys.executable, "-m", "yt_dlp",
            "--dump-json", "--no-playlist", "--no-warnings", url,
        ]
        stdout = await self._run_capture(command)
        info = json.loads(stdout)
        duration = int(info.get("duration") or 0)
        if duration <= 0:
            raise ValueError("Video davomiyligini aniqlab bo'lmadi")
        if duration > settings.max_video_duration_sec:
            raise ValueError(
                f"Video juda uzun ({duration}s). MVP v1 limiti: {settings.max_video_duration_sec}s (15 daqiqa)"
            )
        return {
            "external_id": str(info["id"]),
            "title": str(info.get("title") or "Untitled"),
            "duration_sec": duration,
        }

    async def download_youtube(self, url: str, work_dir: Path) -> tuple[Path, Path]:
        work_dir.mkdir(parents=True, exist_ok=True)
        video_out = work_dir / "source.mp4"
        audio_out = work_dir / "source.wav"

        ffmpeg_dir = str(Path(self.ffmpeg_bin).parent)
        dl_cmd = [
            sys.executable, "-m", "yt_dlp",
            "--no-playlist",
            "--ffmpeg-location", ffmpeg_dir,
            "-f", "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "-o", str(video_out),
            url,
        ]
        await self._run(dl_cmd)
        await self.extract_audio(str(video_out), str(audio_out))
        return video_out, audio_out

    async def extract_audio(self, video_path: str, output_path: str) -> None:
        command = [
            self.ffmpeg_bin, "-y", "-i", video_path,
            "-vn", "-ac", "1", "-ar", "24000",
            "-c:a", "pcm_s16le", output_path,
        ]
        await self._run(command)

    async def split_audio_chunks(
        self,
        audio_path: Path,
        chunks_dir: Path,
        chunk_sec: int = 45,
    ) -> list[Path]:
        chunks_dir.mkdir(parents=True, exist_ok=True)
        pattern = str(chunks_dir / "chunk_%04d.wav")
        command = [
            self.ffmpeg_bin, "-y", "-i", str(audio_path),
            "-f", "segment",
            "-segment_time", str(chunk_sec),
            "-c", "copy",
            pattern,
        ]
        await self._run(command)
        return sorted(chunks_dir.glob("chunk_*.wav"))

    async def get_audio_duration(self, audio_path: Path) -> float:
        command = [
            self.ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        out = await self._run_capture(command)
        return max(0.1, float(out.strip()))

    async def align_chunk_duration(
        self,
        raw_tts_path: Path | None,
        aligned_path: Path,
        target_duration: float,
    ) -> None:
        aligned_path.parent.mkdir(parents=True, exist_ok=True)
        if raw_tts_path is None or not raw_tts_path.exists() or raw_tts_path.stat().st_size == 0:
            command = [
                self.ffmpeg_bin, "-y",
                "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                "-t", f"{target_duration:.3f}",
                "-c:a", "pcm_s16le",
                str(aligned_path),
            ]
            await self._run(command)
            return

        raw_dur = await self.get_audio_duration(raw_tts_path)
        if raw_dur > target_duration:
            speed = min(raw_dur / target_duration, 1.35)
            afilter = f"atempo={speed:.3f},apad=whole_dur={target_duration:.3f}"
        else:
            afilter = f"apad=whole_dur={target_duration:.3f}"

        command = [
            self.ffmpeg_bin, "-y",
            "-i", str(raw_tts_path),
            "-af", afilter,
            "-t", f"{target_duration:.3f}",
            "-ac", "1", "-ar", "24000",
            "-c:a", "pcm_s16le",
            str(aligned_path),
        ]
        await self._run(command)

    async def concat_audio_chunks(self, chunk_paths: list[Path], output_path: Path) -> None:
        if not chunk_paths:
            raise ValueError("Birlashtirish uchun audio bo'laklar topilmadi")
        list_file = output_path.parent / "concat_list.txt"
        lines = [f"file '{p.resolve().as_posix()}'" for p in chunk_paths]
        list_file.write_text("\n".join(lines), encoding="utf-8")

        command = [
            self.ffmpeg_bin, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:a", "pcm_s16le",
            str(output_path),
        ]
        await self._run(command)

    async def mux_dubbed_audio(
        self,
        video_path: str,
        dubbed_audio_path: str,
        output_path: str,
    ) -> None:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        command = [
            self.ffmpeg_bin, "-y",
            "-i", video_path,
            "-i", dubbed_audio_path,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            output_path,
        ]
        await self._run(command)

    @staticmethod
    async def _run(command: list[str]) -> None:
        def run_sync() -> None:
            res = subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if res.returncode != 0:
                error = (res.stderr or "").strip()
                raise RuntimeError(f"Command failed ({Path(command[0]).name}): {error[-1000:]}")

        await asyncio.to_thread(run_sync)

    @staticmethod
    async def _run_capture(command: list[str]) -> str:
        def run_sync() -> str:
            res = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if res.returncode != 0:
                error = (res.stderr or "").strip()
                raise RuntimeError(f"Command failed ({Path(command[0]).name}): {error[-1000:]}")
            return res.stdout or ""

        return await asyncio.to_thread(run_sync)