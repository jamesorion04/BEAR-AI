from __future__ import annotations

import ctypes
import os
import shutil
import sys
from pathlib import Path

APP_DIR_NAME = "BEAR AI"
LEGACY_PROGRAM_DIRS = ["BEAR AI", "TaskPilot"]
DATA_FILES = ["config.json", "history.json", "accounts.dat"]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_packaged() -> bool:
    """Return True when running with a Windows package identity (MSIX/Store)."""
    if os.environ.get("BEAR_PACKAGED") == "1":
        return True
    if os.environ.get("BEAR_PACKAGED") == "0":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_full_name = kernel32.GetCurrentPackageFullName
        get_full_name.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p]
        get_full_name.restype = ctypes.c_long
        length = ctypes.c_uint32(0)
        result = get_full_name(ctypes.byref(length), None)
        # APPMODEL_ERROR_NO_PACKAGE = 15700. Insufficient buffer (122) means packaged.
        return result != 15700
    except Exception:
        return False


def bundle_dir() -> Path:
    """Read-only code/resource directory (PyInstaller extraction folder or source)."""
    if is_frozen():
        meipass = str(getattr(sys, "_MEIPASS", "") or "")
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def program_dir() -> Path:
    """Directory containing the EXE in frozen mode; source directory in dev mode."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _real_user_home() -> Path:
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        return Path(user_profile)
    return Path.home()


def _migrate_legacy_data(target: Path) -> None:
    local_app_data = _real_user_home() / "AppData" / "Local"
    candidates = [local_app_data / "Programs" / name for name in LEGACY_PROGRAM_DIRS]

    # In ordinary frozen installs the data historically lived next to the EXE.
    exe_dir = program_dir()
    if is_frozen() and exe_dir not in candidates:
        candidates.insert(0, exe_dir)

    for source_dir in candidates:
        try:
            if not source_dir.exists() or source_dir.resolve() == target.resolve():
                continue
            for filename in DATA_FILES:
                source = source_dir / filename
                destination = target / filename
                if source.exists() and not destination.exists():
                    shutil.copy2(source, destination)
        except OSError:
            # Migration is best-effort; the app must still launch with an empty profile.
            continue


def data_dir() -> Path:
    """Writable per-user data directory.

    Ordinary installer builds preserve the legacy EXE-side layout so existing
    users do not lose config. MSIX/Store builds use the package-local AppData
    location because WindowsApps is not writable.
    """
    override = os.environ.get("BEAR_DATA_DIR")
    if override:
        target = Path(override).expanduser()
    elif is_packaged():
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else _real_user_home() / "AppData" / "Local"
        target = base / APP_DIR_NAME
    else:
        target = program_dir()

    try:
        target.mkdir(parents=True, exist_ok=True)
        if is_packaged() or override:
            _migrate_legacy_data(target)
    except OSError:
        # Fall back to the user's local application data if the preferred path is blocked.
        fallback = _real_user_home() / "AppData" / "Local" / APP_DIR_NAME
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    return target
