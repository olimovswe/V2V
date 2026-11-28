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

    await media.download_youtube("https://youtube.com/watch?v=abc", tmp_path / "work")

    assert len(commands) == 2
    yt_dlp_cmd = commands[0]
    assert "--ffmpeg-location" in yt_dlp_cmd
    loc_idx = yt_dlp_cmd.index("--ffmpeg-location")
    assert yt_dlp_cmd[loc_idx + 1] == str(fake_ffmpeg.parent)
    assert commands[1][0] == str(fake_ffmpeg)
