from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

APP_NAME = "BEAR AI"
APP_DISPLAY_NAME = "BEAR AI"
EXE_NAME = "BEARAI.exe"
LEGACY_APP_NAME = "TaskPilot"
LEGACY_DISPLAY_NAME = "TaskPilot 任务副驾"
LEGACY_EXE_NAMES = ["TaskPilot.exe", "BEARAI.exe"]

USAGE_TEXT = """BEAR AI 使用说明
================

1. 双击桌面“BEAR AI”图标启动。首次启动会打开本地控制台。
2. 点击页面最上方“一键安装并启动 BEAR AI”，等待日志显示就绪。
3. 已安装的 Ollama、qwen2.5 模型、Node.js 或 OpenClaw 会自动跳过。
4. 如 OpenClaw 控制台要求令牌，请在本机部署中心打开网关状态/终端查看。
5. 在任意软件中选中文字，使用快捷键触发分析；简单任务会自动优先由本机 Ollama 回答，可离线使用且不消耗云端额度。
6. 复杂编程、调试、重构和自动化任务可一键转 Codex；其他任务会推荐合适的主流 AI。
7. 首次使用网页 AI 时，请在浏览器中手动登录。BEAR AI 不保存网页密码、验证码或 Cookie，也不会自动发送消息，更不能绕过官方账号、地区或额度限制。
8. 账号入口中心仅保存登录网址、账号显示名/邮箱和备注，并使用 Windows 当前用户加密；登录密码由浏览器或系统密码管理器填充。
9. 浏览器自动填入需加载本目录 extension 文件夹中的扩展。
10. 完整隐私说明见 privacy-policy.html；应用未通过 ISO、等保、SOC 2 或 GDPR 认证，企业使用前请完成法律与安全评估。

所有服务默认只监听本机回环地址，请勿把 18789 端口直接暴露到公网。
"""

MB_OK = 0x00000000
MB_YESNO = 0x00000004
MB_ICONERROR = 0x00000010
MB_ICONQUESTION = 0x00000020
MB_ICONINFORMATION = 0x00000040
MB_TOPMOST = 0x00040000
IDYES = 6


def resource_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def payload_exe() -> Path:
    bundled = resource_root() / "payload" / EXE_NAME
    if bundled.exists():
        return bundled
    return Path(__file__).resolve().parent / "dist-bear" / EXE_NAME


def message(text: str, flags: int) -> int:
    import ctypes

    return ctypes.windll.user32.MessageBoxW(0, text, APP_DISPLAY_NAME, flags | MB_TOPMOST)


def _tasklist_contains(image_name: str) -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return image_name.lower() in (result.stdout or "").lower()
    except Exception:
        return False


def is_app_running() -> bool:
    return any(_tasklist_contains(name) for name in LEGACY_EXE_NAMES)


def close_running_app() -> None:
    for name in LEGACY_EXE_NAMES:
        try:
            subprocess.run(
                ["taskkill", "/IM", name, "/F"],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass
    time.sleep(1.8)


def desktop_dir() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def start_menu_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def startup_dir() -> Path:
    return start_menu_dir() / "Startup"


def create_shortcut(lnk_path: Path, target_exe: Path, workdir: Path, description: str = APP_DISPLAY_NAME) -> None:
    import win32com.client  # type: ignore

    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortCut(str(lnk_path))
    shortcut.Targetpath = str(target_exe)
    shortcut.WorkingDirectory = str(workdir)
    shortcut.Description = description
    shortcut.IconLocation = f"{target_exe},0"
    shortcut.save()


def remove_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def migrate_legacy_data(install_dir: Path) -> None:
    legacy_dir = Path(os.environ["LOCALAPPDATA"]) / "Programs" / LEGACY_APP_NAME
    if not legacy_dir.exists() or legacy_dir.resolve() == install_dir.resolve():
        return

    for filename in ["config.json", "history.json", "accounts.dat"]:
        src = legacy_dir / filename
        dst = install_dir / filename
        try:
            if src.exists() and not dst.exists():
                shutil.copy2(src, dst)
        except OSError:
            pass

    # Preserve the generated browser bridge token when replacing extension files.
    token_backup = None
    old_bridge = install_dir / "extension" / "bridge-config.js"
    if old_bridge.exists():
        try:
            token_backup = old_bridge.read_bytes()
        except OSError:
            token_backup = None

    extension_src = resource_root() / "extension"
    if extension_src.exists():
        extension_dst = install_dir / "extension"
        try:
            if extension_dst.exists():
                shutil.rmtree(extension_dst)
            shutil.copytree(extension_src, extension_dst)
            if token_backup is not None:
                (extension_dst / "bridge-config.js").write_bytes(token_backup)
        except OSError:
            pass


def install() -> tuple[Path, bool]:
    source = payload_exe()
    if not source.exists():
        raise FileNotFoundError(f"安装包缺少主程序：{source}")

    install_dir = Path(os.environ["LOCALAPPDATA"]) / "Programs" / APP_NAME
    install_dir.mkdir(parents=True, exist_ok=True)
    target_exe = install_dir / EXE_NAME

    try:
        if target_exe.exists():
            try:
                target_exe.unlink()
            except PermissionError:
                old_exe = install_dir / "BEARAI.old.exe"
                remove_file(old_exe)
                target_exe.rename(old_exe)
        shutil.copy2(source, target_exe)
    except PermissionError as exc:
        raise RuntimeError("BEAR AI 正在运行，请先退出右下角托盘里的 BEAR AI，再重新安装。") from exc

    migrate_legacy_data(install_dir)

    extension_src = resource_root() / "extension"
    if extension_src.exists():
        extension_dst = install_dir / "extension"
        if not extension_dst.exists():
            try:
                shutil.copytree(extension_src, extension_dst)
            except OSError:
                pass

    try:
        (install_dir / "使用说明.txt").write_text(USAGE_TEXT, encoding="utf-8-sig")
    except OSError:
        pass

    privacy_src = resource_root() / "privacy-policy.html"
    if privacy_src.exists():
        try:
            shutil.copy2(privacy_src, install_dir / "privacy-policy.html")
        except OSError:
            pass

    desktop = desktop_dir() / f"{APP_DISPLAY_NAME}.lnk"
    start_menu = start_menu_dir() / f"{APP_DISPLAY_NAME}.lnk"
    create_shortcut(desktop, target_exe, install_dir)
    create_shortcut(start_menu, target_exe, install_dir)

    # Remove old product shortcuts to avoid two desktop icons.
    for folder in [desktop_dir(), start_menu_dir()]:
        remove_file(folder / f"{LEGACY_DISPLAY_NAME}.lnk")

    # If the user previously enabled autostart, move the old startup shortcut.
    old_startup = startup_dir() / f"{LEGACY_DISPLAY_NAME}.lnk"
    new_startup = startup_dir() / f"{APP_DISPLAY_NAME}.lnk"
    if old_startup.exists():
        try:
            create_shortcut(new_startup, target_exe, install_dir)
            old_startup.unlink()
        except OSError:
            pass

    return target_exe, True


def main() -> int:
    if os.environ.get("BEAR_INSTALLER_CHECK") == "1" or os.environ.get("TASKPILOT_INSTALLER_CHECK") == "1":
        return 0 if payload_exe().exists() else 2

    answer = message(
        "欢迎安装 BEAR AI。\n\n"
        "将安装到当前用户目录，并创建桌面和开始菜单快捷方式；会自动迁移旧版 TaskPilot 配置与历史记录。\n"
        "不会默认开启开机自启。是否继续？",
        MB_YESNO | MB_ICONQUESTION,
    )
    if answer != IDYES:
        return 0

    if is_app_running():
        answer = message(
            "检测到 BEAR AI / TaskPilot 正在后台运行。\n\n"
            "升级前需要关闭旧进程，是否自动关闭并继续安装？",
            MB_YESNO | MB_ICONQUESTION,
        )
        if answer != IDYES:
            message("安装已取消。请先从托盘退出 BEAR AI 后再运行安装程序。", MB_OK | MB_ICONINFORMATION)
            return 2
        close_running_app()

    try:
        target_exe, _ = install()
    except Exception as exc:  # noqa: BLE001 - installer should show a readable error
        message(f"安装失败：\n{exc}", MB_OK | MB_ICONERROR)
        return 1

    answer = message(
        f"BEAR AI 安装完成。\n\n安装位置：{target_exe.parent}\n"
        "桌面图标和使用说明已创建。\n\n是否立即启动 BEAR AI？",
        MB_YESNO | MB_ICONINFORMATION,
    )
    if answer == IDYES:
        subprocess.Popen(
            [str(target_exe)],
            cwd=str(target_exe.parent),
            close_fds=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
