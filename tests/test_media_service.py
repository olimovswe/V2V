import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import ffmpeg_locator
from app.services.media import MediaService


def test_find_media_binary_uses_registry_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "ffmpeg_bin"
    bin_dir.mkdir()
    ffmpeg_exe = bin_dir / "ffmpeg.exe"
    ffmpeg_exe.write_bytes(b"")

    monkeypatch.setattr(ffmpeg_locator.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ffmpeg_locator.sys, "platform", "win32")
    monkeypatch.setattr(ffmpeg_locator, "_iter_registry_path_dirs", lambda: [bin_dir])
    monkeypatch.setattr(ffmpeg_locator, "_iter_windows_fallback_files", lambda _exe: [])

    assert ffmpeg_locator.find_media_binary("ffmpeg") == str(ffmpeg_exe)


def test_find_media_binary_uses_winget_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    winget_bin = tmp_path / "Microsoft" / "WinGet" / "Packages" / "Gyan.FFmpeg" / "bin"
    winget_bin.mkdir(parents=True)
    ffprobe_exe = winget_bin / "ffprobe.exe"
    ffprobe_exe.write_bytes(b"")

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ffmpeg_locator.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ffmpeg_locator.sys, "platform", "win32")
    monkeypatch.setattr(ffmpeg_locator, "_iter_registry_path_dirs", lambda: [])

    assert ffmpeg_locator.find_media_binary("ffprobe") == str(ffprobe_exe)


@pytest.mark.asyncio
async def test_download_youtube_passes_ffmpeg_location(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    commands: list[list[str]] = []
    fake_ffmpeg = tmp_path / "bin" / "ffmpeg.exe"
    fake_ffmpeg.parent.mkdir(parents=True)
    fake_ffmpeg.write_bytes(b"")

    monkeypatch.setattr("app.services.media.resolve_media_binary", lambda _name: str(fake_ffmpeg))

    async def fake_run(command: list[str]) -> None:
        commands.append(command)

    media = MediaService()
    monkeypatch.setattr(media, "_run", fake_run)

    await media.download_youtube(
        "https://youtube.com/watch?v=abc",
        tmp_path / "work",
        resolution="720p",
    )

    assert len(commands) == 2
    yt_dlp_cmd = commands[0]
    assert "--ffmpeg-location" in yt_dlp_cmd
    loc_idx = yt_dlp_cmd.index("--ffmpeg-location")
    assert yt_dlp_cmd[loc_idx + 1] == str(fake_ffmpeg.parent)
    format_idx = yt_dlp_cmd.index("-f")
    assert yt_dlp_cmd[format_idx + 1].startswith("bestvideo[ext=mp4][height<=720]")
    assert commands[1][0] == str(fake_ffmpeg)


@pytest.mark.asyncio
async def test_create_hls_package_uses_configured_chunk_duration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_ffmpeg = tmp_path / "bin" / "ffmpeg"
    fake_ffmpeg.parent.mkdir(parents=True)
    fake_ffmpeg.write_bytes(b"")
    monkeypatch.setattr("app.services.media.resolve_media_binary", lambda _name: str(fake_ffmpeg))
    monkeypatch.setattr("app.services.media.settings.chunk_duration_sec", 20)
    commands: list[list[str]] = []
    media = MediaService()

    async def fake_run(command: list[str]) -> None:
        commands.append(command)
        Path(command[-1]).write_text("#EXTM3U\n", encoding="utf-8")

    monkeypatch.setattr(media, "_run", fake_run)

    playlist = await media.create_hls_package(tmp_path / "video.mp4", tmp_path / "hls")

    assert playlist == tmp_path / "hls" / "playlist.m3u8"
    assert playlist.is_file()
    assert commands[0][commands[0].index("-hls_time") + 1] == "20"
    assert commands[0][commands[0].index("-hls_playlist_type") + 1] == "vod"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("codec", "pixel_format", "expected_video_codec"),
    [
        ("av1", "yuv420p", "libx264"),
        ("h264", "yuv420p", "copy"),
    ],
)
async def test_mux_uses_browser_compatible_h264_for_final_video(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    codec: str,
    pixel_format: str,
    expected_video_codec: str,
) -> None:
    fake_ffmpeg = tmp_path / "bin" / "ffmpeg"
    fake_ffmpeg.parent.mkdir(parents=True)
    fake_ffmpeg.write_bytes(b"")
    monkeypatch.setattr("app.services.media.resolve_media_binary", lambda _name: str(fake_ffmpeg))
    media = MediaService()
    commands: list[list[str]] = []

    async def fake_capture(_command: list[str]) -> str:
        return json.dumps({
            "streams": [{
                "codec_name": codec,
                "pix_fmt": pixel_format,
                "width": 608,
                "height": 1080,
            }]
        })

    async def fake_run(command: list[str]) -> None:
        commands.append(command)

    monkeypatch.setattr(media, "_run_capture", fake_capture)
    monkeypatch.setattr(media, "_run", fake_run)

    await media.mux_dubbed_audio(
        str(tmp_path / "source.mp4"),
        str(tmp_path / "dubbed.wav"),
        str(tmp_path / "output.mp4"),
    )

    command = commands[0]
    assert command[command.index("-c:v") + 1] == expected_video_codec
    if expected_video_codec == "libx264":
        assert command[command.index("-pix_fmt") + 1] == "yuv420p"
