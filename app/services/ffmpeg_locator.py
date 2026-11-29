from functools import lru_cache
import os
from pathlib import Path
import shutil
import sys
from typing import Literal

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]


def _iter_registry_path_dirs() -> list[Path]:
    if winreg is None:
        return []
    dirs: list[Path] = []
    locations = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    )
    for hive, subkey in locations:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                raw_path, _ = winreg.QueryValueEx(key, "Path")
        except OSError:
            continue
        if not isinstance(raw_path, str):
            continue
        for entry in raw_path.split(os.pathsep):
            cleaned = os.path.expandvars(entry.strip().strip('"'))
            if cleaned:
                dirs.append(Path(cleaned))
    return dirs


def _iter_windows_fallback_files(exe_name: str) -> list[Path]:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    winget_links = local_app_data / "Microsoft" / "WinGet" / "Links"
    winget_packages = local_app_data / "Microsoft" / "WinGet" / "Packages"

    candidates: list[Path] = [
        winget_links / exe_name,
        Path(r"C:\ffmpeg\bin") / exe_name,
        Path(r"C:\Program Files\ffmpeg\bin") / exe_name,
        Path(r"C:\Program Files (x86)\ffmpeg\bin") / exe_name,
        Path(r"C:\ProgramData\chocolatey\bin") / exe_name,
        Path.home() / "scoop" / "apps" / "ffmpeg" / "current" / "bin" / exe_name,
        Path.home() / "scoop" / "shims" / exe_name,
    ]

    if winget_packages.is_dir():
        for pkg_dir in winget_packages.iterdir():
            if "ffmpeg" not in pkg_dir.name.casefold():
                continue
            if pkg_dir.is_dir():
                candidates.extend(pkg_dir.rglob(exe_name))

    return candidates


def find_media_binary(name: Literal["ffmpeg", "ffprobe"]) -> str:
    """Resolve ffmpeg or ffprobe from PATH, Windows Registry PATH, WinGet, or standard install dirs."""
    found = shutil.which(name)
    if found:
        return found

    if sys.platform == "win32":
        exe_name = f"{name}.exe"
        for directory in _iter_registry_path_dirs():
            candidate = directory / exe_name
            if candidate.is_file():
                return str(candidate)

        for candidate in _iter_windows_fallback_files(exe_name):
            if candidate.is_file():
                return str(candidate)

    raise FileNotFoundError(
        f"'{name}' topilmadi. PATH, Windows Registry yoki WinGet/standart papkalarda mavjudligini tekshiring."
    )


@lru_cache(maxsize=4)
def resolve_media_binary(name: Literal["ffmpeg", "ffprobe"]) -> str:
    """Cached wrapper around find_media_binary."""
    return find_media_binary(name)
