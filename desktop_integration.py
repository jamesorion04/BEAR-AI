from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import paths

APP_NAME = "BEAR AI"
APP_DISPLAY_NAME = "BEAR AI"


def app_dir() -> Path:
    return paths.data_dir()


def source_dir() -> Path:
    return paths.bundle_dir()


def program_dir() -> Path:
    return paths.program_dir()


def startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def start_menu_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def desktop_dir() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def shortcut_path(location: str) -> Path:
    filename = f"{APP_DISPLAY_NAME}.lnk"
    if location == "startup":
        return startup_dir() / filename
    if location == "start_menu":
        return start_menu_dir() / filename
    return desktop_dir() / filename


def launch_command() -> tuple[str, list[str], str]:
    """Return target, arguments, working directory for the current app."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return str(exe), "", str(exe.parent)

    folder = program_dir()
    pythonw = folder / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    script = folder / "app.py"
    return str(pythonw), f'"{script}"', str(folder)


def create_shortcut(location: str) -> str:
    target, arguments, workdir = launch_command()
    lnk_path = shortcut_path(location)
    lnk_path.parent.mkdir(parents=True, exist_ok=True)

    import win32com.client  # type: ignore

    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortCut(str(lnk_path))
    shortcut.Targetpath = target
    shortcut.Arguments = arguments
    shortcut.WorkingDirectory = workdir
    shortcut.Description = APP_DISPLAY_NAME
    if getattr(sys, "frozen", False):
        icon = Path(sys.executable).resolve()
    else:
        icon = program_dir() / "BEARAI.exe"
    if icon.exists():
        shortcut.IconLocation = f"{icon},0"
    shortcut.save()
    return str(lnk_path)


def remove_shortcut(location: str) -> None:
    path = shortcut_path(location)
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def shortcut_exists(location: str) -> bool:
    return shortcut_path(location).exists()


def set_autostart(enabled: bool) -> str:
    if enabled:
        return create_shortcut("startup")
    remove_shortcut("startup")
    return ""


def autostart_enabled() -> bool:
    return shortcut_exists("startup")


def install_for_current_user() -> dict[str, str]:
    """Install the frozen EXE and companion files under the user's Programs folder."""
    if not getattr(sys, "frozen", False):
        # Source mode does not copy the whole virtual environment; shortcuts point to source.
        desktop = create_shortcut("desktop")
        start_menu = create_shortcut("start_menu")
        return {
            "install_dir": str(app_dir()),
            "desktop_shortcut": desktop,
            "start_menu_shortcut": start_menu,
            "mode": "source",
        }

    install_dir = Path(os.environ["LOCALAPPDATA"]) / "Programs" / APP_NAME
    install_dir.mkdir(parents=True, exist_ok=True)
    current_exe = Path(sys.executable).resolve()
    target_exe = install_dir / "BEARAI.exe"

    if current_exe != target_exe:
        shutil.copy2(current_exe, target_exe)

    for name in ["config.json", "README.md", "快速开始.txt"]:
        src = app_dir() / name
        if src.exists():
            shutil.copy2(src, install_dir / name)

    extension_src = app_dir() / "extension"
    if extension_src.exists():
        extension_dst = install_dir / "extension"
        if extension_dst.exists():
            shutil.rmtree(extension_dst)
        shutil.copytree(extension_src, extension_dst)

    # Shortcuts created after copy point to the installed location because sys.executable
    # may still be the source EXE. Create them explicitly via a small COM block.
    import win32com.client  # type: ignore

    for location, folder in [
        ("desktop", desktop_dir()),
        ("start_menu", start_menu_dir()),
    ]:
        folder.mkdir(parents=True, exist_ok=True)
        lnk = folder / f"{APP_DISPLAY_NAME}.lnk"
        shell = win32com.client.Dispatch("WScript.Shell")
        sc = shell.CreateShortCut(str(lnk))
        sc.Targetpath = str(target_exe)
        sc.WorkingDirectory = str(install_dir)
        sc.Description = APP_DISPLAY_NAME
        sc.IconLocation = f"{target_exe},0"
        sc.save()

    return {
        "install_dir": str(install_dir),
        "desktop_shortcut": str(shortcut_path("desktop")),
        "start_menu_shortcut": str(shortcut_path("start_menu")),
        "mode": "frozen",
    }


def integration_status() -> dict[str, object]:
    return {
        "autostart": autostart_enabled(),
        "desktop_shortcut": shortcut_exists("desktop"),
        "start_menu_shortcut": shortcut_exists("start_menu"),
        "startup_path": str(shortcut_path("startup")),
        "desktop_path": str(shortcut_path("desktop")),
        "install_dir": str(
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / APP_NAME
        ),
        "frozen": bool(getattr(sys, "frozen", False)),
    }


def open_in_explorer(path: str | Path) -> None:
    path = Path(path)
    if path.is_file():
        path = path.parent
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(str(path))  # type: ignore[attr-defined]
