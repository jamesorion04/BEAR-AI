from __future__ import annotations

import os
import shutil
import subprocess
import time
import urllib.request
import webbrowser
from pathlib import Path

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None

DASHBOARD_URL = "http://127.0.0.1:18789/"
HEALTH_URL = "http://127.0.0.1:18789/healthz"
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
INSTALL_DOCS_URL = "https://docs.openclaw.ai/install"
DOCKER_DOCS_URL = "https://docs.openclaw.ai/install/docker"
WINDOWS_DOCS_URL = "https://docs.openclaw.ai/platforms/windows"
OLLAMA_DOCS_URL = "https://docs.openclaw.ai/providers/ollama"
GITHUB_REPO_URL = "https://github.com/openclaw/openclaw"
WINDOWS_HUB_X64_URL = (
    "https://github.com/openclaw/openclaw-windows-node/releases/latest/download/"
    "OpenClawCompanion-Setup-x64.exe"
)
WINDOWS_HUB_ARM64_URL = (
    "https://github.com/openclaw/openclaw-windows-node/releases/latest/download/"
    "OpenClawCompanion-Setup-arm64.exe"
)
INSTALL_PS_URL = "https://openclaw.ai/install.ps1"

DOCKER_WSL_COMMANDS = """# 在 PowerShell 中打开 WSL2/Ubuntu 后执行
cd ~
git clone https://github.com/openclaw/openclaw.git
cd openclaw
export OPENCLAW_IMAGE="ghcr.io/openclaw/openclaw:latest"
./scripts/docker/setup.sh

# 安装完成后打开
# http://127.0.0.1:18789/
# 网关 Token 位于仓库 .env 文件中
"""

_STATUS_CACHE: dict[str, object] = {}
_STATUS_CACHE_AT = 0.0


def cached_status(force: bool = False, ttl_seconds: float = 10.0) -> dict[str, object]:
    global _STATUS_CACHE_AT
    now = time.time()
    if force or not _STATUS_CACHE or now - _STATUS_CACHE_AT > ttl_seconds:
        _STATUS_CACHE.clear()
        _STATUS_CACHE.update(status())
        _STATUS_CACHE_AT = now
    return dict(_STATUS_CACHE)


def _read_registry_path(root: int, subkey: str) -> str:
    if winreg is None:
        return ""
    try:
        with winreg.OpenKey(root, subkey) as key:
            value, _ = winreg.QueryValueEx(key, "Path")
            return os.path.expandvars(str(value))
    except OSError:
        return ""


def refreshed_path() -> str:
    """Return PATH including installs made after BEAR AI was launched."""
    parts: list[str] = []

    machine = _read_registry_path(
        winreg.HKEY_LOCAL_MACHINE if winreg else 0,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
    )
    user = _read_registry_path(
        winreg.HKEY_CURRENT_USER if winreg else 0,
        "Environment",
    )
    for raw in (machine, user, os.environ.get("Path", "")):
        for item in raw.split(os.pathsep):
            item = item.strip().strip('"')
            if item and item not in parts:
                parts.append(item)

    extras = [
        Path(os.environ.get("APPDATA", "")) / "npm",
        Path(os.environ.get("ProgramFiles", "")) / "nodejs",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama",
        Path(os.environ.get("LOCALAPPDATA", "")) / "OpenClaw" / "deps" / "portable-git" / "cmd",
    ]
    for path in extras:
        text = str(path)
        if path.exists() and text not in parts:
            parts.insert(0, text)

    return os.pathsep.join(parts)


PATH_REFRESH = r"""
$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
$taskPilotExtraPath = @(
  "$env:APPDATA\npm",
  "$env:ProgramFiles\nodejs",
  "$env:LOCALAPPDATA\Programs\Ollama",
  "$env:LOCALAPPDATA\OpenClaw\deps\portable-git\cmd"
) | Where-Object { Test-Path $_ }
$env:Path = (($taskPilotExtraPath + $env:Path) -join ';')
"""


def _run_env() -> dict[str, str]:
    env = os.environ.copy()
    env["Path"] = refreshed_path()
    return env


def _version_command(command: list[str], timeout: float = 8.0) -> str:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_run_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = (result.stdout or result.stderr or "").strip()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines[0][:160] if lines else ""
    except Exception:
        return ""


def _candidate_paths(name: str) -> list[Path]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    app_data = Path(os.environ.get("APPDATA", ""))
    program_files = Path(os.environ.get("ProgramFiles", ""))

    if name in {"node", "node.exe"}:
        return [
            program_files / "nodejs" / "node.exe",
            local_app / "Programs" / "nodejs" / "node.exe",
        ]
    if name in {"npm", "npm.cmd"}:
        return [
            program_files / "nodejs" / "npm.cmd",
            app_data / "npm" / "npm.cmd",
        ]
    if name in {"openclaw", "openclaw.cmd"}:
        return [
            app_data / "npm" / "openclaw.cmd",
            local_app / "Programs" / "nodejs" / "openclaw.cmd",
        ]
    if name in {"git", "git.exe"}:
        return [
            local_app / "OpenClaw" / "deps" / "portable-git" / "cmd" / "git.exe",
            program_files / "Git" / "cmd" / "git.exe",
        ]
    if name in {"docker", "docker.exe"}:
        return [
            program_files / "Docker" / "Docker" / "resources" / "bin" / "docker.exe",
        ]
    if name in {"ollama", "ollama.exe"}:
        return [
            local_app / "Programs" / "Ollama" / "ollama.exe",
            program_files / "Ollama" / "ollama.exe",
        ]
    return []


def _which(name: str) -> str:
    found = shutil.which(name, path=refreshed_path())
    if found:
        return found

    for path in _candidate_paths(name):
        try:
            if path and path.exists():
                return str(path)
        except OSError:
            continue
    return ""


def _http_json(url: str, timeout: float = 1.8) -> tuple[bool, dict | str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read(65536).decode("utf-8", errors="replace")
            if 200 <= response.status < 400:
                import json

                try:
                    return True, json.loads(body)
                except Exception:
                    return True, {"raw": body[:200]}
            return False, {"status": response.status}
    except Exception as exc:
        return False, {"error": type(exc).__name__}


def dashboard_health() -> dict[str, object]:
    ok, data = _http_json(HEALTH_URL)
    if ok:
        detail = data.get("raw", "ok") if isinstance(data, dict) else "ok"
        return {"running": True, "status": 200, "detail": str(detail)[:120]}
    status = data.get("status", 0) if isinstance(data, dict) else 0
    detail = data.get("error", "unavailable") if isinstance(data, dict) else "unavailable"
    return {"running": False, "status": status, "detail": str(detail)}


def ollama_status() -> dict[str, object]:
    exe = _which("ollama.exe") or _which("ollama")
    ok, data = _http_json(OLLAMA_TAGS_URL, timeout=2.5)
    models: list[str] = []
    if ok and isinstance(data, dict):
        for item in data.get("models", []) or []:
            if isinstance(item, dict) and item.get("name"):
                models.append(str(item["name"]))

    recommended = recommend_ollama_model(models)
    return {
        "installed": bool(exe),
        "path": exe,
        "version": _version_command([exe, "--version"], timeout=8) if exe else "",
        "api_running": ok,
        "models": models,
        "recommended_model": recommended,
    }


def recommend_ollama_model(models: list[str]) -> str:
    if not models:
        return ""
    preferred = [
        "qwen2.5:7b",
        "qwen2.5:3b",
        "qwen3:8b",
        "qwen3:4b",
        "llama3.1:8b",
    ]
    lowered = {name.lower(): name for name in models}
    for candidate in preferred:
        if candidate in lowered:
            return lowered[candidate]
    for name in models:
        low = name.lower()
        if "qwen" in low or "llama" in low:
            return name
    return models[0]


def windows_hub_url() -> str:
    arch = (os.environ.get("PROCESSOR_ARCHITECTURE", "") + " " + os.environ.get("PROCESSOR_IDENTIFIER", "")).lower()
    if "arm" in arch:
        return WINDOWS_HUB_ARM64_URL
    return WINDOWS_HUB_X64_URL


def status() -> dict[str, object]:
    node_path = _which("node.exe") or _which("node")
    npm_path = _which("npm.cmd") or _which("npm")
    openclaw_path = _which("openclaw.cmd") or _which("openclaw")
    docker_path = _which("docker.exe") or _which("docker")
    git_path = _which("git.exe") or _which("git")
    ollama = ollama_status()

    health = dashboard_health()
    state_dir = Path.home() / ".openclaw"

    return {
        "node": {
            "installed": bool(node_path),
            "path": node_path,
            "version": _version_command([node_path, "--version"]) if node_path else "",
        },
        "npm": {
            "installed": bool(npm_path),
            "path": npm_path,
            "version": _version_command([npm_path, "--version"]) if npm_path else "",
        },
        "git": {
            "installed": bool(git_path),
            "path": git_path,
            "version": _version_command([git_path, "--version"]) if git_path else "",
        },
        "docker": {
            "installed": bool(docker_path),
            "path": docker_path,
            "version": _version_command([docker_path, "--version"]) if docker_path else "",
            "compose": _version_command([docker_path, "compose", "version"]) if docker_path else "",
        },
        "ollama": ollama,
        "openclaw": {
            "installed": bool(openclaw_path),
            "path": openclaw_path,
            "version": _version_command([openclaw_path, "--version"], timeout=12) if openclaw_path else "",
        },
        "dashboard": health,
        "dashboard_url": DASHBOARD_URL,
        "ollama_docs_url": OLLAMA_DOCS_URL,
        "state_dir": str(state_dir),
        "state_dir_exists": state_dir.exists(),
        "docs_url": INSTALL_DOCS_URL,
        "docker_docs_url": DOCKER_DOCS_URL,
        "windows_docs_url": WINDOWS_DOCS_URL,
        "github_url": GITHUB_REPO_URL,
        "windows_hub_url": windows_hub_url(),
        "docker_commands": DOCKER_WSL_COMMANDS,
    }


def run_in_terminal(title: str, powershell_script: str) -> None:
    """Open a visible PowerShell window for interactive install/onboarding."""
    safe_title = title.replace("'", "’")
    full_script = (
        f"$Host.UI.RawUI.WindowTitle = '{safe_title}'; "
        f"{PATH_REFRESH}; "
        f"{powershell_script}; "
        "Write-Host ''; Write-Host 'BEAR AI: 命令已结束，可查看上方输出。关闭窗口即可。' -ForegroundColor Cyan; "
        "Read-Host '按 Enter 关闭窗口'"
    )
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            full_script,
        ],
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        close_fds=True,
    )


def _connect_ollama_script(model: str) -> str:
    return f"""
$env:OLLAMA_API_KEY = 'ollama-local'
Write-Host '=== BEAR AI: 接入本机 Ollama ===' -ForegroundColor Cyan
Write-Host '使用模型：{model}'
ollama list
if ($LASTEXITCODE -ne 0) {{ Write-Host 'Ollama 未就绪，请先在 BEAR AI 中启动/安装 Ollama。' -ForegroundColor Yellow; return }}
openclaw models list --provider ollama
Write-Host '正在设置默认模型...' -ForegroundColor Cyan
openclaw models set 'ollama/{model}'
if ($LASTEXITCODE -ne 0) {{ Write-Host '模型设置失败；若初始化向导仍在运行，请先完成或选择 Skip for now，再重试。' -ForegroundColor Yellow; return }}
Write-Host '正在安装并启动 OpenClaw 网关...' -ForegroundColor Cyan
openclaw gateway install
openclaw gateway status
Write-Host '完成后可回到 BEAR AI 点击“打开控制台”。' -ForegroundColor Green
"""


def action(action_name: str, payload: dict | None = None) -> dict[str, object]:
    payload = payload if isinstance(payload, dict) else {}

    if action_name == "openclaw_install":
        script = (
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; "
            f"iwr -useb '{INSTALL_PS_URL}' | iex"
        )
        run_in_terminal("安装 OpenClaw 龙虾", script)
        return {"ok": True, "message": "已打开官方安装窗口，请按终端提示完成安装。"}

    if action_name == "openclaw_install_cli_only":
        script = (
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; "
            f"& ([scriptblock]::Create((iwr -useb '{INSTALL_PS_URL}))) -NoOnboard"
        )
        run_in_terminal("安装 OpenClaw CLI", script)
        return {"ok": True, "message": "已打开仅安装 CLI 的终端窗口。"}

    if action_name == "openclaw_onboard":
        run_in_terminal(
            "OpenClaw 初始化向导",
            "openclaw onboard --install-daemon",
        )
        return {"ok": True, "message": "已打开初始化向导；API Key、渠道登录等需你在终端中手动完成。"}

    if action_name == "openclaw_connect_ollama":
        current = cached_status(force=True)
        ollama = current.get("ollama", {}) if isinstance(current.get("ollama"), dict) else {}
        model = str(payload.get("model") or ollama.get("recommended_model") or "").strip()
        if not model:
            return {
                "ok": False,
                "message": "没有检测到 Ollama 模型。请先在 BEAR AI 上方安装 Ollama 并下载 qwen2.5:7b。",
            }
        if not ollama.get("api_running"):
            return {"ok": False, "message": "Ollama API 未运行，请先点击“启动 Ollama 服务”。"}
        run_in_terminal("OpenClaw 接入本机 Ollama", _connect_ollama_script(model))
        return {"ok": True, "message": f"已打开终端，将把 OpenClaw 默认模型设置为 ollama/{model}。"}

    if action_name == "openclaw_models":
        run_in_terminal(
            "OpenClaw Ollama 模型",
            "$env:OLLAMA_API_KEY='ollama-local'; openclaw models list --provider ollama",
        )
        return {"ok": True, "message": "已打开终端查询 OpenClaw 可见的 Ollama 模型。"}

    if action_name == "openclaw_gateway_install":
        run_in_terminal(
            "安装 OpenClaw 后台服务",
            "openclaw gateway install; openclaw gateway status",
        )
        return {"ok": True, "message": "已打开网关服务安装窗口。"}

    if action_name == "openclaw_gateway_start":
        run_in_terminal(
            "启动 OpenClaw 网关",
            "openclaw gateway start; openclaw gateway status",
        )
        return {"ok": True, "message": "已打开网关启动窗口。"}

    if action_name == "openclaw_gateway_status":
        run_in_terminal(
            "OpenClaw 网关状态",
            "openclaw gateway status",
        )
        return {"ok": True, "message": "已在新终端查询网关状态。"}

    if action_name == "openclaw_doctor":
        run_in_terminal(
            "OpenClaw 诊断",
            "openclaw doctor",
        )
        return {"ok": True, "message": "已打开诊断窗口。"}

    if action_name == "openclaw_update":
        run_in_terminal(
            "更新 OpenClaw",
            "openclaw update",
        )
        return {"ok": True, "message": "已打开更新窗口。"}

    if action_name == "openclaw_dashboard":
        webbrowser.open(DASHBOARD_URL)
        return {"ok": True, "message": "正在打开 OpenClaw 控制台；若未启动，请先完成安装和网关启动。"}

    if action_name == "openclaw_ollama_docs":
        webbrowser.open(OLLAMA_DOCS_URL)
        return {"ok": True, "message": "已打开 OpenClaw + Ollama 官方配置文档。"}

    if action_name == "openclaw_docs":
        webbrowser.open(INSTALL_DOCS_URL)
        return {"ok": True, "message": "已打开官方安装文档。"}

    if action_name == "openclaw_windows_docs":
        webbrowser.open(WINDOWS_DOCS_URL)
        return {"ok": True, "message": "已打开 Windows/WSL2 部署文档。"}

    if action_name == "openclaw_docker_docs":
        webbrowser.open(DOCKER_DOCS_URL)
        return {"ok": True, "message": "已打开官方 Docker 部署文档。"}

    if action_name == "openclaw_github":
        webbrowser.open(GITHUB_REPO_URL)
        return {"ok": True, "message": "已打开 OpenClaw 官方仓库。"}

    if action_name == "openclaw_download_hub":
        webbrowser.open(windows_hub_url())
        return {"ok": True, "message": "已打开官方 Windows Hub 安装包下载地址；下载完成后按普通安装程序操作。"}

    if action_name == "openclaw_state_dir":
        state_dir = Path.home() / ".openclaw"
        state_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer.exe", str(state_dir)])
        return {"ok": True, "message": f"已打开状态目录：{state_dir}"}

    return {"ok": False, "message": f"未知 OpenClaw 操作：{action_name}"}
