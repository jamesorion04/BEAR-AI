from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import account_store
import ai_sites
import assistant
import desktop_integration
import history_store
import openclaw_deploy
import paths


APP_PORT = 17653
APP_URL = f"http://127.0.0.1:{APP_PORT}/"
OLLAMA_SETUP_URL = "https://ollama.com/download/OllamaSetup.exe"
OLLAMA_API = "http://127.0.0.1:11434"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)

LOCK = threading.RLock()
QUIT_EVENT = threading.Event()

JOB = {
    "running": False,
    "status": "等待操作",
    "model": str(assistant.CONFIG.get("ollama", {}).get("model", "qwen2.5:7b")),
    "logs": [],
    "updated_at": time.time(),
}

SYS_STATUS = {
    "ollama_exe": None,
    "api_ready": False,
    "models": [],
    "checked_at": None,
}

ANALYSIS = {
    "seq": 0,
    "status": "idle",
    "result": None,
    "updated_at": time.time(),
}

LAST_UI_POLL = 0.0
LAST_OPEN_WINDOW = 0.0

PENDING_BRIDGE = {
    "id": "",
    "prompt": "",
    "provider": "",
    "created_at": 0.0,
}


def log_job(message: str) -> None:
    with LOCK:
        JOB["logs"].append(f"[{time.strftime('%H:%M:%S')}] {message}")
        JOB["logs"] = JOB["logs"][-300:]
        JOB["updated_at"] = time.time()
    assistant.logger.info(message)


def set_job_status(status: str) -> None:
    with LOCK:
        JOB["status"] = status
        JOB["updated_at"] = time.time()


def save_model(model: str) -> None:
    model = (model or "").strip() or "qwen2.5:7b"
    assistant.CONFIG.setdefault("ollama", {})["model"] = model
    with LOCK:
        JOB["model"] = model
    try:
        assistant.CONFIG_PATH.write_text(
            json.dumps(assistant.CONFIG, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log_job(f"已保存模型：{model}")
    except Exception as exc:
        log_job(f"保存模型配置失败：{exc}")


def persist_config() -> None:
    assistant.CONFIG_PATH.write_text(
        json.dumps(assistant.CONFIG, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def ensure_bridge_token() -> str:
    bridge = assistant.CONFIG.setdefault("bridge", {})
    if not bridge.get("token"):
        bridge["token"] = uuid.uuid4().hex
        persist_config()
    return str(bridge["token"])


def extension_dir() -> Path:
    return desktop_integration.app_dir() / "extension"


def ensure_extension_files() -> None:
    target = extension_dir()
    bundled = desktop_integration.source_dir() / "extension"

    try:
        target.mkdir(parents=True, exist_ok=True)

        # Upgrade extension code while preserving the generated local token file.
        if bundled.exists() and bundled != target:
            for item in bundled.iterdir():
                if item.name == "bridge-config.js":
                    continue
                destination = target / item.name
                if item.is_dir():
                    shutil.copytree(item, destination, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, destination)

        token = ensure_bridge_token()
        (target / "bridge-config.js").write_text(
            "window.TASKPILOT_CONFIG = "
            + json.dumps(
                {"server": f"http://127.0.0.1:{APP_PORT}", "token": token},
                ensure_ascii=False,
                indent=2,
            )
            + ";\n",
            encoding="utf-8",
        )
    except Exception as exc:
        assistant.logger.warning("生成浏览器扩展配置失败: %s", exc)


def push_bridge_prompt(prompt: str, provider: str = "") -> str:
    prompt = (prompt or "").strip()
    if not prompt:
        return ""
    prompt_id = uuid.uuid4().hex[:12]
    with LOCK:
        PENDING_BRIDGE["id"] = prompt_id
        PENDING_BRIDGE["prompt"] = prompt
        PENDING_BRIDGE["provider"] = (provider or "").strip().lower()
        PENDING_BRIDGE["created_at"] = time.time()
    return prompt_id


def bridge_pending(token: str) -> dict:
    expected = str(assistant.CONFIG.get("bridge", {}).get("token", ""))
    if not expected or token != expected:
        return {"ok": False, "message": "invalid token"}
    with LOCK:
        if not PENDING_BRIDGE["id"]:
            return {"ok": True, "id": "", "prompt": "", "provider": ""}
        return {
            "ok": True,
            "id": PENDING_BRIDGE["id"],
            "prompt": PENDING_BRIDGE["prompt"],
            "provider": PENDING_BRIDGE.get("provider", ""),
        }


def bridge_ack(token: str, prompt_id: str) -> bool:
    expected = str(assistant.CONFIG.get("bridge", {}).get("token", ""))
    if not expected or token != expected:
        return False
    with LOCK:
        if PENDING_BRIDGE["id"] == prompt_id:
            PENDING_BRIDGE["id"] = ""
            PENDING_BRIDGE["prompt"] = ""
            PENDING_BRIDGE["provider"] = ""
        return True


def set_autostart(enabled: bool) -> None:
    path = desktop_integration.set_autostart(enabled)
    assistant.CONFIG["auto_start"] = enabled
    persist_config()
    if enabled:
        log_job(f"已开启开机自启：{path}")
    else:
        log_job("已关闭开机自启。")


def integration_action(action: str) -> dict:
    if action == "autostart_on":
        set_autostart(True)
    elif action == "autostart_off":
        set_autostart(False)
    elif action == "desktop_shortcut":
        path = desktop_integration.create_shortcut("desktop")
        log_job(f"已创建桌面快捷方式：{path}")
    elif action == "start_menu_shortcut":
        path = desktop_integration.create_shortcut("start_menu")
        log_job(f"已创建开始菜单快捷方式：{path}")
    elif action == "install_local":
        result = desktop_integration.install_for_current_user()
        log_job(f"本机安装完成：{result['install_dir']}")
        return {"ok": True, "message": "已安装到当前用户目录并创建快捷方式。", "data": result}
    elif action == "open_extension":
        ensure_extension_files()
        desktop_integration.open_in_explorer(extension_dir())
    elif action == "open_install_dir":
        desktop_integration.open_in_explorer(desktop_integration.app_dir())
    else:
        return {"ok": False, "message": "未知集成操作"}

    return {"ok": True, "integration": desktop_integration.integration_status()}


def save_model_routes(routes: dict) -> None:
    allowed = {"enabled", "code", "data", "vision", "document", "writing"}
    current = assistant.CONFIG.setdefault("model_routes", {})
    for key, value in routes.items():
        if key in allowed:
            current[key] = bool(value) if key == "enabled" else str(value).strip()
    persist_config()
    log_job("已保存模型路由设置。")


def save_ai_settings(settings: dict) -> dict:
    current = assistant.CONFIG.setdefault("ai", {})
    if "default_provider" in settings:
        provider = str(settings.get("default_provider") or "auto").strip().lower()
        if provider != "auto" and ai_sites.get_site(provider) is None:
            raise ValueError("未知 AI 平台")
        current["default_provider"] = provider
    if "copy_before_open" in settings:
        current["copy_before_open"] = bool(settings.get("copy_before_open"))
    if "use_extension_fill" in settings:
        current["use_extension_fill"] = bool(settings.get("use_extension_fill"))
    persist_config()
    log_job("已保存 AI 平台设置。")
    return dict(current)


SUPPORTED_LANGUAGES = {"zh-CN", "en-US", "fr-FR", "ja-JP", "ko-KR"}


def save_ui_settings(settings: dict) -> dict:
    current = assistant.CONFIG.setdefault("ui", {})
    language = str(settings.get("language", "")).strip()
    if language:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError("不支持的界面语言")
        current["language"] = language
    theme = str(settings.get("theme", "")).strip()
    if theme:
        current["theme"] = theme
    persist_config()
    return dict(current)


def save_hotkeys(values: dict) -> dict[str, str]:
    normalized = assistant.validate_hotkeys(values if isinstance(values, dict) else {})
    assistant.CONFIG["hotkeys"] = normalized
    persist_config()
    warning = ""
    try:
        assistant.reload_hotkeys()
        log_job("快捷键已更新并立即生效。")
    except Exception as exc:
        warning = f"配置已保存，但当前热键重注册失败，重启 BEAR AI 后生效：{exc}"
        log_job(warning)
    return {"hotkeys": normalized, "warning": warning}


def current_prompt(explicit: str = "") -> str:
    prompt = (explicit or "").strip()
    if prompt:
        return prompt
    with LOCK:
        result = ANALYSIS.get("result") if isinstance(ANALYSIS.get("result"), dict) else {}
        return str(result.get("prompt", "")).strip()


def open_ai_page(payload: dict, login_only: bool = False) -> dict:
    provider = str(payload.get("provider", "auto"))
    prompt = current_prompt(str(payload.get("prompt", "")))
    with LOCK:
        result = dict(ANALYSIS.get("result") or {})
        ai_config = dict(assistant.CONFIG.get("ai", {}))

    choice = ai_sites.resolve_provider(
        provider,
        result,
        str(ai_config.get("default_provider", "auto")),
    )
    if provider == "auto" and not login_only and result.get("route") == "codex":
        codex_choice = ai_sites.get_site("codex")
        if codex_choice:
            choice = codex_choice
    url = choice.get("login_url") if login_only else choice.get("url")
    if not url:
        url = choice["url"]

    fill_requested = bool(payload.get("fill", ai_config.get("use_extension_fill", True)))
    copied = False
    bridge_id = ""

    if prompt and ai_config.get("copy_before_open", True):
        try:
            assistant.pyperclip.copy(prompt)
            copied = True
        except Exception as exc:
            assistant.logger.warning("复制提示词失败: %s", exc)

    if prompt and fill_requested:
        bridge_id = push_bridge_prompt(prompt, choice["provider"])

    webbrowser.open(str(url))
    log_job(f"已打开 AI 平台：{choice['name']}")

    message = f"已打开 {choice['name']}"
    if prompt and bridge_id:
        message += "；若已安装扩展并进入对应网页，会自动填入输入框，不会自动发送。"
    elif prompt and copied:
        message += "；提示词已复制，可手动粘贴。"

    return {
        "ok": True,
        "message": message,
        "provider": choice["provider"],
        "name": choice["name"],
        "url": url,
        "bridge_id": bridge_id,
        "copied": copied,
        "recommendation": choice,
    }


def find_ollama() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Ollama" / "ollama.exe",
    ]
    for path in candidates:
        try:
            if path and path.exists():
                return str(path)
        except OSError:
            continue
    return None


def api_tags(timeout: float = 1.2) -> dict | None:
    try:
        with urllib.request.urlopen(f"{OLLAMA_API}/api/tags", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def installed_models() -> list[str]:
    data = api_tags()
    if not data:
        return []
    models = data.get("models", []) if isinstance(data, dict) else []
    return [str(item.get("name")) for item in models if isinstance(item, dict) and item.get("name")]


def local_chat(message: str) -> dict:
    """Answer simple questions directly with the local Ollama model."""
    question = (message or "").strip()
    if not question:
        raise ValueError("请先输入要询问的内容。")
    question = question[-12000:]

    if not api_tags():
        exe = find_ollama()
        if not exe:
            return {"ok": False, "message": "尚未安装 Ollama，请先点击顶部一键安装。"}
        if not start_ollama_service(exe):
            return {"ok": False, "message": "Ollama 启动超时，请稍后重试或点击一键部署。"}

    model = str(JOB.get("model") or assistant.CONFIG.get("ollama", {}).get("model", "qwen2.5:7b"))
    if model not in installed_models():
        return {"ok": False, "message": f"本地模型 {model} 尚未下载，请先点击一键安装并下载模型。"}

    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是 BEAR AI 的本地优先助手。回答简洁、准确、可直接执行；"
                    "如果问题需要更强模型、联网资料或大型编程 Agent，请明确建议用户使用页面中的云端 AI 或 Codex。"
                ),
            },
            {"role": "user", "content": question},
        ],
        "options": {"temperature": 0.3, "num_predict": 1200},
    }
    request = urllib.request.Request(
        f"{OLLAMA_API}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        data = json.loads(response.read().decode("utf-8"))
    answer = str((data.get("message") or {}).get("content") or data.get("response") or "").strip()
    if not answer:
        return {"ok": False, "message": "模型返回为空，请重试。"}
    return {"ok": True, "answer": answer, "model": model}


def refresh_system_status() -> None:
    exe = find_ollama()
    data = api_tags()
    models = []
    if data:
        models = [
            str(item.get("name"))
            for item in data.get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]

    with LOCK:
        SYS_STATUS["ollama_exe"] = exe
        SYS_STATUS["api_ready"] = bool(data)
        SYS_STATUS["models"] = models
        SYS_STATUS["checked_at"] = time.strftime("%H:%M:%S")


def status_monitor() -> None:
    while not QUIT_EVENT.is_set():
        try:
            refresh_system_status()
        except Exception as exc:
            assistant.logger.warning("状态刷新失败: %s", exc)
        QUIT_EVENT.wait(5)


def start_ollama_service(ollama_exe: str) -> bool:
    if api_tags():
        log_job("Ollama 服务已经运行。")
        return True

    exe_path = Path(ollama_exe)
    app_exe = exe_path.with_name("ollama app.exe")

    try:
        if app_exe.exists():
            log_job("正在启动 Ollama 桌面后台……")
            subprocess.Popen(
                [str(app_exe)],
                creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
                close_fds=True,
            )
        else:
            log_job("正在执行 ollama serve……")
            subprocess.Popen(
                [str(exe_path), "serve"],
                creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
                close_fds=True,
            )
    except Exception as exc:
        log_job(f"启动 Ollama 失败：{exc}")
        return False

    for _ in range(30):
        if QUIT_EVENT.is_set():
            return False
        if api_tags():
            log_job("Ollama 服务已就绪。")
            return True
        time.sleep(1)

    log_job("Ollama 30 秒内未响应，请手动打开 Ollama 后重试。")
    return False


def download_file(url: str, target: Path) -> None:
    log_job("开始从 Ollama 官网下载安装包……")
    request = urllib.request.Request(url, headers={"User-Agent": "BEAR AI/0.2"})
    with urllib.request.urlopen(request, timeout=90) as response:
        total = int(response.headers.get("Content-Length", 0))
        downloaded = 0
        last_percent = -10
        with target.open("wb") as file:
            while True:
                chunk = response.read(1024 * 512)
                if not chunk:
                    break
                file.write(chunk)
                downloaded += len(chunk)
                if total:
                    percent = int(downloaded * 100 / total)
                    if percent >= last_percent + 10:
                        log_job(f"下载进度：{percent}%")
                        last_percent = percent
    log_job("安装包下载完成。")


def install_ollama() -> str | None:
    existing = find_ollama()
    if existing:
        log_job(f"检测到 Ollama：{existing}")
        return existing

    winget = shutil.which("winget")
    if winget:
        log_job("尝试使用 winget 安装……")
        try:
            result = subprocess.run(
                [
                    winget,
                    "install",
                    "--id",
                    "Ollama.Ollama",
                    "-e",
                    "--accept-source-agreements",
                    "--accept-package-agreements",
                    "--disable-interactivity",
                ],
                creationflags=CREATE_NO_WINDOW,
                timeout=600,
            )
            if result.returncode == 0:
                exe = find_ollama()
                if exe:
                    log_job("winget 安装成功。")
                    return exe
            log_job("winget 安装未成功，改用官方安装包。")
        except Exception as exc:
            log_job(f"winget 不可用：{exc}")

    setup_path = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
    try:
        download_file(OLLAMA_SETUP_URL, setup_path)
    except Exception as exc:
        log_job(f"下载失败：{exc}")
        return None

    log_job("正在静默安装；若系统弹出确认窗口，请点击允许。")
    try:
        result = subprocess.run(
            [str(setup_path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
            timeout=900,
        )
        log_job(f"安装程序退出码：{result.returncode}")
    except Exception as exc:
        log_job(f"静默安装异常：{exc}")

    exe = find_ollama()
    if exe:
        return exe

    log_job("静默安装未完成，打开图形安装界面，请手动点击安装。")
    try:
        subprocess.run([str(setup_path)], timeout=900)
    except Exception as exc:
        log_job(f"图形安装失败：{exc}")

    return find_ollama()


def pull_model(ollama_exe: str, model: str) -> bool:
    log_job(f"开始下载模型 {model}，首次下载可能需要数 GB 流量和磁盘空间。")
    process = subprocess.Popen(
        [ollama_exe, "pull", model],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )

    assert process.stdout is not None
    buffer = ""
    last_line = ""
    while True:
        char = process.stdout.read(1)
        if not char:
            break
        if char in "\r\n":
            line = buffer.strip()
            if line and line != last_line:
                log_job(line[-400:])
                last_line = line
            buffer = ""
        else:
            buffer += char

    return_code = process.wait()
    if return_code == 0:
        log_job(f"模型 {model} 下载完成。")
        return True

    log_job(f"模型下载失败，退出码：{return_code}")
    return False


def run_shell_stream(command: str, timeout: int = 1800) -> int:
    """Run a Windows command in the background job and stream output to the UI."""
    env = openclaw_deploy._run_env()
    env["OLLAMA_API_KEY"] = "ollama-local"
    log_job(f"执行：{command}")
    process = subprocess.Popen(
        command,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=CREATE_NO_WINDOW,
    )
    assert process.stdout is not None
    buffer = ""
    last_line = ""
    deadline = time.time() + timeout
    while True:
        if time.time() > deadline:
            process.kill()
            log_job("命令超时，已终止。")
            return 124
        char = process.stdout.read(1)
        if not char:
            break
        if char in "\r\n":
            line = buffer.strip()
            if line and line != last_line:
                log_job(line[-500:])
                last_line = line
            buffer = ""
        else:
            buffer += char
    return process.wait()


def deploy_ollama_blocking(target_model: str) -> bool:
    exe = find_ollama()
    if not exe:
        set_job_status("安装 Ollama")
        exe = install_ollama()
    if not exe:
        set_job_status("安装未完成")
        log_job("请检查网络，或从 https://ollama.com/download 手动安装。")
        return False

    set_job_status("启动 Ollama")
    if not start_ollama_service(exe):
        set_job_status("Ollama 启动失败")
        return False

    if target_model and target_model not in installed_models():
        set_job_status("下载本地模型")
        if not pull_model(exe, target_model):
            set_job_status("模型下载失败")
            return False
    else:
        log_job(f"模型 {target_model} 已存在，跳过下载。")

    refresh_system_status()
    return True


def setup_openclaw_blocking(target_model: str) -> bool:
    set_job_status("检查 Node.js")
    node = openclaw_deploy._which("node.exe") or openclaw_deploy._which("node")
    if not node:
        winget = shutil.which("winget")
        if not winget:
            log_job("未检测到 Node.js，且系统没有 winget；请先安装 Node.js LTS。")
            return False
        log_job("正在通过 winget 安装 Node.js LTS……")
        code = run_shell_stream(
            f'"{winget}" install --id OpenJS.NodeJS.LTS -e '
            "--accept-source-agreements --accept-package-agreements --disable-interactivity",
            timeout=1200,
        )
        os.environ["Path"] = openclaw_deploy.refreshed_path()
        if code != 0:
            log_job("Node.js 自动安装未成功，请在弹出的系统窗口中完成安装后重试。")
            return False

    set_job_status("检查 OpenClaw")
    claw = openclaw_deploy._which("openclaw.cmd") or openclaw_deploy._which("openclaw")
    if not claw:
        log_job("未检测到 OpenClaw，开始通过 npm 安装官方版本……")
        code = run_shell_stream(
            "npm install -g openclaw@latest --allow-scripts=openclaw",
            timeout=1800,
        )
        os.environ["Path"] = openclaw_deploy.refreshed_path()
        if code != 0:
            log_job("OpenClaw 安装失败，请查看上方 npm 错误信息。")
            return False

    model_ref = f"ollama/{target_model}"
    if not all(ch.isalnum() or ch in "._:/-" for ch in model_ref):
        log_job(f"模型名包含不安全字符：{model_ref}")
        return False

    set_job_status("接入本机 Ollama")
    model_code = run_shell_stream(f'openclaw models set "{model_ref}"', timeout=180)
    if model_code != 0:
        log_job(f"OpenClaw 模型设置命令返回 {model_code}；若网关正在运行，可稍后在部署中心重试。")

    health = openclaw_deploy.dashboard_health()
    if not health.get("running"):
        set_job_status("安装并启动网关")
        code = run_shell_stream("openclaw gateway install", timeout=600)
        if code != 0:
            log_job("网关服务安装返回非零状态，尝试以前台后台模式启动网关。")
            try:
                env = openclaw_deploy._run_env()
                env["OLLAMA_API_KEY"] = "ollama-local"
                subprocess.Popen(
                    "openclaw gateway run",
                    shell=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
                    close_fds=True,
                )
            except Exception as exc:
                log_job(f"网关启动失败：{exc}")

    for _ in range(45):
        if QUIT_EVENT.is_set():
            return False
        if openclaw_deploy.dashboard_health().get("running"):
            set_job_status("BEAR AI 已就绪")
            log_job("OpenClaw 网关已启动，控制台地址：http://127.0.0.1:18789/")
            return True
        time.sleep(1)

    set_job_status("网关未响应")
    log_job("网关尚未通过健康检查；可在“龙虾 OpenClaw 部署中心”点击网关状态或诊断。")
    return False


def run_action(action: str, model: str = "") -> None:
    with LOCK:
        if JOB["running"]:
            return
        JOB["running"] = True
        JOB["status"] = "正在执行"

    if model:
        save_model(model)
    target_model = model or JOB["model"]

    def task():
        try:
            if action == "install":
                exe = find_ollama()
                if not exe:
                    set_job_status("安装 Ollama")
                    exe = install_ollama()
                if exe:
                    set_job_status("Ollama 已安装")
                    refresh_system_status()
                else:
                    set_job_status("安装未完成")
                    log_job("请检查网络，或从 https://ollama.com/download 手动安装。")

            elif action in {"deploy", "bear_setup"}:
                ollama_ok = deploy_ollama_blocking(target_model)
                if not ollama_ok:
                    return
                if action == "bear_setup":
                    claw_ok = setup_openclaw_blocking(target_model)
                    if claw_ok:
                        log_job("BEAR AI 一键部署完成。点击顶部“打开 BEAR 控制台”开始使用。")
                else:
                    set_job_status("部署完成")

            elif action == "start":
                exe = find_ollama()
                if not exe:
                    log_job("尚未安装 Ollama，请先执行一键部署。")
                    set_job_status("未安装")
                    return
                set_job_status("启动服务")
                start_ollama_service(exe)
                refresh_system_status()
                set_job_status("服务已启动")

            elif action == "pull":
                exe = find_ollama()
                if not exe:
                    log_job("尚未安装 Ollama。")
                    set_job_status("未安装")
                    return
                if not api_tags():
                    start_ollama_service(exe)
                set_job_status("下载模型")
                if pull_model(exe, target_model):
                    set_job_status("模型下载完成")
                    refresh_system_status()
        finally:
            with LOCK:
                JOB["running"] = False
                JOB["updated_at"] = time.time()

    threading.Thread(target=task, daemon=True).start()


def open_app_window(force: bool = False) -> None:
    global LAST_OPEN_WINDOW
    now = time.time()

    if not force and now - LAST_UI_POLL < 5:
        return
    if now - LAST_OPEN_WINDOW < 2:
        return

    LAST_OPEN_WINDOW = now
    url = APP_URL

    browser_candidates = [
        Path(os.environ.get("ProgramFiles(x86)", ""))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", ""))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]

    for browser in browser_candidates:
        try:
            if browser.exists():
                subprocess.Popen(
                    [
                        str(browser),
                        f"--app={url}",
                        "--window-size=920,780",
                        "--no-first-run",
                    ],
                    creationflags=CREATE_NO_WINDOW,
                    close_fds=True,
                )
                return
        except Exception:
            continue

    webbrowser.open(url)


def analysis_consumer() -> None:
    while not QUIT_EVENT.is_set():
        try:
            event, payload = assistant.EVENT_QUEUE.get(timeout=0.4)
        except queue.Empty:
            continue

        if event == "loading":
            with LOCK:
                ANALYSIS["status"] = "loading"
                ANALYSIS["updated_at"] = time.time()
            open_app_window()

        elif event == "result":
            result = payload if isinstance(payload, dict) else {}
            with LOCK:
                ANALYSIS["seq"] += 1
                ANALYSIS["status"] = "done"
                ANALYSIS["result"] = result
                ANALYSIS["updated_at"] = time.time()
            if result.get("prompt"):
                try:
                    history_store.add(desktop_integration.app_dir(), result)
                except Exception as exc:
                    assistant.logger.warning("保存历史记录失败: %s", exc)
            refresh_system_status()

        elif event == "quit":
            QUIT_EVENT.set()


HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>BEAR AI · 本地智能部署工作台</title>
<style>
:root {
  --blue:#2563eb; --blue-dark:#1d4ed8; --bg:#f6f8fb; --card:#ffffff;
  --text:#0f172a; --muted:#64748b; --line:#e2e8f0; --green:#16a34a; --red:#dc2626;
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text);
  font-family:"Microsoft YaHei UI","PingFang SC",system-ui,sans-serif; }
.header { background:linear-gradient(135deg,#2563eb,#1e40af); color:white; padding:26px 30px 22px; }
.header h1 { margin:0 0 6px; font-size:25px; font-weight:800; }
.header p { margin:0; color:#dbeafe; font-size:13px; }
.container { max-width:980px; margin:22px auto 40px; padding:0 20px; }
.grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:18px 20px;
  box-shadow:0 8px 24px rgba(15,23,42,.05); margin-bottom:16px; }
.card h2 { margin:0 0 14px; font-size:16px; font-weight:800; }
.status-line { display:flex; align-items:center; gap:9px; margin:9px 0; font-size:13px; color:#334155; }
.dot { width:9px; height:9px; border-radius:50%; background:#94a3b8; flex:none; }
.dot.ok { background:var(--green); box-shadow:0 0 0 4px rgba(22,163,74,.12); }
.dot.bad { background:var(--red); box-shadow:0 0 0 4px rgba(220,38,38,.10); }
.muted { color:var(--muted); font-size:12px; line-height:1.7; }
.row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
input[type=text] { border:1px solid #cbd5e1; border-radius:10px; padding:10px 12px; font-size:13px;
  min-width:240px; outline:none; }
input[type=text]:focus { border-color:var(--blue); box-shadow:0 0 0 3px rgba(37,99,235,.12); }
button { border:0; border-radius:11px; padding:10px 15px; font-size:13px; font-weight:800; cursor:pointer;
  transition:.15s; font-family:inherit; }
button:disabled { opacity:.55; cursor:not-allowed; }
.primary { background:var(--blue); color:white; }
.primary:hover:not(:disabled) { background:var(--blue-dark); }
.secondary { background:white; color:#1e293b; border:1px solid #cbd5e1; }
.secondary:hover:not(:disabled) { background:#f1f5f9; }
.actions { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin-top:14px; }
.log { background:#0f172a; color:#dbeafe; border-radius:12px; padding:14px; height:230px; overflow:auto;
  font:11px/1.65 Consolas,monospace; white-space:pre-wrap; }
.kbd { display:inline-block; background:#eef2ff; border:1px solid #c7d2fe; color:#3730a3; border-radius:7px;
  padding:2px 8px; font-weight:800; font-size:12px; margin:2px 4px 2px 0; }
.analysis { border-left:5px solid var(--blue); }
.badge { display:inline-block; background:#eff6ff; color:#1d4ed8; border-radius:999px; padding:4px 10px;
  font-size:12px; font-weight:800; margin:0 8px 8px 0; }
textarea { width:100%; min-height:190px; border:1px solid #cbd5e1; border-radius:12px; padding:13px;
  font:12px/1.7 Consolas,"Microsoft YaHei UI",monospace; resize:vertical; outline:none; }
textarea:focus { border-color:var(--blue); box-shadow:0 0 0 3px rgba(37,99,235,.10); }
.toast { position:fixed; right:24px; bottom:24px; background:#0f172a; color:white; padding:12px 16px;
  border-radius:12px; font-size:13px; opacity:0; transform:translateY(10px); transition:.2s; pointer-events:none; }
.toast.show { opacity:1; transform:translateY(0); }
.spinner { width:18px; height:18px; border:3px solid #bfdbfe; border-top-color:var(--blue);
  border-radius:50%; animation:spin 1s linear infinite; display:inline-block; vertical-align:-4px; margin-right:8px; }
@keyframes spin { to { transform:rotate(360deg); } }
.history-item { border:1px solid var(--line); border-radius:12px; padding:11px 13px; margin:9px 0; background:#fbfdff; }
.history-title { font-weight:800; font-size:13px; color:#0f172a; margin-bottom:4px; }
.history-preview { font-size:12px; color:#64748b; line-height:1.6; max-height:38px; overflow:hidden; }
.history-actions { margin-top:8px; display:flex; gap:8px; }
.mini { padding:6px 10px; font-size:12px; border-radius:8px; }
code { background:#eef2ff; color:#3730a3; padding:2px 6px; border-radius:6px; }
select.provider-select { border:1px solid #cbd5e1; border-radius:10px; padding:10px 12px; font-size:13px;
  background:white; color:#0f172a; outline:none; min-width:170px; font-family:inherit; }
.ai-recommend { background:#eff6ff; border:1px solid #bfdbfe; color:#1e3a8a; border-radius:12px;
  padding:10px 12px; font-size:12px; line-height:1.7; margin:0 0 12px; }
.ai-grid { display:grid; grid-template-columns:repeat(5,1fr); gap:10px; margin-top:12px; }
.ai-tile { border:1px solid var(--line); background:#fbfdff; border-radius:13px; padding:12px 10px; text-align:left; }
.ai-tile b { display:block; font-size:13px; margin-bottom:5px; }
.ai-tile span { display:block; color:var(--muted); font-size:11px; line-height:1.5; min-height:32px; }
.ai-tile .tile-actions { display:flex; gap:6px; margin-top:9px; }
.ai-tile button { padding:6px 8px; font-size:11px; border-radius:8px; flex:1; }
.account-form-grid { display:grid; grid-template-columns:170px 1fr 1fr; gap:9px; margin-bottom:9px; }
.account-form-grid input { min-width:0; width:100%; }
.account-item { border:1px solid var(--line); border-radius:13px; padding:12px 13px; margin:10px 0; background:#fbfdff; }
.account-head { display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }
.account-title { font-weight:850; font-size:13px; }
.account-meta { color:var(--muted); font-size:12px; line-height:1.7; word-break:break-all; }
.account-actions { display:flex; gap:7px; flex-wrap:wrap; margin-top:9px; }
.account-empty { border:1px dashed #cbd5e1; border-radius:12px; padding:16px; color:var(--muted); font-size:12px; text-align:center; }
.compliance-note { margin-top:12px; padding:12px 14px; border:1px solid #dbeafe; background:#eff6ff; color:#1e3a8a; border-radius:12px; font-size:12px; line-height:1.8; }
.compliance-note a { color:#1d4ed8; font-weight:800; text-decoration:underline; margin-left:4px; }
@media (max-width:820px) { .account-form-grid { grid-template-columns:1fr; } }
.hotkey-row { display:grid; grid-template-columns:150px 1fr auto; gap:10px; align-items:center; margin:10px 0; }
.hotkey-key { border:1px solid #c7d2fe; background:#eef2ff; color:#3730a3; border-radius:10px;
  padding:9px 11px; font:800 12px Consolas,monospace; min-height:38px; }
.hotkey-desc { font-size:13px; color:#334155; }
.recording { border-color:#f59e0b !important; background:#fffbeb !important; color:#92400e !important; }
.bear-hero { position:relative; overflow:hidden; border:1px solid #263244; color:#f8fafc;
  background:radial-gradient(circle at 88% 12%, rgba(245,158,11,.34), transparent 31%),
             linear-gradient(135deg,#0b1220 0%,#172033 52%,#3b2508 100%);
  box-shadow:0 18px 42px rgba(15,23,42,.22); }
.bear-hero:after { content:""; position:absolute; right:-70px; bottom:-90px; width:260px; height:260px;
  border:1px solid rgba(96,165,250,.22); border-radius:50%; box-shadow:0 0 0 34px rgba(96,165,250,.05),0 0 0 68px rgba(245,158,11,.05); pointer-events:none; }
.bear-brand { display:flex; align-items:center; gap:13px; margin-bottom:10px; }
.bear-mark { width:46px; height:46px; border-radius:15px; display:grid; place-items:center; font-size:25px;
  background:linear-gradient(135deg,#fbbf24,#d97706); box-shadow:0 10px 24px rgba(245,158,11,.28); }
.bear-word { font-size:25px; line-height:1; font-weight:950; letter-spacing:.6px; }
.bear-sub { color:#cbd5e1; font-size:13px; margin-top:6px; }
.bear-hero h2 { color:white; font-size:20px; margin:12px 0 8px; }
.bear-hero p { color:#dbe4f0; font-size:13px; line-height:1.75; margin:0 0 15px; max-width:760px; }
.bear-big { font-size:15px; padding:13px 22px; border-radius:13px; color:#1f1300;
  background:linear-gradient(135deg,#fde68a,#f59e0b); box-shadow:0 12px 26px rgba(245,158,11,.25); }
.bear-big:hover:not(:disabled) { filter:brightness(1.06); transform:translateY(-1px); }
.bear-hero .secondary { background:rgba(255,255,255,.08); color:#f8fafc; border-color:rgba(255,255,255,.18); }
.bear-hero .secondary:hover:not(:disabled) { background:rgba(255,255,255,.14); }
.bear-checks { display:grid; grid-template-columns:repeat(5,1fr); gap:8px; margin-top:15px; position:relative; z-index:1; }
.bear-chip { border:1px solid rgba(255,255,255,.13); background:rgba(15,23,42,.42); border-radius:11px;
  padding:9px 10px; font-size:12px; color:#cbd5e1; display:flex; gap:7px; align-items:center; min-width:0; }
.bear-chip .dot { width:8px; height:8px; }
.bear-chip.ok { color:#dcfce7; border-color:rgba(34,197,94,.28); }
.bear-chip.bad { color:#fee2e2; border-color:rgba(239,68,68,.28); }
.bear-guide { margin-top:14px; border-top:1px solid rgba(255,255,255,.12); padding-top:12px; position:relative; z-index:1; }
.bear-guide summary { cursor:pointer; font-weight:850; color:#fde68a; font-size:13px; }
.bear-guide ol { margin:12px 0 0; padding-left:22px; color:#dbe4f0; font-size:13px; line-height:1.9; }
.bear-guide code { background:rgba(255,255,255,.12); color:#fde68a; }
.bear-checks { grid-template-columns:repeat(5,1fr); }
.lane-grid { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:0 0 14px; }
.lane { border:1px solid var(--line); border-radius:13px; padding:13px; background:#fbfdff; }
.lane b { display:block; font-size:13px; margin-bottom:7px; }
.lane p { margin:0; color:var(--muted); font-size:12px; line-height:1.7; }
.lane.local { border-color:#bbf7d0; background:#f0fdf4; }
.lane.agent { border-color:#bfdbfe; background:#eff6ff; }
.lane.cloud { border-color:#fde68a; background:#fffbeb; }
.local-answer { white-space:pre-wrap; max-height:320px; overflow:auto; margin-top:12px; }
@media (max-width:980px) { .bear-checks,.lane-grid { grid-template-columns:1fr; } }
@media (max-width:980px) { .ai-grid { grid-template-columns:repeat(2,1fr); } }
@media (max-width:820px) { .grid { grid-template-columns:1fr; } .actions { grid-template-columns:1fr; }
  .hotkey-row { grid-template-columns:1fr; gap:6px; } }

/* ===== BEAR AI Apple-style v1.2.0 ===== */
:root {
  --apple-bg:#f5f5f7;
  --apple-text:#1d1d1f;
  --apple-muted:#6e6e73;
  --apple-blue:#0071e3;
  --apple-blue-hover:#0077ed;
  --apple-green:#30d158;
  --apple-orange:#ff9f0a;
  --apple-red:#ff3b30;
  --apple-line:rgba(0,0,0,.08);
  --apple-glass:rgba(255,255,255,.72);
  --apple-shadow:0 20px 60px rgba(0,0,0,.08);
  --blue:#0071e3;
  --muted:#6e6e73;
  --line:rgba(0,0,0,.08);
}
* { -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility; }
body {
  color:var(--apple-text);
  background:
    radial-gradient(circle at 12% -8%, rgba(0,113,227,.16), transparent 34%),
    radial-gradient(circle at 92% 2%, rgba(255,159,10,.16), transparent 30%),
    radial-gradient(circle at 50% 100%, rgba(94,92,230,.10), transparent 38%),
    var(--apple-bg);
  background-attachment:fixed;
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Segoe UI Variable Display","Segoe UI","PingFang SC","Microsoft YaHei UI",sans-serif;
  letter-spacing:-.01em;
}
.header { padding:34px 4px 18px; background:transparent !important; border:0 !important; box-shadow:none !important; }
.header h1 { color:var(--apple-text) !important; font-size:clamp(30px,4vw,46px); line-height:1.05; letter-spacing:-.045em; font-weight:800; }
.header h1 span { color:var(--apple-blue) !important; }
.header p { color:var(--apple-muted) !important; font-size:15px; margin-top:10px; }
.container { max-width:1240px; }
.card {
  background:var(--apple-glass);
  border:1px solid rgba(255,255,255,.72);
  border-radius:26px;
  box-shadow:var(--apple-shadow), inset 0 1px 0 rgba(255,255,255,.75);
  backdrop-filter:blur(30px) saturate(180%);
  -webkit-backdrop-filter:blur(30px) saturate(180%);
  padding:24px;
  margin:18px 0;
  transition:transform .22s ease, box-shadow .22s ease;
}
.card:hover { box-shadow:0 26px 70px rgba(0,0,0,.11), inset 0 1px 0 rgba(255,255,255,.8); }
.card h2 { font-size:22px; letter-spacing:-.03em; font-weight:800; margin:0 0 14px; }
h3 { letter-spacing:-.02em; }
button, .btn {
  border-radius:999px !important;
  padding:10px 17px !important;
  font-weight:650 !important;
  letter-spacing:-.01em;
  border:1px solid transparent;
  transition:transform .16s ease, background .16s ease, box-shadow .16s ease, opacity .16s;
}
button:hover:not(:disabled) { transform:translateY(-1px); }
button:active:not(:disabled) { transform:scale(.98); }
button.primary, .primary {
  background:linear-gradient(180deg,#0a84ff 0%,#0071e3 100%) !important;
  box-shadow:0 10px 24px rgba(0,113,227,.24);
}
button.primary:hover:not(:disabled) { background:linear-gradient(180deg,#2893ff,#0077ed) !important; }
button.secondary, .secondary {
  background:rgba(255,255,255,.78) !important;
  color:#1d1d1f !important;
  border-color:rgba(0,0,0,.09) !important;
  box-shadow:0 1px 2px rgba(0,0,0,.04);
}
button.secondary:hover:not(:disabled) { background:#fff !important; }
.mini { padding:7px 12px !important; font-size:12px !important; }
input,select,textarea {
  border-radius:15px !important;
  border:1px solid rgba(0,0,0,.10) !important;
  background:rgba(255,255,255,.86) !important;
  transition:box-shadow .16s,border-color .16s,background .16s;
}
input:focus,select:focus,textarea:focus {
  border-color:rgba(0,113,227,.55) !important;
  box-shadow:0 0 0 4px rgba(0,113,227,.13) !important;
  background:#fff !important;
}
.ai-tile,.lane,.account-item,.history-item,.status-box {
  background:rgba(255,255,255,.66) !important;
  border:1px solid rgba(0,0,0,.07) !important;
  border-radius:19px !important;
  transition:transform .18s,box-shadow .18s;
}
.ai-tile:hover,.account-item:hover,.history-item:hover { transform:translateY(-2px); box-shadow:0 14px 30px rgba(0,0,0,.08); }
.ai-grid { gap:12px; }
.badge { border-radius:999px; padding:4px 10px; font-weight:700; }
.bear-hero {
  border-radius:30px !important;
  border:1px solid rgba(255,255,255,.16) !important;
  background:
    radial-gradient(circle at 86% 8%, rgba(10,132,255,.55), transparent 30%),
    radial-gradient(circle at 12% 100%, rgba(255,159,10,.34), transparent 32%),
    linear-gradient(135deg,#0b1020 0%,#1d1d35 52%,#2a1830 100%) !important;
  box-shadow:0 30px 80px rgba(20,20,45,.30) !important;
}
.bear-mark { border-radius:20px !important; }
.bear-big { border-radius:999px !important; }
.bear-chip { border-radius:15px !important; background:rgba(255,255,255,.10) !important; }
.compliance-note {
  border-radius:18px !important;
  background:rgba(0,113,227,.07) !important;
  border-color:rgba(0,113,227,.14) !important;
  color:#243b63 !important;
}
.toast {
  border-radius:999px !important;
  background:rgba(29,29,31,.82) !important;
  backdrop-filter:blur(20px);
  box-shadow:0 16px 40px rgba(0,0,0,.24);
}
#bearLangDock {
  position:fixed; right:20px; bottom:20px; z-index:10000;
  display:flex; align-items:center; gap:8px;
  padding:8px 10px 8px 13px;
  border-radius:999px;
  background:rgba(255,255,255,.72);
  border:1px solid rgba(255,255,255,.8);
  box-shadow:0 16px 42px rgba(0,0,0,.14);
  backdrop-filter:blur(24px) saturate(180%);
  -webkit-backdrop-filter:blur(24px) saturate(180%);
  font-size:12px; font-weight:700; color:#1d1d1f;
}
#bearLangDock select {
  border:0 !important; background:transparent !important; padding:4px 6px !important;
  min-width:104px; font-size:12px; box-shadow:none !important;
}
@media (max-width:720px) {
  .card { border-radius:22px; padding:18px; }
  #bearLangDock { right:12px; bottom:12px; }
}
</style>
</head>
<body>
<div class="header">
  <h1>BEAR AI <span style="font-size:14px;font-weight:700;color:#bfdbfe;">v1.2.0</span></h1>
  <p>一键安装本地模型与 OpenClaw 网关 · 快捷键 AI 副驾 · 多平台浏览器填充 · 数据留在本机</p>
</div>
<div class="container">

  <div class="card bear-hero">
    <div class="bear-brand">
      <div class="bear-mark">🐻</div>
      <div>
        <div class="bear-word">BEAR AI</div>
        <div class="bear-sub">你的本地 AI 部署中心与任务副驾</div>
      </div>
    </div>
    <h2>第一次使用？点下面一个按钮即可自动安装和启动</h2>
    <p>
      自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、
      模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。
      模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。
    </p>
    <div class="row">
      <button id="bearSetupBtn" class="bear-big" onclick="bearSetup()">🚀 一键安装并启动 BEAR AI</button>
      <button class="secondary" onclick="toggleBearGuide()">📖 使用说明</button>
      <button class="secondary" onclick="openclawAction('openclaw_dashboard')">打开 OpenClaw 控制台</button>
      <button class="secondary" onclick="document.getElementById('jobLogBox')?.scrollIntoView({behavior:'smooth'})">查看安装日志</button>
    </div>
    <div class="bear-checks">
      <div id="bearNodeChip" class="bear-chip"><span class="dot"></span><span>Node.js</span></div>
      <div id="bearOllamaChip" class="bear-chip"><span class="dot"></span><span>Ollama</span></div>
      <div id="bearModelChip" class="bear-chip"><span class="dot"></span><span>qwen2.5</span></div>
      <div id="bearClawChip" class="bear-chip"><span class="dot"></span><span>OpenClaw</span></div>
      <div id="bearGatewayChip" class="bear-chip"><span class="dot"></span><span>网关</span></div>
    </div>
    <details id="bearGuide" class="bear-guide">
      <summary>新手使用说明（点击展开/收起）</summary>
      <ol>
        <li>点击顶部 <b>“一键安装并启动 BEAR AI”</b>，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。</li>
        <li>如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 <b>网关状态/诊断</b>，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。</li>
        <li>在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。</li>
        <li>结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。</li>
        <li>浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。</li>
        <li>“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。</li>
        <li>日常使用只需双击桌面的 <b>BEAR AI</b> 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。</li>
      </ol>
    </details>
  </div>

  <div class="card">
    <h2>智能分流：简单任务本地处理，困难任务一键转专业 AI</h2>
    <div class="lane-grid">
      <div class="lane local">
        <b>① 本地 Ollama：免费初筛与快问</b>
        <p>选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。</p>
      </div>
      <div class="lane agent">
        <b>② OpenClaw 龙虾：本机 Agent 与工具网关</b>
        <p>需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。</p>
      </div>
      <div class="lane cloud">
        <b>③ 云端强模型 / Codex：攻克困难任务</b>
        <p>复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。</p>
      </div>
    </div>
    <textarea id="localChatInput" rows="3" placeholder="输入一个简单问题，例如：帮我把这段通知改得更专业；或解释这个报错的大致原因。" style="min-height:86px;"></textarea>
    <div class="row" style="margin-top:11px;">
      <button id="localChatBtn" class="primary" onclick="localChatSend()">本地立即回答</button>
      <button class="secondary" onclick="openAIProvider('codex', false, false)">困难代码转 Codex</button>
      <button class="secondary" onclick="openRecommendedAI(false)">按当前任务推荐 AI</button>
      <button class="secondary" onclick="openclawAction('openclaw_dashboard')">打开龙虾控制台</button>
    </div>
    <div id="localChatAnswer" class="ai-recommend local-answer" style="display:none;"></div>
    <div class="muted" style="margin-top:10px;">
      说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。
    </div>
  </div>

  <div id="analysisCard" class="card analysis" style="display:none;">
    <h2 id="analysisTitle">任务建议</h2>
    <div id="analysisMeta"></div>
    <div id="routeBadgeBox" style="margin-bottom:10px;"></div>
    <div class="ai-recommend" id="aiRecommendBox" style="display:none;"></div>
    <div id="analysisLocalAnswer" class="ai-recommend local-answer" style="display:none;"></div>
    <textarea id="promptText"></textarea>
    <div class="row" style="margin-top:12px;">
      <select id="analysisProvider" class="provider-select"></select>
      <button id="localAnswerBtn" class="primary" onclick="answerAnalysisLocally()">⚡ 本地直接回答</button>
      <button class="secondary" onclick="openCodexAnalysis()">转 Codex</button>
      <button class="primary" onclick="openSelectedAI(false)">复制并打开</button>
      <button class="secondary" onclick="openSelectedAI(true)">扩展填入</button>
      <button class="secondary" onclick="copyPrompt()">仅复制</button>
      <button class="secondary" onclick="document.getElementById('analysisCard').style.display='none'">关闭</button>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h2>运行状态</h2>
      <div class="status-line"><span id="ollamaDot" class="dot"></span><span id="ollamaText">检测中……</span></div>
      <div class="status-line"><span id="apiDot" class="dot"></span><span id="apiText">API 检测中……</span></div>
      <div class="muted" id="modelsText">已安装模型：-</div>
      <div class="muted" id="jobText" style="margin-top:10px;">任务状态：等待操作</div>
    </div>

    <div class="card">
      <h2>本地模型与默认 AI</h2>
      <div class="row">
        <input id="modelInput" type="text" value="qwen2.5:7b" placeholder="例如 qwen2.5:7b" />
        <button class="secondary" onclick="saveModel()">保存模型</button>
      </div>
      <div class="row" style="margin-top:12px;">
        <select id="defaultProvider" class="provider-select"></select>
        <button class="primary" onclick="saveAISettings()">保存 AI 偏好</button>
      </div>
      <label class="row muted" style="margin-top:10px; gap:16px;">
        <span><input id="copyBeforeOpen" type="checkbox" /> 打开网页前复制提示词</span>
        <span><input id="useExtensionFill" type="checkbox" /> 优先交给扩展填充</span>
      </label>
      <div class="muted" style="margin-top:10px;">
        本地判断使用 Ollama；网页 AI 只打开你自己的浏览器会话。工具不保存账号密码、不绕过验证码，也不会自动点击发送。
      </div>
    </div>
  </div>

  <div class="card">
    <h2>一键部署</h2>
    <div class="actions">
      <button id="deployBtn" class="primary" onclick="action('deploy')">一键部署并下载模型</button>
      <button id="installBtn" class="secondary" onclick="action('install')">仅安装 Ollama</button>
      <button id="startBtn" class="secondary" onclick="action('start')">启动 Ollama 服务</button>
      <button id="pullBtn" class="secondary" onclick="action('pull')">下载/更新模型</button>
      <button class="secondary" onclick="openChatGPT()">跳转 GPT</button>
      <button class="secondary" onclick="copyHotkeyHelp()">复制快捷键说明</button>
    </div>
    <div class="muted" style="margin-top:12px;">
      官方安装包会从 ollama.com 下载；模型文件较大，请保持网络畅通。若 winget 源异常，会自动改用官方安装包。
    </div>
  </div>

  <div class="card">
    <h2>AI 平台中心</h2>
    <div class="row">
      <button class="primary" onclick="openRecommendedAI(false)">打开智能推荐平台</button>
      <button class="secondary" onclick="openRecommendedAI(true)">推荐平台并尝试填入</button>
      <span class="muted" id="globalRecommendText">根据任务类型选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi 等平台。</span>
    </div>
    <div id="aiGrid" class="ai-grid"></div>
    <div class="muted" style="margin-top:12px;">
      首次使用请在对应网页手动登录，浏览器会按其自身规则记住登录状态。BEAR AI 不读取、不保存你的账号密码或 Cookie。
    </div>
    <div class="compliance-note">
      <b>隐私与数据保护设计：</b>BEAR AI 采用本地优先架构，控制台、Ollama 与 OpenClaw 默认仅监听 <code>127.0.0.1</code>；账号入口资料使用 Windows DPAPI 按当前用户加密；不保存第三方网站密码、验证码或 Cookie，当前代码也未接入广告/行为分析 SDK。选中文字、提示词和部署日志会按你的操作在本机处理；主动使用云端 AI 时，数据同时适用对应平台隐私政策。
      <br />
      本应用按数据最小化、目的限定、本地处理、访问控制和加密存储等原则设计，以支持中国《个人信息保护法》《数据安全法》《网络安全法》及欧盟 GDPR 等合规目标，并参考 ISO/IEC 27001、OWASP 安全实践；<b>但这不等于已通过 ISO、等保、SOC 2 或 GDPR 认证，也不构成法律意见</b>。企业使用或处理敏感信息前请完成正式安全与法律评估。
      <a href="/privacy" target="_blank" rel="noreferrer">查看完整隐私政策</a>
    </div>
  </div>

  <div class="card">
    <h2>账号入口中心 <span class="badge">不保存密码</span></h2>
    <div class="ai-recommend" style="background:#f0fdf4;border-color:#bbf7d0;color:#166534;">
      这里只保存官方登录入口、账号显示名/邮箱和备注。点击“打开登录页”后，由浏览器密码管理器、Passkey、Windows Hello 或二次验证完成登录；BEAR AI 不代填密码、验证码或 Cookie。
    </div>
    <div class="account-form-grid">
      <select id="accountProvider" class="provider-select" style="min-width:0;"></select>
      <input id="accountName" type="text" placeholder="平台名称，例如 ChatGPT" maxlength="120" />
      <input id="accountLabel" type="text" placeholder="账号显示名/邮箱（可选）" maxlength="200" />
    </div>
    <div class="account-form-grid" style="grid-template-columns:1fr;">
      <input id="accountUrl" type="text" placeholder="官方登录网址，例如 https://chatgpt.com/" maxlength="1000" />
    </div>
    <textarea id="accountNote" rows="2" placeholder="备注（请勿填写密码、验证码、Cookie、Token 或密钥）" style="min-height:62px;"></textarea>
    <div class="row" style="margin-top:10px;">
      <button id="accountSaveBtn" class="primary" onclick="saveAccount()">保存账号入口</button>
      <button class="secondary" onclick="resetAccountForm()">清空表单</button>
      <span class="muted">账号资料使用 Windows DPAPI 按当前电脑用户加密存储。</span>
    </div>
    <div id="accountList" style="margin-top:14px;"></div>
  </div>

  <div class="card">
    <h2>龙虾 OpenClaw 部署中心</h2>
    <div class="grid">
      <div>
        <div class="status-line"><span id="ocNodeDot" class="dot"></span><span id="ocNodeText">Node.js 检测中……</span></div>
        <div class="status-line"><span id="ocNpmDot" class="dot"></span><span id="ocNpmText">npm 检测中……</span></div>
        <div class="status-line"><span id="ocGitDot" class="dot"></span><span id="ocGitText">Git 检测中……</span></div>
        <div class="status-line"><span id="ocDockerDot" class="dot"></span><span id="ocDockerText">Docker 检测中……</span></div>
        <div class="status-line"><span id="ocOllamaDot" class="dot"></span><span id="ocOllamaText">Ollama 检测中……</span></div>
        <div class="status-line"><span id="ocCliDot" class="dot"></span><span id="ocCliText">OpenClaw 检测中……</span></div>
        <div class="status-line"><span id="ocDashboardDot" class="dot"></span><span id="ocDashboardText">控制台检测中……</span></div>
      </div>
      <div>
        <div class="ai-recommend">
          <b>推荐路径：</b>Windows 本机优先使用官方 CLI 安装并运行初始化向导；需要隔离部署时再使用 WSL2 + Docker。
          安装、登录、API Key 和渠道授权都会打开真实终端或网页，由你本人确认，BEAR AI 不代填密码或验证码。
        </div>
        <div class="ai-recommend" style="background:#fff7ed;border-color:#fed7aa;color:#9a3412;">
          <b>如果出现 OpenAI/Codex 地区或网络不可用：</b>不要反复尝试同一个登录入口。可在向导中选择
          <b>Skip for now</b>，或选择 OpenRouter、其他兼容 API、本机 Ollama；没有可用 Key 时先跳过，之后再配置模型。
        </div>
        <div class="row">
          <button class="primary" onclick="connectOllama()">接入本机 Ollama</button>
          <button class="secondary" onclick="openclawAction('openclaw_dashboard')">打开控制台</button>
          <button class="secondary" onclick="openclawAction('openclaw_refresh')">刷新检测</button>
        </div>
      </div>
    </div>

    <div class="actions">
      <button class="secondary" onclick="openclawAction('openclaw_download_hub')">下载 Windows 桌面版</button>
      <button class="secondary" onclick="openclawAction('openclaw_install_cli_only')">仅安装 CLI</button>
      <button class="secondary" onclick="openclawAction('openclaw_onboard')">初始化向导</button>
      <button class="secondary" onclick="openclawAction('openclaw_models')">查看 Ollama 模型</button>
      <button class="secondary" onclick="openclawAction('openclaw_gateway_install')">安装/启动网关</button>
      <button class="secondary" onclick="openclawAction('openclaw_gateway_start')">启动网关</button>
      <button class="secondary" onclick="openclawAction('openclaw_gateway_status')">网关状态</button>
      <button class="secondary" onclick="openclawAction('openclaw_doctor')">诊断修复</button>
      <button class="secondary" onclick="openclawAction('openclaw_update')">更新 OpenClaw</button>
      <button class="secondary" onclick="openclawAction('openclaw_windows_docs')">Windows/WSL 文档</button>
      <button class="secondary" onclick="openclawAction('openclaw_docker_docs')">Docker 文档</button>
      <button class="secondary" onclick="openclawAction('openclaw_state_dir')">打开状态目录</button>
    </div>

    <div class="row" style="margin-top:12px;">
      <button class="secondary mini" onclick="copyDockerCommands()">复制 WSL2 Docker 命令</button>
      <button class="secondary mini" onclick="openclawAction('openclaw_ollama_docs')">Ollama 接入文档</button>
      <button class="secondary mini" onclick="openclawAction('openclaw_github')">官方仓库</button>
      <span class="muted">默认控制台：<code>http://127.0.0.1:18789/</code>；Docker 部署的网关 Token 在部署目录 <code>.env</code> 中。</span>
    </div>
    <textarea id="ocDockerCommands" readonly style="min-height:118px; margin-top:10px;"></textarea>
    <div class="muted" style="margin-top:8px;">
      安全提示：OpenClaw 具备执行命令、读写文件和接入消息渠道的能力。请只安装你信任的插件，不要把 18789 端口直接暴露到公网；Telegram/Discord/WhatsApp 等 Token 不要分享给他人。
    </div>
  </div>

  <div class="card">
    <h2>快捷键自定义</h2>
    <div id="hotkeyEditor"></div>
    <div class="row" style="margin-top:12px;">
      <button class="primary" onclick="saveHotkeys()">保存并立即生效</button>
      <button class="secondary" onclick="resetHotkeys()">恢复默认</button>
      <span class="muted">点击“录制”后按下组合键；至少包含 Ctrl、Alt 或 Win，避免抢占普通按键。</span>
    </div>
    <div class="muted" style="margin-top:12px;">
      程序只在你按下快捷键时读取上下文；命中密码、银行、支付类窗口会自动跳过。
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h2>开机启动与快捷方式</h2>
      <div class="status-line"><span id="autoStartDot" class="dot"></span><span id="autoStartText">检测中……</span></div>
      <div class="status-line"><span id="desktopDot" class="dot"></span><span>桌面快捷方式</span></div>
      <div class="status-line"><span id="startMenuDot" class="dot"></span><span>开始菜单快捷方式</span></div>
      <div class="actions">
        <button id="autoStartOnBtn" class="primary" onclick="integration('autostart_on')">开启开机自启</button>
        <button id="autoStartOffBtn" class="secondary" onclick="integration('autostart_off')">关闭开机自启</button>
        <button class="secondary" onclick="integration('desktop_shortcut')">创建桌面图标</button>
        <button class="secondary" onclick="integration('start_menu_shortcut')">开始菜单图标</button>
        <button class="primary" onclick="integration('install_local')">安装到本机</button>
        <button class="secondary" onclick="integration('open_install_dir')">打开安装目录</button>
      </div>
      <div class="muted" style="margin-top:10px;">开机自启默认关闭，只有你点击开启后才会写入当前用户的启动文件夹。</div>
    </div>

    <div class="card">
      <h2>AI 网页填充扩展</h2>
      <div class="muted">桥接令牌：<code id="bridgeToken">-</code></div>
      <div class="actions">
        <button class="primary" onclick="integration('open_extension')">打开扩展文件夹</button>
        <button class="secondary" onclick="copyExtensionGuide()">复制安装步骤</button>
        <button class="secondary" onclick="copyBridgeToken()">复制令牌</button>
      </div>
      <div class="muted" style="margin-top:10px;">
        在 Edge/Chrome 扩展页开启开发者模式，加载 <b>extension</b> 文件夹。扩展按平台填入输入框，不会自动发送；网页结构变化时可能需要手动粘贴。
      </div>
    </div>
  </div>

  <div class="card">
    <h2>模型路由（可选）</h2>
    <label class="row" style="margin-bottom:10px;">
      <input id="routesEnabled" type="checkbox" />
      <b>按任务类型自动选择已下载的专用模型</b>
    </label>
    <div class="grid">
      <input id="routeCode" type="text" placeholder="代码/报错模型，例如 qwen2.5-coder:7b" />
      <input id="routeData" type="text" placeholder="表格/数据分析模型" />
      <input id="routeVision" type="text" placeholder="截图/OCR 视觉模型，例如 qwen2.5vl:7b" />
      <input id="routeDocument" type="text" placeholder="长文献模型" />
      <input id="routeWriting" type="text" placeholder="写作/文书模型" />
    </div>
    <div class="row" style="margin-top:12px;">
      <button class="primary" onclick="saveRoutes()">保存路由设置</button>
      <span class="muted">只有模型已经通过 Ollama 下载时才会启用；未下载会自动回退到默认模型。</span>
    </div>
  </div>

  <div class="card">
    <h2>历史提示词</h2>
    <div id="historyList" class="muted">暂无历史记录。</div>
    <div class="row" style="margin-top:12px;">
      <button class="secondary" onclick="clearHistory()">清空历史</button>
    </div>
  </div>

  <div id="jobLogBox" class="card">
    <h2>安装与运行日志</h2>
    <div id="logBox" class="log"></div>
  </div>
</div>
<div id="toast" class="toast"></div>

<script>
let renderedSeq = 0;
let lastLogLength = 0;

function toast(text) {
  const el = document.getElementById('toast');
  el.textContent = text;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 1800);
}
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function postAction(name) {
  const model = document.getElementById('modelInput').value.trim();
  const r = await fetch('/api/action', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({action:name, model})
  });
  const data = await r.json();
  if (!data.ok) toast(data.message || '操作未执行');
}
function action(name) { postAction(name); }
async function bearSetup() {
  const guide = document.getElementById('bearGuide');
  if (guide) guide.open = true;
  const logCard = document.getElementById('jobLogBox');
  if (logCard) logCard.scrollIntoView({behavior:'smooth', block:'start'});
  const data = await postJSON({action:'bear_setup'});
  if (data && data.ok === false) toast(data.message || '一键部署未能启动');
  setTimeout(poll, 800);
}
function toggleBearGuide() {
  const guide = document.getElementById('bearGuide');
  if (guide) guide.open = !guide.open;
}
function setBearChip(id, ok, text) {
  const el = document.getElementById(id);
  if (!el) return;
  el.className = 'bear-chip ' + (ok ? 'ok' : 'bad');
  const label = el.querySelectorAll('span')[1];
  if (label && text) label.textContent = text;
}
async function localChatSend() {
  const input = document.getElementById('localChatInput');
  const box = document.getElementById('localChatAnswer');
  const btn = document.getElementById('localChatBtn');
  const message = (input.value || '').trim();
  if (!message) { toast('请先输入问题'); return; }
  btn.disabled = true;
  box.style.display = 'block';
  box.textContent = '正在调用本机 Ollama，请稍候……';
  try {
    const data = await postJSON({action:'local_chat', message});
    if (data.ok) {
      box.textContent = data.answer || '模型没有返回内容。';
    } else {
      box.textContent = data.message || '本地回答失败；可先点击顶部一键安装。';
    }
  } catch (e) {
    box.textContent = '本地服务请求失败，请确认 BEAR AI 与 Ollama 正在运行。';
  } finally {
    btn.disabled = false;
  }
}
async function answerAnalysisLocally(auto = false) {
  const input = document.getElementById('promptText');
  const box = document.getElementById('analysisLocalAnswer');
  const btn = document.getElementById('localAnswerBtn');
  const message = (input.value || '').trim();
  if (!message) return;
  if (btn) btn.disabled = true;
  box.style.display = 'block';
  box.textContent = auto ? '系统已识别为简单任务，正在由本机 Ollama 直接处理……' : '正在调用本机 Ollama……';
  try {
    const data = await postJSON({action:'local_chat', message});
    box.textContent = data.ok ? data.answer : (data.message || '本地回答失败，可转云端 AI。');
  } catch (e) {
    box.textContent = '本地模型暂不可用，可点击“复制并打开”使用云端 AI。';
  } finally {
    if (btn) btn.disabled = false;
  }
}
function openCodexAnalysis() {
  openAIProvider('codex', false, true);
}
let aiSites = [];
let aiRecommendation = null;
let hotkeyDraft = {analyze:'', ocr:'', quit:''};
let recordingAction = '';

async function saveModel() {
  await postAction('save_model');
  toast('模型配置已保存');
}
function openChatGPT() { openAIProvider('chatgpt', false, false); }
function copyHotkeyHelp() {
  const h = hotkeyDraft;
  navigator.clipboard.writeText(`${formatHotkey(h.analyze)} 分析选中内容；${formatHotkey(h.ocr)} 截图OCR；${formatHotkey(h.quit)} 退出。`);
  toast('快捷键说明已复制');
}
async function copyPrompt() {
  const answer = document.getElementById('analysisLocalAnswer');
  const answerVisible = answer && answer.style.display !== 'none' && answer.textContent.trim()
    && !answer.textContent.includes('正在由本机') && !answer.textContent.includes('正在调用');
  const text = answerVisible ? answer.textContent.trim() : document.getElementById('promptText').value;
  await navigator.clipboard.writeText(text);
  toast(answerVisible ? '本地答案已复制' : '提示词已复制');
}
async function postJSON(body) {
  const r = await fetch('/api/action', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(body)
  });
  return await r.json();
}
async function openAIProvider(provider, fill, usePrompt=true) {
  const prompt = usePrompt ? document.getElementById('promptText').value : '';
  const data = await postJSON({action:'open_ai', provider, prompt, fill});
  toast(data.message || (data.ok ? '已打开' : '打开失败'));
  if (!data.ok && data.message) console.warn(data.message);
}
function openSelectedAI(fill) {
  const provider = document.getElementById('analysisProvider').value || 'auto';
  openAIProvider(provider, fill, true);
}
function openRecommendedAI(fill) {
  const provider = (aiRecommendation && aiRecommendation.provider) || 'auto';
  openAIProvider(provider, fill, true);
}
function openAILogin(provider) {
  postJSON({action:'ai_login', provider, prompt:'', fill:false}).then(data => {
    toast(data.ok ? '已打开登录/网页入口' : (data.message || '打开失败'));
  });
}
async function saveAISettings() {
  const settings = {
    default_provider: document.getElementById('defaultProvider').value,
    copy_before_open: document.getElementById('copyBeforeOpen').checked,
    use_extension_fill: document.getElementById('useExtensionFill').checked
  };
  const data = await postJSON({action:'save_ai_settings', ...settings});
  toast(data.ok ? 'AI 偏好已保存' : (data.message || '保存失败'));
}
function formatHotkey(combo) {
  return String(combo || '').split('+').map(x => {
    const map = {ctrl:'Ctrl', alt:'Alt', shift:'Shift', win:'Win', esc:'Esc', space:'Space'};
    return map[x] || (x.length === 1 ? x.toUpperCase() : x);
  }).join(' + ');
}
function hotkeyDescription(action) {
  return {analyze:'分析当前窗口和选中文字', ocr:'截图 OCR 分析', quit:'退出后台助手'}[action] || action;
}
function renderHotkeyEditor(config) {
  const hotkeys = (config && config.hotkeys) || {};
  if (!recordingAction) {
    hotkeyDraft = {
      analyze: hotkeys.analyze || 'ctrl+alt+g',
      ocr: hotkeys.ocr || 'ctrl+alt+o',
      quit: hotkeys.quit || 'ctrl+alt+q'
    };
  }
  const box = document.getElementById('hotkeyEditor');
  box.innerHTML = ['analyze','ocr','quit'].map(action => `
    <div class="hotkey-row">
      <div class="hotkey-desc">${hotkeyDescription(action)}</div>
      <div id="key-${action}" class="hotkey-key ${recordingAction === action ? 'recording' : ''}">
        ${recordingAction === action ? '请按下组合键…' : escapeHtml(formatHotkey(hotkeyDraft[action]))}
      </div>
      <button class="secondary mini" onclick="startRecord('${action}')">${recordingAction === action ? '录制中' : '录制'}</button>
    </div>
  `).join('');
}
function startRecord(action) {
  recordingAction = action;
  renderHotkeyEditor({hotkeys: hotkeyDraft});
  toast('请按下新的组合键，Esc 取消');
}
function eventToHotkey(e) {
  const parts = [];
  if (e.ctrlKey) parts.push('ctrl');
  if (e.altKey) parts.push('alt');
  if (e.shiftKey) parts.push('shift');
  if (e.metaKey) parts.push('win');
  let key = (e.key || '').toLowerCase();
  if (['control','alt','shift','meta'].includes(key)) return '';
  if (key === ' ') key = 'space';
  if (key === 'escape') key = 'esc';
  if (key.length === 1) key = key.toLowerCase();
  parts.push(key);
  return [...new Set(parts)].join('+');
}
document.addEventListener('keydown', async (e) => {
  if (!recordingAction) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.key === 'Escape') {
    recordingAction = '';
    renderHotkeyEditor({hotkeys: hotkeyDraft});
    return;
  }
  const combo = eventToHotkey(e);
  const mainCount = combo.split('+').filter(x => !['ctrl','alt','shift','win'].includes(x)).length;
  if (!combo || mainCount !== 1) return;
  hotkeyDraft[recordingAction] = combo;
  recordingAction = '';
  renderHotkeyEditor({hotkeys: hotkeyDraft});
});
async function saveHotkeys() {
  const data = await postJSON({action:'save_hotkeys', hotkeys: hotkeyDraft});
  if (data.ok) {
    hotkeyDraft = data.hotkeys || hotkeyDraft;
    toast(data.warning || '快捷键已保存并生效');
  } else {
    toast(data.message || '快捷键无效');
    poll();
  }
}
function resetHotkeys() {
  hotkeyDraft = {analyze:'ctrl+alt+g', ocr:'ctrl+alt+o', quit:'ctrl+alt+q'};
  renderHotkeyEditor({hotkeys: hotkeyDraft});
  toast('已恢复默认，点击保存生效');
}
let accountEditingId = '';
let accountListSig = '';
function accountHost(url) {
  try { return new URL(url).host; } catch (e) { return url; }
}
function renderAccountProviderOptions() {
  const sel = document.getElementById('accountProvider');
  if (!sel || sel.dataset.ready === '1') return;
  const options = [{id:'custom', name:'自定义平台'}].concat(aiSites || []);
  sel.innerHTML = options.map(s => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`).join('');
  sel.dataset.ready = '1';
  sel.addEventListener('change', onAccountProviderChange);
}
function onAccountProviderChange() {
  const id = document.getElementById('accountProvider').value;
  if (id === 'custom') return;
  const site = (aiSites || []).find(x => x.id === id);
  if (!site) return;
  document.getElementById('accountName').value = site.name || '';
  document.getElementById('accountUrl').value = site.login_url || site.url || '';
}
function resetAccountForm() {
  accountEditingId = '';
  ['accountName','accountLabel','accountUrl','accountNote'].forEach(id => document.getElementById(id).value = '');
  document.getElementById('accountProvider').value = 'custom';
  document.getElementById('accountSaveBtn').textContent = '保存账号入口';
}
function renderAccounts(accounts) {
  renderAccountProviderOptions();
  window.__accounts = accounts || [];
  const sig = JSON.stringify(window.__accounts);
  if (sig === accountListSig) return;
  accountListSig = sig;
  const box = document.getElementById('accountList');
  if (!box) return;
  if (!window.__accounts.length) {
    box.innerHTML = '<div class="account-empty">还没有账号入口。选择上方平台并保存后，可一键打开官方登录页。</div>';
    return;
  }
  box.innerHTML = window.__accounts.map(a => `
    <div class="account-item">
      <div class="account-head">
        <div>
          <div class="account-title">${escapeHtml(a.display_name || a.provider || '未命名平台')}</div>
          <div class="account-meta">
            ${a.account_label ? escapeHtml(a.account_label) + ' · ' : ''}${escapeHtml(accountHost(a.login_url))}
            ${a.last_used_at ? '<br>最近打开：' + escapeHtml(a.last_used_at) : ''}
          </div>
          ${a.note ? `<div class="account-meta">${escapeHtml(a.note)}</div>` : ''}
        </div>
      </div>
      <div class="account-actions">
        <button class="primary mini" onclick="openAccount('${a.id}')">打开登录页</button>
        ${a.account_label ? `<button class="secondary mini" onclick="copyAccountLabel('${a.id}')">复制账号</button>` : ''}
        <button class="secondary mini" onclick="editAccount('${a.id}')">编辑</button>
        <button class="secondary mini" onclick="deleteAccount('${a.id}')">删除</button>
      </div>
    </div>
  `).join('');
}
async function saveAccount() {
  const payload = {
    id: accountEditingId,
    provider_id: document.getElementById('accountProvider').value,
    provider: document.getElementById('accountName').value.trim(),
    display_name: document.getElementById('accountName').value.trim(),
    account_label: document.getElementById('accountLabel').value.trim(),
    login_url: document.getElementById('accountUrl').value.trim(),
    note: document.getElementById('accountNote').value.trim()
  };
  if (!payload.display_name || !payload.login_url) {
    toast('请填写平台名称和登录网址');
    return;
  }
  const data = await postJSON({action:'account_save', ...payload});
  if (!data.ok) { toast(data.message || '保存失败'); return; }
  accountListSig = '';
  renderAccounts(data.accounts || []);
  resetAccountForm();
  toast('账号入口已加密保存');
}
function editAccount(id) {
  const a = (window.__accounts || []).find(x => x.id === id);
  if (!a) return;
  accountEditingId = id;
  document.getElementById('accountProvider').value = a.provider_id || 'custom';
  document.getElementById('accountName').value = a.display_name || a.provider || '';
  document.getElementById('accountLabel').value = a.account_label || '';
  document.getElementById('accountUrl').value = a.login_url || '';
  document.getElementById('accountNote').value = a.note || '';
  document.getElementById('accountSaveBtn').textContent = '更新账号入口';
  document.getElementById('accountName').scrollIntoView({behavior:'smooth', block:'center'});
}
async function deleteAccount(id) {
  if (!window.confirm('确定删除这个账号入口吗？不会删除浏览器中保存的密码。')) return;
  const data = await postJSON({action:'account_delete', id});
  if (!data.ok) { toast(data.message || '删除失败'); return; }
  if (accountEditingId === id) resetAccountForm();
  accountListSig = '';
  renderAccounts(data.accounts || []);
  toast('账号入口已删除');
}
async function openAccount(id) {
  const data = await postJSON({action:'account_open', id});
  toast(data.message || (data.ok ? '已打开登录页' : '打开失败'));
  setTimeout(poll, 700);
}
async function copyAccountLabel(id) {
  const a = (window.__accounts || []).find(x => x.id === id);
  if (!a || !a.account_label) return;
  await navigator.clipboard.writeText(a.account_label);
  toast('账号已复制；密码请由浏览器自动填充');
}
function renderAISites(state) {
  aiSites = state.ai_sites || aiSites;
  aiRecommendation = state.ai_recommendation || aiRecommendation;
  const defaultProvider = (state.config && state.config.ai && state.config.ai.default_provider) || 'auto';

  const options = [{id:'auto', name:'智能适配（按任务推荐）'}].concat(aiSites);
  for (const id of ['analysisProvider','defaultProvider']) {
    const el = document.getElementById(id);
    if (!el) continue;
    const current = document.activeElement === el ? el.value : (id === 'defaultProvider' ? defaultProvider : (el.value || 'auto'));
    el.innerHTML = options.map(s => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
    el.value = current;
  }

  const grid = document.getElementById('aiGrid');
  if (grid && aiSites.length) {
    grid.innerHTML = aiSites.map(s => `
      <div class="ai-tile">
        <b>${escapeHtml(s.name)}</b>
        <span>${escapeHtml((s.strengths || []).join(' / '))}</span>
        <div class="tile-actions">
          <button class="primary" onclick="openAIProvider('${s.id}', true, false)">打开</button>
          <button class="secondary" onclick="openAILogin('${s.id}')">登录</button>
        </div>
      </div>
    `).join('');
  }

  const rec = aiRecommendation;
  const globalText = document.getElementById('globalRecommendText');
  if (globalText && rec) {
    globalText.textContent = `当前推荐：${rec.name}。${rec.reason || ''}`;
  }
  const box = document.getElementById('aiRecommendBox');
  if (box && rec && rec.provider) {
    const alts = (rec.alternatives || []).map(x => x.name).join('、');
    box.style.display = 'block';
    box.innerHTML = `<b>AI 适配建议：${escapeHtml(rec.name)}</b><br>${escapeHtml(rec.reason || '')}${alts ? `<br>备选：${escapeHtml(alts)}` : ''}`;
  }
}
async function integration(name) {
  const data = await postJSON({action:name});
  toast(data.message || (data.ok ? '操作完成' : '操作未完成'));
  poll();
}
function ocVersion(item, emptyText) {
  if (!item) return emptyText;
  if (item.installed) return item.version || item.path || '已安装';
  return emptyText;
}
function renderOpenClaw(state) {
  const oc = state.openclaw;
  if (!oc) return;
  const fields = [
    ['ocNode', oc.node, '未检测到 Node.js'],
    ['ocNpm', oc.npm, '未检测到 npm'],
    ['ocGit', oc.git, '未检测到 Git'],
    ['ocDocker', oc.docker, '未检测到 Docker（CLI 方式可不装）'],
    ['ocOllama', oc.ollama, '未检测到 Ollama'],
    ['ocCli', oc.openclaw, '未检测到 OpenClaw CLI']
  ];
  fields.forEach(([id, item, empty]) => {
    setDot(id + 'Dot', !!(item && item.installed));
    document.getElementById(id + 'Text').textContent = ocVersion(item, empty);
  });
  const ollama = oc.ollama || {};
  const ollamaModels = (ollama.models || []).join(', ');
  setDot('ocOllamaDot', !!ollama.api_running);
  document.getElementById('ocOllamaText').textContent = ollama.api_running
    ? `Ollama API 运行中；模型：${ollamaModels || '暂无'}${ollama.recommended_model ? `；推荐 ${ollama.recommended_model}` : ''}`
    : (ollama.installed ? `已安装但 API 未运行：${ollama.version || ollama.path || ''}` : '未检测到 Ollama');
  const dashOk = !!(oc.dashboard && oc.dashboard.running);
  setDot('ocDashboardDot', dashOk);
  document.getElementById('ocDashboardText').textContent = dashOk
    ? `控制台/网关正在运行（HTTP ${oc.dashboard.status}）`
    : '控制台未响应：完成安装后运行初始化或安装网关';
  const cmd = document.getElementById('ocDockerCommands');
  if (cmd && document.activeElement !== cmd) cmd.value = oc.docker_commands || '';
}
async function openclawAction(name, extra={}) {
  const data = await postJSON({action:name, ...extra});
  toast(data.message || (data.ok ? '操作已执行' : '操作未完成'));
  if (name === 'openclaw_refresh' && data.openclaw) renderOpenClaw({openclaw:data.openclaw});
  setTimeout(poll, 1600);
}
async function connectOllama() {
  const ok = window.confirm('请先完成或跳过当前 OpenClaw 初始化向导，再继续接入本机 Ollama。\n\n现在打开接入终端吗？');
  if (!ok) return;
  await openclawAction('openclaw_connect_ollama');
}
async function copyDockerCommands() {
  const text = document.getElementById('ocDockerCommands').value;
  await navigator.clipboard.writeText(text);
  toast('WSL2 Docker 命令已复制');
}
async function clearHistory() {
  await postJSON({action:'history_clear'});
  toast('历史记录已清空');
  poll();
}
async function deleteHistory(id) {
  await postJSON({action:'history_delete', id});
  poll();
}
async function copyHistory(id) {
  const item = (window.__history || []).find(x => x.id === id);
  if (!item) return;
  await navigator.clipboard.writeText(item.prompt || '');
  toast('历史提示词已复制');
}
function reuseHistory(id) {
  const item = (window.__history || []).find(x => x.id === id);
  if (!item) return;
  document.getElementById('analysisCard').style.display = 'block';
  document.getElementById('analysisTitle').textContent = item.task_type || '历史提示词';
  document.getElementById('analysisMeta').innerHTML =
    '<span class="badge">' + escapeHtml(item.recommended_model || '通用模型') + '</span>';
  document.getElementById('promptText').value = item.prompt || '';
  renderedSeq = -1;
  window.scrollTo({top:0, behavior:'smooth'});
}
async function saveRoutes() {
  const routes = {
    enabled: document.getElementById('routesEnabled').checked,
    code: document.getElementById('routeCode').value,
    data: document.getElementById('routeData').value,
    vision: document.getElementById('routeVision').value,
    document: document.getElementById('routeDocument').value,
    writing: document.getElementById('routeWriting').value
  };
  const data = await postJSON({action:'save_routes', routes});
  toast(data.ok ? '模型路由已保存' : '保存失败');
}
function copyExtensionGuide() {
  navigator.clipboard.writeText(
    '打开 edge://extensions 或 chrome://extensions → 开启开发者模式 → 加载解压缩的扩展 → 选择 BEAR AI 的 extension 文件夹。'
  );
  toast('扩展安装步骤已复制');
}
function copyBridgeToken() {
  navigator.clipboard.writeText(document.getElementById('bridgeToken').textContent);
  toast('桥接令牌已复制');
}
function setDot(id, ok) {
  const el = document.getElementById(id);
  if (el) el.className = 'dot ' + (ok ? 'ok' : 'bad');
}
function setInputIfNotFocused(id, value) {
  const el = document.getElementById(id);
  if (el && document.activeElement !== el) el.value = value || '';
}
function renderIntegration(state) {
  const info = state.integration || {};
  const bridge = state.bridge || {};
  document.getElementById('bridgeToken').textContent = bridge.token || '-';
  setDot('autoStartDot', !!info.autostart);
  document.getElementById('autoStartText').textContent = info.autostart ? '开机自启已开启' : '开机自启未开启';
  setDot('desktopDot', !!info.desktop_shortcut);
  setDot('startMenuDot', !!info.start_menu_shortcut);
  document.getElementById('autoStartOnBtn').disabled = !!info.autostart;
  document.getElementById('autoStartOffBtn').disabled = !info.autostart;

  const routes = (state.config && state.config.model_routes) || {};
  const enabled = document.getElementById('routesEnabled');
  if (document.activeElement !== enabled) enabled.checked = !!routes.enabled;
  setInputIfNotFocused('routeCode', routes.code);
  setInputIfNotFocused('routeData', routes.data);
  setInputIfNotFocused('routeVision', routes.vision);
  setInputIfNotFocused('routeDocument', routes.document);
  setInputIfNotFocused('routeWriting', routes.writing);

  const ai = (state.config && state.config.ai) || {};
  const copyBefore = document.getElementById('copyBeforeOpen');
  const useFill = document.getElementById('useExtensionFill');
  if (copyBefore && document.activeElement !== copyBefore) copyBefore.checked = ai.copy_before_open !== false;
  if (useFill && document.activeElement !== useFill) useFill.checked = ai.use_extension_fill !== false;
}
function renderHotkeys(state) {
  if (recordingAction) return;
  const hotkeys = (state.config && state.config.hotkeys) || {};
  const sig = JSON.stringify(hotkeys);
  if (window.__hotkeySig === sig) return;
  window.__hotkeySig = sig;
  hotkeyDraft = {
    analyze: hotkeys.analyze || 'ctrl+alt+g',
    ocr: hotkeys.ocr || 'ctrl+alt+o',
    quit: hotkeys.quit || 'ctrl+alt+q'
  };
  renderHotkeyEditor({hotkeys: hotkeyDraft});
}
function historySignature(items) {
  return (items || []).map(x => x.id).join(',');
}
let lastHistorySig = '';
function renderHistory(items) {
  const sig = historySignature(items);
  if (sig === lastHistorySig) return;
  lastHistorySig = sig;
  window.__history = items || [];
  const box = document.getElementById('historyList');
  if (!items || !items.length) {
    box.textContent = '暂无历史记录。';
    return;
  }
  box.innerHTML = items.slice().reverse().map(item => `
    <div class="history-item">
      <div class="history-title">${escapeHtml(item.created_at)} · ${escapeHtml(item.task_type)}</div>
      <div class="history-preview">${escapeHtml(item.prompt)}</div>
      <div class="history-actions">
        <button class="secondary mini" onclick="reuseHistory('${item.id}')">重新编辑</button>
        <button class="secondary mini" onclick="copyHistory('${item.id}')">复制</button>
        <button class="secondary mini" onclick="deleteHistory('${item.id}')">删除</button>
      </div>
    </div>
  `).join('');
}
function renderAnalysis(a) {
  const card = document.getElementById('analysisCard');
  if (!a || a.status === 'idle') return;
  card.style.display = 'block';
  if (a.status === 'loading') {
    document.getElementById('analysisTitle').innerHTML = '<span class="spinner"></span>正在分析当前任务';
    document.getElementById('analysisMeta').innerHTML = '<span class="muted">正在读取窗口上下文并调用本地模型……</span>';
    document.getElementById('promptText').value = '';
    return;
  }
  if (a.status === 'done' && a.result) {
    const r = a.result;
    const routeLabels = {
      local: '⚡ 简单/隐私任务：本机处理，可离线，不耗云端额度',
      codex: '🛠 困难编程/自动化：优先转 Codex',
      cloud: '🌐 复杂任务：推荐专业云端 AI',
      skip: '已按隐私规则跳过',
      unknown: '未确定分流策略'
    };
    document.getElementById('analysisTitle').textContent = r.task_type || '任务建议';
    document.getElementById('analysisMeta').innerHTML =
      '<span class="badge">' + escapeHtml(r.recommended_model || '通用模型') + '</span>' +
      '<div class="muted" style="margin:6px 0 10px;">' + escapeHtml(r.reason || '') + '</div>';
    const badgeBox = document.getElementById('routeBadgeBox');
    if (badgeBox) {
      const route = r.route || 'cloud';
      badgeBox.innerHTML = `<span class="badge" style="${route === 'local' ? 'background:#dcfce7;color:#166534;' : route === 'codex' ? 'background:#ffedd5;color:#9a3412;' : ''}">${escapeHtml(routeLabels[route] || route)}</span>`;
    }
    if (renderedSeq !== a.seq) {
      document.getElementById('promptText').value = r.prompt || '';
      const providerSelect = document.getElementById('analysisProvider');
      if (providerSelect) providerSelect.value = 'auto';
      const answerBox = document.getElementById('analysisLocalAnswer');
      if (answerBox) {
        answerBox.style.display = r.local_answer ? 'block' : 'none';
        answerBox.textContent = r.local_answer || '';
      }
      renderedSeq = a.seq;
      if (r.route === 'local' && r.prompt && !r.local_answer) {
        answerAnalysisLocally(true);
      }
    }
  }
}
function render(state) {
  const s = state.sys, job = state.job, cfg = state.config;
  document.getElementById('modelInput').value = job.model || cfg.ollama.model;
  document.getElementById('ollamaText').textContent = s.ollama_exe ? ('已安装：' + s.ollama_exe) : '未检测到 Ollama';
  document.getElementById('ollamaDot').className = 'dot ' + (s.ollama_exe ? 'ok' : 'bad');
  document.getElementById('apiText').textContent = s.api_ready ? '本地 API 正在运行' : '本地 API 未运行';
  document.getElementById('apiDot').className = 'dot ' + (s.api_ready ? 'ok' : 'bad');
  document.getElementById('modelsText').textContent = '已安装模型：' + ((s.models || []).join(', ') || '暂无');
  document.getElementById('jobText').textContent = '任务状态：' + job.status + (job.running ? '（执行中）' : '');
  ['deployBtn','installBtn','startBtn','pullBtn','bearSetupBtn'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = job.running;
  });

  const oc = state.openclaw || {};
  const modelReady = (s.models || []).some(x => String(x).toLowerCase().includes('qwen2.5'));
  const gatewayReady = !!(oc.dashboard && oc.dashboard.running);
  setBearChip('bearNodeChip', !!(oc.node && oc.node.installed), oc.node && oc.node.installed ? 'Node 就绪' : 'Node 未装');
  setBearChip('bearOllamaChip', !!s.api_ready, s.api_ready ? 'Ollama 运行中' : 'Ollama 未启动');
  setBearChip('bearModelChip', modelReady, modelReady ? 'qwen2.5 已下载' : 'qwen2.5 未下载');
  setBearChip('bearClawChip', !!(oc.openclaw && oc.openclaw.installed), oc.openclaw && oc.openclaw.installed ? 'OpenClaw 已装' : 'OpenClaw 未装');
  setBearChip('bearGatewayChip', gatewayReady, gatewayReady ? '网关运行中' : '网关未启动');

  const logs = job.logs || [];
  if (logs.length !== lastLogLength) {
    const box = document.getElementById('logBox');
    box.textContent = logs.join('\n');
    box.scrollTop = box.scrollHeight;
    lastLogLength = logs.length;
  }
  renderAISites(state);
  renderAccounts(state.accounts || []);
  renderAnalysis(state.analysis);
  renderOpenClaw(state);
  renderIntegration(state);
  renderHotkeys(state);
  renderHistory(state.history || []);
}
async function poll() {
  try {
    const r = await fetch('/api/state');
    render(await r.json());
  } catch(e) {}
}
setInterval(poll, 1500);
poll();

/* ===== BEAR AI i18n: zh-CN / en-US / fr-FR / ja-JP / ko-KR ===== */
(function () {
  const LANGS = [
    {code:'zh-CN', label:'中文'},
    {code:'en-US', label:'English'},
    {code:'fr-FR', label:'Français'},
    {code:'ja-JP', label:'日本語'},
    {code:'ko-KR', label:'한국어'}
  ];
  const DICT = {
  'en-US': {
    'BEAR AI · 本地智能部署工作台':'BEAR AI · Local AI Deployment Workbench',
    '一键安装本地模型与 OpenClaw 网关 · 快捷键 AI 副驾 · 多平台浏览器填充 · 数据留在本机':'One-click local models and OpenClaw gateway · hotkey AI copilot · browser fill · data stays on this PC',
    '你的本地 AI 部署中心与任务副驾':'Your local AI deployment center and task copilot',
    '第一次使用？点下面一个按钮即可自动安装和启动':'First time? Click the button below to install and start automatically.',
    '🚀 一键安装并启动 BEAR AI':'🚀 Install & Start BEAR AI',
    '📖 使用说明':'📖 User Guide',
    '打开 OpenClaw 控制台':'Open OpenClaw Console',
    '查看安装日志':'View Install Logs',
    '网关':'Gateway',
    '新手使用说明（点击展开/收起）':'Beginner Guide (click to expand/collapse)',
    '智能分流：简单任务本地处理，困难任务一键转专业 AI':'Smart routing: simple tasks run locally; hard tasks open specialist AI',
    '① 本地 Ollama：免费初筛与快问':'① Local Ollama: free screening and quick answers',
    '② OpenClaw 龙虾：本机 Agent 与工具网关':'② OpenClaw: local agent and tool gateway',
    '③ 云端强模型 / Codex：攻克困难任务':'③ Cloud models / Codex: solve difficult tasks',
    '本地立即回答':'Answer Locally',
    '困难代码转 Codex':'Send Hard Code to Codex',
    '按当前任务推荐 AI':'Recommend AI for This Task',
    '打开龙虾控制台':'Open OpenClaw Console',
    '任务建议':'Task Suggestion',
    '⚡ 本地直接回答':'⚡ Answer Locally',
    '转 Codex':'Open Codex',
    '复制并打开':'Copy & Open',
    '扩展填入':'Extension Fill',
    '仅复制':'Copy Only',
    '关闭':'Close',
    '运行状态':'Runtime Status',
    '检测中……':'Checking…',
    'API 检测中……':'Checking API…',
    '任务状态：等待操作':'Task: waiting',
    '本地模型与默认 AI':'Local Model & Default AI',
    '保存模型':'Save Model',
    '保存 AI 偏好':'Save AI Preferences',
    '打开网页前复制提示词':'Copy prompt before opening websites',
    '优先交给扩展填充':'Prefer browser extension fill',
    '一键部署':'One-click Deployment',
    '一键部署并下载模型':'Deploy & Download Model',
    '仅安装 Ollama':'Install Ollama Only',
    '启动 Ollama 服务':'Start Ollama Service',
    '下载/更新模型':'Download/Update Model',
    '跳转 GPT':'Open GPT',
    '复制快捷键说明':'Copy Hotkey Guide',
    'AI 平台中心':'AI Platform Center',
    '打开智能推荐平台':'Open Recommended Platform',
    '推荐平台并尝试填入':'Recommend & Try Fill',
    '账号入口中心':'Account Entry Center',
    '不保存密码':'No Password Storage',
    '保存账号入口':'Save Account Entry',
    '清空表单':'Clear Form',
    '编辑':'Edit',
    '删除':'Delete',
    '打开登录页':'Open Login',
    '复制账号':'Copy Account',
    '龙虾 OpenClaw 部署中心':'OpenClaw Deployment Center',
    '接入本机 Ollama':'Connect Local Ollama',
    '打开控制台':'Open Console',
    '刷新检测':'Refresh Checks',
    '下载 Windows 桌面版':'Download Windows App',
    '仅安装 CLI':'Install CLI Only',
    '初始化向导':'Setup Wizard',
    '安装/启动网关':'Install/Start Gateway',
    '启动网关':'Start Gateway',
    '网关状态':'Gateway Status',
    '诊断修复':'Diagnose & Repair',
    '更新 OpenClaw':'Update OpenClaw',
    'Windows/WSL 文档':'Windows/WSL Docs',
    'Docker 文档':'Docker Docs',
    '打开状态目录':'Open State Folder',
    '官方仓库':'Official Repository',
    '快捷键自定义':'Custom Hotkeys',
    '保存并立即生效':'Save & Apply',
    '恢复默认':'Restore Defaults',
    '开机启动与快捷方式':'Startup & Shortcuts',
    '桌面快捷方式':'Desktop Shortcut',
    '开始菜单快捷方式':'Start Menu Shortcut',
    '开启开机自启':'Enable Autostart',
    '关闭开机自启':'Disable Autostart',
    '创建桌面图标':'Create Desktop Icon',
    '开始菜单图标':'Start Menu Icon',
    '安装到本机':'Install for Current User',
    '打开安装目录':'Open Install Folder',
    'AI 网页填充扩展':'AI Web Fill Extension',
    '桥接令牌：':'Bridge token:',
    '打开扩展文件夹':'Open Extension Folder',
    '复制安装步骤':'Copy Setup Steps',
    '复制令牌':'Copy Token',
    '模型路由（可选）':'Model Routing (Optional)',
    '保存路由设置':'Save Routing',
    '历史提示词':'Prompt History',
    '清空历史':'Clear History',
    '安装与运行日志':'Install & Runtime Logs',
    '平台名称，例如 ChatGPT':'Platform name, e.g. ChatGPT',
    '账号显示名/邮箱（可选）':'Display name / email (optional)',
    '备注（请勿填写密码、验证码、Cookie、Token 或密钥）':'Note (do not enter passwords, codes, cookies, tokens or keys)'
  },
  'fr-FR': {
    'BEAR AI · 本地智能部署工作台':'BEAR AI · Atelier de déploiement IA local',
    '一键安装本地模型与 OpenClaw 网关 · 快捷键 AI 副驾 · 多平台浏览器填充 · 数据留在本机':'Installation en un clic des modèles locaux et de la passerelle OpenClaw · assistant par raccourcis · remplissage navigateur · données locales',
    '你的本地 AI 部署中心与任务副驾':'Votre centre de déploiement IA local et copilote de tâches',
    '第一次使用？点下面一个按钮即可自动安装和启动':'Première utilisation ? Cliquez sur le bouton ci-dessous pour installer et démarrer automatiquement.',
    '🚀 一键安装并启动 BEAR AI':'🚀 Installer et démarrer BEAR AI',
    '📖 使用说明':'📖 Guide',
    '打开 OpenClaw 控制台':'Ouvrir la console OpenClaw',
    '查看安装日志':'Voir les journaux',
    '网关':'Passerelle',
    '智能分流：简单任务本地处理，困难任务一键转专业 AI':'Routage intelligent : tâches simples en local, tâches complexes vers une IA spécialisée',
    '本地立即回答':'Répondre localement',
    '困难代码转 Codex':'Code difficile vers Codex',
    '按当前任务推荐 AI':'Recommander une IA',
    '任务建议':'Suggestion de tâche',
    '转 Codex':'Ouvrir Codex',
    '复制并打开':'Copier et ouvrir',
    '扩展填入':'Remplissage extension',
    '仅复制':'Copier uniquement',
    '关闭':'Fermer',
    '运行状态':'État d’exécution',
    '检测中……':'Vérification…',
    '保存模型':'Enregistrer le modèle',
    '保存 AI 偏好':'Enregistrer les préférences IA',
    '一键部署':'Déploiement en un clic',
    '一键部署并下载模型':'Déployer et télécharger le modèle',
    'AI 平台中心':'Centre des plateformes IA',
    '账号入口中心':'Centre des comptes',
    '不保存密码':'Aucun mot de passe enregistré',
    '保存账号入口':'Enregistrer l’entrée',
    '清空表单':'Effacer',
    '编辑':'Modifier',
    '删除':'Supprimer',
    '打开登录页':'Ouvrir la connexion',
    '复制账号':'Copier le compte',
    '龙虾 OpenClaw 部署中心':'Centre de déploiement OpenClaw',
    '打开控制台':'Ouvrir la console',
    '刷新检测':'Actualiser',
    '快捷键自定义':'Raccourcis personnalisés',
    '保存并立即生效':'Enregistrer et appliquer',
    '恢复默认':'Rétablir les valeurs par défaut',
    '开机启动与快捷方式':'Démarrage et raccourcis',
    '桌面快捷方式':'Raccourci bureau',
    '开始菜单快捷方式':'Raccourci menu Démarrer',
    '历史提示词':'Historique des prompts',
    '清空历史':'Effacer l’historique',
    '安装与运行日志':'Journaux d’installation et d’exécution',
    '平台名称，例如 ChatGPT':'Nom de la plateforme, par ex. ChatGPT',
    '账号显示名/邮箱（可选）':'Nom affiché / e-mail (facultatif)'
  },
  'ja-JP': {
    'BEAR AI · 本地智能部署工作台':'BEAR AI · ローカルAI導入ワークベンチ',
    '一键安装本地模型与 OpenClaw 网关 · 快捷键 AI 副驾 · 多平台浏览器填充 · 数据留在本机':'ローカル模型とOpenClawゲートウェイをワンクリック導入 · ショートカットAI · ブラウザ入力支援 · データは端末内',
    '你的本地 AI 部署中心与任务副驾':'あなたのローカルAI導入センター兼タスクコパイロット',
    '第一次使用？点下面一个按钮即可自动安装和启动':'初回利用時は下のボタンを押すだけで自動インストール・起動します。',
    '🚀 一键安装并启动 BEAR AI':'🚀 BEAR AIをインストールして起動',
    '📖 使用说明':'📖 使い方',
    '打开 OpenClaw 控制台':'OpenClawコンソールを開く',
    '查看安装日志':'インストールログを表示',
    '网关':'ゲートウェイ',
    '智能分流：简单任务本地处理，困难任务一键转专业 AI':'スマート振り分け：簡単な処理はローカル、難しい課題は専門AIへ',
    '本地立即回答':'ローカルで回答',
    '困难代码转 Codex':'難しいコードをCodexへ',
    '按当前任务推荐 AI':'このタスクにおすすめのAI',
    '任务建议':'タスク提案',
    '转 Codex':'Codexを開く',
    '复制并打开':'コピーして開く',
    '扩展填入':'拡張機能で入力',
    '仅复制':'コピーのみ',
    '关闭':'閉じる',
    '运行状态':'実行状態',
    '检测中……':'確認中…',
    '保存模型':'モデルを保存',
    '保存 AI 偏好':'AI設定を保存',
    '一键部署':'ワンクリック導入',
    '一键部署并下载模型':'導入してモデルをダウンロード',
    'AI 平台中心':'AIプラットフォーム',
    '账号入口中心':'アカウント入口センター',
    '不保存密码':'パスワード非保存',
    '保存账号入口':'アカウント入口を保存',
    '清空表单':'フォームをクリア',
    '编辑':'編集',
    '删除':'削除',
    '打开登录页':'ログインを開く',
    '复制账号':'アカウントをコピー',
    '龙虾 OpenClaw 部署中心':'OpenClaw導入センター',
    '打开控制台':'コンソールを開く',
    '刷新检测':'再検出',
    '快捷键自定义':'ショートカット設定',
    '保存并立即生效':'保存して適用',
    '恢复默认':'初期値に戻す',
    '开机启动与快捷方式':'自動起動とショートカット',
    '桌面快捷方式':'デスクトップショートカット',
    '开始菜单快捷方式':'スタートメニュー',
    '历史提示词':'プロンプト履歴',
    '清空历史':'履歴を消去',
    '安装与运行日志':'インストール・実行ログ',
    '平台名称，例如 ChatGPT':'プラットフォーム名（例：ChatGPT）',
    '账号显示名/邮箱（可选）':'表示名 / メール（任意）'
  },
  'ko-KR': {
    'BEAR AI · 本地智能部署工作台':'BEAR AI · 로컬 AI 배포 워크벤치',
    '一键安装本地模型与 OpenClaw 网关 · 快捷键 AI 副驾 · 多平台浏览器填充 · 数据留在本机':'로컬 모델과 OpenClaw 게이트웨이 원클릭 설치 · 단축키 AI 도우미 · 브라우저 입력 지원 · 데이터는 PC에 유지',
    '你的本地 AI 部署中心与任务副驾':'나만의 로컬 AI 배포 센터와 작업 부조종사',
    '第一次使用？点下面一个按钮即可自动安装和启动':'처음 사용하시나요? 아래 버튼을 누르면 자동으로 설치되고 시작됩니다.',
    '🚀 一键安装并启动 BEAR AI':'🚀 BEAR AI 설치 및 시작',
    '📖 使用说明':'📖 사용 설명서',
    '打开 OpenClaw 控制台':'OpenClaw 콘솔 열기',
    '查看安装日志':'설치 로그 보기',
    '网关':'게이트웨이',
    '智能分流：简单任务本地处理，困难任务一键转专业 AI':'스마트 라우팅: 쉬운 작업은 로컬에서, 어려운 작업은 전문 AI로',
    '本地立即回答':'로컬 답변',
    '困难代码转 Codex':'어려운 코드 Codex로 전송',
    '按当前任务推荐 AI':'이 작업에 적합한 AI 추천',
    '任务建议':'작업 제안',
    '转 Codex':'Codex 열기',
    '复制并打开':'복사 후 열기',
    '扩展填入':'확장 프로그램 입력',
    '仅复制':'복사만',
    '关闭':'닫기',
    '运行状态':'실행 상태',
    '检测中……':'확인 중…',
    '保存模型':'모델 저장',
    '保存 AI 偏好':'AI 설정 저장',
    '一键部署':'원클릭 배포',
    '一键部署并下载模型':'배포 및 모델 다운로드',
    'AI 平台中心':'AI 플랫폼 센터',
    '账号入口中心':'계정 바로가기 센터',
    '不保存密码':'비밀번호 저장 안 함',
    '保存账号入口':'계정 입구 저장',
    '清空表单':'양식 지우기',
    '编辑':'편집',
    '删除':'삭제',
    '打开登录页':'로그인 페이지 열기',
    '复制账号':'계정 복사',
    '龙虾 OpenClaw 部署中心':'OpenClaw 배포 센터',
    '打开控制台':'콘솔 열기',
    '刷新检测':'다시 검사',
    '快捷键自定义':'단축키 설정',
    '保存并立即生效':'저장 후 적용',
    '恢复默认':'기본값 복원',
    '开机启动与快捷方式':'자동 시작 및 바로가기',
    '桌面快捷方式':'바탕화면 바로가기',
    '开始菜单快捷方式':'시작 메뉴 바로가기',
    '历史提示词':'프롬프트 기록',
    '清空历史':'기록 삭제',
    '安装与运行日志':'설치 및 실행 로그',
    '平台名称，例如 ChatGPT':'플랫폼 이름, 예: ChatGPT',
    '账号显示名/邮箱（可选）':'표시 이름 / 이메일(선택)',
    '备注（请勿填写密码、验证码、Cookie、Token 或密钥）':'메모(비밀번호, 인증코드, 쿠키, 토큰, 키 입력 금지)'
  }};
  const EXTRA_DICT = {
  "en-US": {
    "自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、 模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。 模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。": "Automatically checks/installs Ollama, downloads the qwen2.5 model, installs Node.js and OpenClaw, connects the model, and starts the gateway. Simple questions are answered locally at no token cost; difficult programming tasks can open Codex in one click, and other tasks are routed to the most suitable mainstream AI. The model is about 4.7 GB and needs a stable network on first download. If UAC or a security prompt appears while installing system components, choose Allow.",
    "选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。": "Selected-text analysis, prompt rewriting, classification, summarization, and simple Q&A prefer local qwen2.5. There is no cloud token charge and your content does not leave the computer.",
    "需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。": "When you need local services, tool calls, messaging channels, or automation, open the OpenClaw console and gateway; it can still use local Ollama models.",
    "复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。": "For complex programming, long documents, multimodal tasks, or web research, get recommendations for Codex, Claude, Gemini, DeepSeek, Kimi and similar platforms and open them in one click.",
    "说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。": "Note: BEAR AI does not bypass official account, rate, region, or payment limits. Cloud platforms use your own signed-in session and messages are never sent automatically.",
    "点击顶部 “一键安装并启动 BEAR AI”，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。": "Click “Install & Start BEAR AI” at the top and wait until the log shows that BEAR AI is ready. Already downloaded components and models are skipped automatically.",
    "如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 网关状态/诊断，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。": "If the OpenClaw console asks for a token, click Gateway Status/Diagnostics in the OpenClaw Deployment Center and read the prompt in the local terminal. The token is shown only on your computer.",
    "在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。": "Select text in any application and press your configured hotkey to analyze it. The default hotkeys can be viewed and changed in the Hotkey Customization card.",
    "结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。": "Then choose ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao or another platform. Sign in manually in your browser on first use. BEAR AI does not save passwords, read cookies, bypass CAPTCHAs, or send messages automatically.",
    "浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。": "Browser auto-fill requires the bundled extension. If auto-fill does not run, the prompt has already been copied and can be pasted manually into the web input box.",
    "“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。": "The Account Entry Center stores only the platform URL, display name/email, and notes. After opening the official login page, use your browser password manager or Passkey. BEAR AI does not store passwords or verification codes.",
    "日常使用只需双击桌面的 BEAR AI 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。": "For daily use, double-click the BEAR AI icon. If one-click installation is blocked by network or permissions, expand the OpenClaw card and use the official installer and diagnostics.",
    "未检测到 Ollama": "Ollama not detected",
    "本地 API 未运行": "Local API is not running",
    "暂无": "None",
    "（执行中）": " (running)",
    "Node 未装": "Node missing",
    "Ollama 未启动": "Ollama stopped",
    "qwen2.5 未下载": "qwen2.5 not downloaded",
    "OpenClaw 已装": "OpenClaw installed",
    "OpenClaw 未装": "OpenClaw missing",
    "网关未启动": "Gateway stopped",
    "智能适配（按任务推荐）": "Smart routing (recommended by task)",
    "保存 AI 偏好": "Save AI Preferences",
    "本地模型与默认 AI": "Local Model & Default AI",
    "保存模型": "Save Model"
  },
  "fr-FR": {
    "自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、 模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。 模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。": "Vérifie/installe automatiquement Ollama, télécharge le modèle qwen2.5, installe Node.js et OpenClaw, connecte le modèle et démarre la passerelle. Les questions simples reçoivent une réponse locale sans jetons cloud ; les tâches de programmation complexes peuvent ouvrir Codex en un clic, et les autres tâches sont orientées vers l’IA la plus adaptée. Le modèle pèse environ 4,7 Go ; gardez le réseau actif lors du premier téléchargement. Si une invite UAC ou de sécurité apparaît, choisissez Autoriser.",
    "选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。": "L’analyse de texte sélectionné, la réécriture d’invites, la classification, les résumés et les questions simples utilisent de préférence qwen2.5 en local, sans facturation de jetons cloud ; le contenu reste sur l’ordinateur.",
    "需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。": "Pour les services locaux, appels d’outils, canaux de messages ou automatisations, ouvrez la console et la passerelle OpenClaw ; le modèle peut toujours utiliser Ollama local.",
    "复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。": "Pour la programmation complexe, les documents longs, le multimodal ou la recherche web, obtenez une recommandation vers Codex, Claude, Gemini, DeepSeek, Kimi et d’autres plateformes, puis ouvrez-la en un clic.",
    "说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。": "Remarque : BEAR AI ne contourne pas les limites officielles de compte, de débit, de région ou de paiement. Les plateformes cloud utilisent votre propre session connectée et aucun message n’est envoyé automatiquement.",
    "点击顶部 “一键安装并启动 BEAR AI”，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。": "Cliquez sur « Installer et démarrer BEAR AI » en haut et attendez que le journal indique que BEAR AI est prêt. Les composants et modèles déjà téléchargés sont ignorés.",
    "如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 网关状态/诊断，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。": "Si la console OpenClaw demande un jeton, cliquez sur État/diagnostic de la passerelle dans le centre de déploiement OpenClaw et lisez l’invite dans le terminal local. Le jeton reste uniquement sur votre ordinateur.",
    "在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。": "Sélectionnez du texte dans une application et utilisez le raccourci configuré. Les raccourcis par défaut sont visibles et modifiables dans la carte Personnalisation des raccourcis.",
    "结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。": "Choisissez ensuite ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao ou une autre plateforme. Connectez-vous manuellement au navigateur lors de la première utilisation. BEAR AI n’enregistre pas les mots de passe, ne lit pas les cookies, ne contourne pas les CAPTCHA et n’envoie pas de messages automatiquement.",
    "浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。": "Le remplissage automatique du navigateur nécessite l’extension fournie. S’il ne se lance pas, l’invite a déjà été copiée et peut être collée manuellement.",
    "“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。": "Le centre d’accès aux comptes enregistre uniquement l’URL, le nom/e-mail d’affichage et des notes. Sur la page de connexion officielle, utilisez le gestionnaire de mots de passe du navigateur ou Passkey. BEAR AI ne stocke ni mot de passe ni code de vérification.",
    "日常使用只需双击桌面的 BEAR AI 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。": "Au quotidien, double-cliquez sur l’icône BEAR AI. Si l’installation en un clic est bloquée par le réseau ou les autorisations, utilisez le programme d’installation officiel et les diagnostics dans la carte OpenClaw.",
    "未检测到 Ollama": "Ollama introuvable",
    "本地 API 未运行": "API locale arrêtée",
    "暂无": "Aucun",
    "（执行中）": " (en cours)",
    "Node 未装": "Node absent",
    "Ollama 未启动": "Ollama arrêté",
    "qwen2.5 未下载": "qwen2.5 non téléchargé",
    "OpenClaw 已装": "OpenClaw installé",
    "OpenClaw 未装": "OpenClaw absent",
    "网关未启动": "Passerelle arrêtée",
    "智能适配（按任务推荐）": "Routage intelligent (recommandé selon la tâche)",
    "保存 AI 偏好": "Enregistrer les préférences IA",
    "本地模型与默认 AI": "Modèle local et IA par défaut",
    "保存模型": "Enregistrer le modèle"
  },
  "ja-JP": {
    "自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、 模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。 模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。": "Ollama の確認/インストール、qwen2.5 モデルのダウンロード、Node.js と OpenClaw のインストール、モデル接続、ゲートウェイ起動を自動で行います。簡単な質問はローカルで無料回答し、難しいプログラミング作業はワンクリックで Codex を開けます。その他のタスクは種類に応じて最適な AI へ案内します。モデルは約 4.7GB で、初回ダウンロード中は安定した通信が必要です。システムコンポーネントのインストールで UAC や安全確認が表示されたら「許可」を選択してください。",
    "选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。": "選択テキスト分析、プロンプト改善、分類、要約、簡単な Q&A を優先的にローカルの qwen2.5 で処理します。クラウド Token 料金はかからず、内容はパソコンから外に出ません。",
    "需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。": "ローカルサービス、ツール呼び出し、メッセージ連携、自動化が必要な場合は OpenClaw コンソールとゲートウェイを開きます。モデルは引き続きローカル Ollama を使用できます。",
    "复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。": "複雑なプログラミング、長文資料、マルチモーダル、Web 調査などには Codex、Claude、Gemini、DeepSeek、Kimi などをタスクに合わせて推奨し、ワンクリックで開けます。",
    "说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。": "注意：BEAR AI は公式アカウント、レート、地域、支払いの制限を回避しません。クラウドサービスではご本人のログイン済みセッションを使用し、メッセージを自動送信することはありません。",
    "点击顶部 “一键安装并启动 BEAR AI”，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。": "上部の「BEAR AI をインストールして起動」をクリックし、ログに BEAR AI の準備完了が表示されるまで待ちます。ダウンロード済みのコンポーネントとモデルは自動でスキップされます。",
    "如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 网关状态/诊断，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。": "OpenClaw コンソールでトークンを求められたら、OpenClaw 配置センターの「ゲートウェイ状態/診断」をクリックし、表示されるローカル端末の指示を確認してください。トークンはお使いの PC にのみ表示されます。",
    "在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。": "任意のソフトでテキストを選択し、設定したホットキーを押すと分析できます。既定のホットキーは「ホットキーカスタマイズ」カードで確認・変更できます。",
    "结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。": "結果が表示されたら ChatGPT、Claude、Gemini、DeepSeek、Kimi、Doubao などを選べます。初回はブラウザで手動ログインしてください。BEAR AI はパスワード保存、Cookie 読み取り、CAPTCHA 回避、自動メッセージ送信を行いません。",
    "浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。": "ブラウザ自動入力には同梱の拡張機能が必要です。自動入力されない場合、プロンプトは既にコピーされているので、入力欄へ手動で貼り付けできます。",
    "“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。": "「アカウント入口センター」にはプラットフォーム URL、表示名/メール、メモだけを保存します。公式ログインページを開いた後は、ブラウザのパスワードマネージャーまたは Passkey を使用してください。BEAR AI はパスワードや認証コードを保存しません。",
    "日常使用只需双击桌面的 BEAR AI 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。": "普段はデスクトップの BEAR AI アイコンをダブルクリックするだけです。ワンクリックインストールがネットワークや権限で止まる場合は、OpenClaw カードの公式インストーラーと診断を使ってください。",
    "未检测到 Ollama": "Ollama が見つかりません",
    "本地 API 未运行": "ローカル API は停止中",
    "暂无": "なし",
    "（执行中）": "（実行中）",
    "Node 未装": "Node 未インストール",
    "Ollama 未启动": "Ollama 停止中",
    "qwen2.5 未下载": "qwen2.5 未ダウンロード",
    "OpenClaw 已装": "OpenClaw 導入済み",
    "OpenClaw 未装": "OpenClaw 未インストール",
    "网关未启动": "ゲートウェイ停止中",
    "智能适配（按任务推荐）": "スマートルーティング（タスク別おすすめ）",
    "保存 AI 偏好": "AI 設定を保存",
    "本地模型与默认 AI": "ローカルモデルと既定 AI",
    "保存模型": "モデルを保存"
  },
  "ko-KR": {
    "自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、 模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。 模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。": "Ollama 확인/설치, qwen2.5 모델 다운로드, Node.js 및 OpenClaw 설치, 모델 연결과 게이트웨이 시작을 자동으로 수행합니다. 간단한 질문은 로컬에서 무료로 답하고, 복잡한 프로그래밍 작업은 한 번의 클릭으로 Codex를 열며, 다른 작업은 유형에 맞는 주요 AI로 안내합니다. 모델은 약 4.7GB이며 최초 다운로드 시 안정적인 네트워크가 필요합니다. 시스템 구성 요소 설치 중 UAC 또는 보안 확인이 나타나면 “허용”을 선택하세요.",
    "选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。": "선택 텍스트 분석, 프롬프트 다듬기, 분류, 요약, 간단한 질문은 우선 로컬 qwen2.5로 처리합니다. 클라우드 Token 비용이 없고 내용은 컴퓨터를 떠나지 않습니다.",
    "需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。": "로컬 서비스, 도구 호출, 메시지 채널 또는 자동화가 필요하면 OpenClaw 콘솔과 게이트웨이를 여세요. 모델은 계속 로컬 Ollama를 사용할 수 있습니다.",
    "复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。": "복잡한 프로그래밍, 긴 문서, 멀티모달, 웹 조사 등은 Codex, Claude, Gemini, DeepSeek, Kimi 등을 작업 유형에 따라 추천하고 한 번에 엽니다.",
    "说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。": "참고: BEAR AI는 공식 계정, 요금, 지역 또는 결제 제한을 우회하지 않습니다. 클라우드 플랫폼은 사용자 본인이 로그인한 세션을 사용하며 메시지를 자동으로 보내지 않습니다.",
    "点击顶部 “一键安装并启动 BEAR AI”，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。": "상단의 “BEAR AI 설치 및 시작”을 클릭하고 로그에 BEAR AI 준비 완료가 표시될 때까지 기다리세요. 이미 다운로드된 구성 요소와 모델은 자동으로 건너뜁니다.",
    "如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 网关状态/诊断，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。": "OpenClaw 콘솔에서 토큰을 요구하면 OpenClaw 배포 센터의 게이트웨이 상태/진단을 클릭하고 로컬 터미널의 안내를 확인하세요. 토큰은 사용자 컴퓨터에만 표시됩니다.",
    "在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。": "모든 프로그램에서 텍스트를 선택하고 설정한 단축키를 누르면 분석됩니다. 기본 단축키는 단축키 사용자 정의 카드에서 보고 변경할 수 있습니다.",
    "结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。": "결과가 나타나면 ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao 등을 선택할 수 있습니다. 최초 사용 시 브라우저에서 직접 로그인하세요. BEAR AI는 비밀번호 저장, Cookie 읽기, CAPTCHA 우회 또는 자동 메시지 전송을 하지 않습니다.",
    "浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。": "브라우저 자동 입력에는 함께 제공되는 확장 프로그램이 필요합니다. 자동 입력되지 않으면 프롬프트가 이미 복사되어 있으므로 입력창에 수동으로 붙여넣을 수 있습니다.",
    "“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。": "계정 입구 센터에는 플랫폼 URL, 표시 이름/이메일, 메모만 저장합니다. 공식 로그인 페이지를 연 뒤에는 브라우저 비밀번호 관리자 또는 Passkey를 사용하세요. BEAR AI는 비밀번호나 인증 코드를 저장하지 않습니다.",
    "日常使用只需双击桌面的 BEAR AI 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。": "평소에는 바탕 화면의 BEAR AI 아이콘을 두 번 클릭하세요. 원클릭 설치가 네트워크 또는 권한으로 막히면 OpenClaw 카드의 공식 설치 창과 진단 기능을 사용하세요.",
    "未检测到 Ollama": "Ollama가 감지되지 않음",
    "本地 API 未运行": "로컬 API가 실행 중이 아님",
    "暂无": "없음",
    "（执行中）": " (실행 중)",
    "Node 未装": "Node 미설치",
    "Ollama 未启动": "Ollama 중지됨",
    "qwen2.5 未下载": "qwen2.5 미다운로드",
    "OpenClaw 已装": "OpenClaw 설치됨",
    "OpenClaw 未装": "OpenClaw 미설치",
    "网关未启动": "게이트웨이 중지됨",
    "智能适配（按任务推荐）": "스마트 라우팅(작업별 추천)",
    "保存 AI 偏好": "AI 환경설정 저장",
    "本地模型与默认 AI": "로컬 모델 및 기본 AI",
    "保存模型": "모델 저장"
  }
};
  for (const [code, entries] of Object.entries(EXTRA_DICT)) Object.assign(DICT[code], entries);
  Object.assign(DICT['en-US'], {
    'Node 就绪':'Node ready', 'Ollama 运行中':'Ollama running', 'qwen2.5 已下载':'qwen2.5 downloaded', '网关运行中':'Gateway running', '本地 API 正在运行':'Local API is running', '等待操作':'waiting'
  });
  Object.assign(DICT['fr-FR'], {
    'Node 就绪':'Node prêt', 'Ollama 运行中':'Ollama en cours', 'qwen2.5 已下载':'qwen2.5 téléchargé', '网关运行中':'Passerelle active', '本地 API 正在运行':'API locale en cours', '等待操作':'en attente'
  });
  Object.assign(DICT['ja-JP'], {
    'Node 就绪':'Node 準備完了', 'Ollama 运行中':'Ollama 実行中', 'qwen2.5 已下载':'qwen2.5 DL済み', '网关运行中':'ゲートウェイ実行中', '本地 API 正在运行':'ローカル API 実行中', '等待操作':'待機中'
  });
  Object.assign(DICT['ko-KR'], {
    'Node 就绪':'Node 준비됨', 'Ollama 运行中':'Ollama 실행 중', 'qwen2.5 已下载':'qwen2.5 다운로드됨', '网关运行中':'게이트웨이 실행 중', '本地 API 正在运行':'로컬 API 실행 중', '等待操作':'대기 중'
  });
  const ATTR_MAP = {
    '平台名称，例如 ChatGPT':{en:'Platform name, e.g. ChatGPT',fr:'Nom de la plateforme, ex. ChatGPT',ja:'プラットフォーム名（例：ChatGPT）',ko:'플랫폼 이름, 예: ChatGPT'},
    '账号显示名/邮箱（可选）':{en:'Display name / email (optional)',fr:'Nom / e-mail (facultatif)',ja:'表示名 / メール（任意）',ko:'표시 이름 / 이메일(선택)'},
    '备注（请勿填写密码、验证码、Cookie、Token 或密钥）':{en:'Note (do not enter passwords, codes, cookies, tokens or keys)',fr:'Note (aucun secret)',ja:'メモ（秘密情報は入力しない）',ko:'메모(비밀번호 등 입력 금지)'},
    '输入一个简单问题，例如：帮我把这段通知改得更专业；或解释这个报错的大致原因。':{en:'Ask a simple question, e.g. make this notice more professional or explain this error.',fr:'Posez une question simple, par ex. rendre ce message plus professionnel ou expliquer cette erreur.',ja:'簡単な質問を入力（例：この通知をより丁寧に書き換える、エラーの原因を説明する）。',ko:'간단한 질문을 입력하세요. 예: 이 공지를 더 전문적으로 다듬거나 이 오류의 원인을 설명해 줘.'}
  };
  let lang = localStorage.getItem('bear_lang') || 'zh-CN';
  if (!LANGS.some(x => x.code === lang)) lang = 'zh-CN';
  const originals = new WeakMap();
  const norm = s => (s || '').replace(/\s+/g,' ').trim();
  function dictFor(code) { return DICT[code] || {}; }
  function translateText(raw, node) {
    if (lang === 'zh-CN') return originals.get(node) || raw;
    const original = originals.get(node) || raw;
    const key = norm(original);
    const exact = dictFor(lang)[key];
    if (exact) return exact;
    const short = lang.split('-')[0];
    const prefixes = [
      ['已安装：', {en:'Installed: ',fr:'Installé : ',ja:'インストール先：',ko:'설치됨: '}],
      ['已安装模型：', {en:'Installed models: ',fr:'Modèles installés : ',ja:'インストール済みモデル：',ko:'설치된 모델: '}],
      ['任务状态：', {en:'Task status: ',fr:'Tâche : ',ja:'タスク状態：',ko:'작업 상태: '}]
    ];
    for (const [zh, labels] of prefixes) {
      if (key.startsWith(zh)) return (labels[short] || zh) + key.slice(zh.length);
    }
    return raw;
  }
  function applyNode(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      const parent = node.parentElement;
      if (!parent || parent.closest('#bearLangDock,script,style')) return;
      if (!originals.has(node)) originals.set(node, node.nodeValue);
      const lead = (node.nodeValue.match(/^\s*/) || [''])[0];
      const trail = (node.nodeValue.match(/\s*$/) || [''])[0];
      const translated = translateText(node.nodeValue, node);
      const core = norm(translated);
      node.nodeValue = lead + core + trail;
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      ['placeholder','title','aria-label'].forEach(attr => {
        const value = node.getAttribute && node.getAttribute(attr);
        if (!value) return;
        const key = norm(value);
        if (!node.dataset['orig' + attr]) node.dataset['orig' + attr] = key;
        const original = node.dataset['orig' + attr];
        if (lang === 'zh-CN') { node.setAttribute(attr, original); return; }
        const hit = ATTR_MAP[original] && ATTR_MAP[original][lang.split('-')[0]];
        if (hit) node.setAttribute(attr, hit);
      });
    }
  }
  function applyAll(root) {
    root = root || document.body;
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode(n) {
        const p = n.nodeType === Node.TEXT_NODE ? n.parentElement : n;
        if (!p || p.closest('#bearLangDock,script,style')) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    let n = root.nodeType === Node.TEXT_NODE ? root : walker.nextNode();
    if (root.nodeType === Node.TEXT_NODE) applyNode(root);
    while (n) { applyNode(n); n = walker.nextNode(); }
  }
  let scheduled = false;
  const observer = new MutationObserver(() => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; applyAll(document.body); });
  });
  function setLang(next, persist) {
    lang = next;
    localStorage.setItem('bear_lang', lang);
    document.documentElement.lang = lang;
    applyAll(document.body);
    const sel = document.getElementById('bearLangSelect');
    if (sel && sel.value !== lang) sel.value = lang;
    if (persist) {
      fetch('/api/action', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({action:'save_ui_settings', language:lang})}).catch(()=>{});
    }
  }
  function dock() {
    if (document.getElementById('bearLangDock')) return;
    const el = document.createElement('div');
    el.id = 'bearLangDock';
    el.innerHTML = '<span>🌐</span><select id="bearLangSelect" aria-label="Language"></select>';
    document.body.appendChild(el);
    const sel = el.querySelector('select');
    sel.innerHTML = LANGS.map(x => `<option value="${x.code}">${x.label}</option>`).join('');
    sel.value = lang;
    sel.addEventListener('change', () => setLang(sel.value, true));
  }
  async function syncServerLang() {
    if (localStorage.getItem('bear_lang_manual') === '1') return;
    try {
      const s = await (await fetch('/api/state')).json();
      const server = s.config && s.config.ui && s.config.ui.language;
      if (server && LANGS.some(x => x.code === server)) setLang(server, false);
    } catch(e) {}
  }
  document.addEventListener('change', e => { if (e.target && e.target.id === 'bearLangSelect') localStorage.setItem('bear_lang_manual','1'); });
  document.addEventListener('DOMContentLoaded', () => {
    dock(); setLang(lang, false); syncServerLang();
    observer.observe(document.body, {childList:true, subtree:true, characterData:true, attributes:true});
  });
  if (document.readyState !== 'loading') { dock(); setLang(lang, false); observer.observe(document.body, {childList:true, subtree:true, characterData:true, attributes:true}); syncServerLang(); }
  window.BearI18n = {setLang, langs:LANGS};
})();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        global LAST_UI_POLL
        if self.path.split("?")[0] == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            LAST_UI_POLL = time.time()
            return

        request_path = self.path.split("?")[0]
        if request_path == "/privacy":
            privacy_file = paths.bundle_dir() / "privacy-policy.html"
            try:
                body = privacy_file.read_bytes()
            except OSError:
                body = "<h1>Privacy policy file is missing.</h1>".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if request_path == "/api/state":
            LAST_UI_POLL = time.time()
            with LOCK:
                analysis_result = dict(ANALYSIS.get("result") or {})
                ai_default = str(assistant.CONFIG.get("ai", {}).get("default_provider", "auto"))
                data = {
                    "sys": dict(SYS_STATUS),
                    "ai_sites": ai_sites.public_sites(),
                    "ai_recommendation": ai_sites.recommend_for_result(
                        analysis_result, ai_default
                    ),
                    "job": {
                        "running": JOB["running"],
                        "status": JOB["status"],
                        "model": JOB["model"],
                        "logs": list(JOB["logs"]),
                    },
                    "analysis": {
                        "seq": ANALYSIS["seq"],
                        "status": ANALYSIS["status"],
                        "result": ANALYSIS["result"],
                    },
                    "config": assistant.CONFIG,
                    "integration": desktop_integration.integration_status(),
                    "openclaw": openclaw_deploy.cached_status(),
                    "history": history_store.load(desktop_integration.app_dir()),
                    "accounts": account_store.list_accounts_safe(desktop_integration.app_dir()),
                    "bridge": {
                        "enabled": bool(assistant.CONFIG.get("bridge", {}).get("enabled", True)),
                        "token": str(assistant.CONFIG.get("bridge", {}).get("token", "")),
                    },
                }
            self.send_json(data)
            return

        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/bridge/pending":
            query = urllib.parse.parse_qs(parsed.query)
            token = query.get("token", [""])[0]
            self.send_json(bridge_pending(token))
            return

        if parsed.path == "/api/bridge/ack":
            query = urllib.parse.parse_qs(parsed.query)
            token = query.get("token", [""])[0]
            prompt_id = query.get("id", [""])[0]
            self.send_json({"ok": bridge_ack(token, prompt_id)})
            return

        self.send_json({"ok": False, "message": "Not found"}, 404)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self) -> None:
        if self.path.split("?")[0] != "/api/action":
            self.send_json({"ok": False, "message": "Not found"}, 404)
            return

        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            payload = {}

        action = str(payload.get("action", ""))
        model = str(payload.get("model", ""))

        if action == "local_chat":
            try:
                result = local_chat(str(payload.get("message", "")))
                self.send_json(result)
            except Exception as exc:
                assistant.logger.exception("本地对话失败")
                self.send_json({"ok": False, "message": f"本地模型调用失败：{exc}"}, 500)
            return

        if action == "save_model":
            save_model(model)
            self.send_json({"ok": True})
            return

        if action == "save_routes":
            routes = payload.get("routes", {})
            save_model_routes(routes if isinstance(routes, dict) else {})
            self.send_json({"ok": True})
            return

        if action == "save_ai_settings":
            try:
                settings = save_ai_settings(payload if isinstance(payload, dict) else {})
                self.send_json({"ok": True, "ai": settings})
            except Exception as exc:
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action == "save_ui_settings":
            try:
                ui = save_ui_settings(payload if isinstance(payload, dict) else {})
                self.send_json({"ok": True, "ui": ui})
            except Exception as exc:
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action == "save_hotkeys":
            try:
                result = save_hotkeys(payload.get("hotkeys", {}))
                self.send_json({"ok": True, **result})
            except Exception as exc:
                assistant.logger.warning("保存快捷键失败: %s", exc)
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action in {"open_ai", "ai_login"}:
            try:
                result = open_ai_page(payload, login_only=(action == "ai_login"))
                self.send_json(result)
            except Exception as exc:
                assistant.logger.exception("打开 AI 平台失败")
                self.send_json({"ok": False, "message": str(exc)}, 500)
            return

        if action in {
            "autostart_on",
            "autostart_off",
            "desktop_shortcut",
            "start_menu_shortcut",
            "install_local",
            "open_extension",
            "open_install_dir",
        }:
            try:
                result = integration_action(action)
                self.send_json(result)
            except Exception as exc:
                assistant.logger.exception("本机集成操作失败")
                self.send_json({"ok": False, "message": str(exc)}, 500)
            return

        if action == "openclaw_refresh":
            try:
                self.send_json({"ok": True, "openclaw": openclaw_deploy.cached_status(force=True)})
            except Exception as exc:
                assistant.logger.exception("刷新 OpenClaw 状态失败")
                self.send_json({"ok": False, "message": str(exc)}, 500)
            return

        if action.startswith("openclaw_"):
            try:
                result = openclaw_deploy.action(action, payload)
                self.send_json(result)
            except Exception as exc:
                assistant.logger.exception("OpenClaw 操作失败")
                self.send_json({"ok": False, "message": str(exc)}, 500)
            return

        if action == "history_clear":
            history_store.clear(desktop_integration.app_dir())
            self.send_json({"ok": True})
            return

        if action == "history_delete":
            item_id = str(payload.get("id", ""))
            history_store.delete(desktop_integration.app_dir(), item_id)
            self.send_json({"ok": True})
            return

        if action == "account_save":
            try:
                accounts = account_store.upsert_account(desktop_integration.app_dir(), payload)
                self.send_json({"ok": True, "accounts": accounts})
            except Exception as exc:
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action == "account_delete":
            try:
                accounts = account_store.delete_account(
                    desktop_integration.app_dir(), str(payload.get("id", ""))
                )
                self.send_json({"ok": True, "accounts": accounts})
            except Exception as exc:
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action == "account_open":
            account_id = str(payload.get("id", ""))
            try:
                accounts = account_store.load_accounts(desktop_integration.app_dir())
                account = next((item for item in accounts if item.get("id") == account_id), None)
                if not account:
                    self.send_json({"ok": False, "message": "账号入口不存在。"}, 404)
                    return
                account_store.mark_used(desktop_integration.app_dir(), account_id)
                webbrowser.open(str(account["login_url"]))
                self.send_json({"ok": True, "message": f"已打开 {account.get('display_name')} 官方登录页。"})
            except Exception as exc:
                self.send_json({"ok": False, "message": str(exc)}, 400)
            return

        if action == "bridge_push":
            prompt = str(payload.get("prompt", ""))
            provider = str(payload.get("provider", ""))
            prompt_id = push_bridge_prompt(prompt, provider)
            self.send_json({"ok": bool(prompt_id), "id": prompt_id})
            return

        if action not in {"deploy", "install", "start", "pull", "bear_setup"}:
            self.send_json({"ok": False, "message": "未知操作"}, 400)
            return

        with LOCK:
            running = JOB["running"]
        if running:
            self.send_json({"ok": False, "message": "已有任务执行中"})
            return

        run_action(action, model)
        self.send_json({"ok": True})


def main() -> None:
    assistant.ensure_single_instance(APP_URL)
    ensure_bridge_token()
    ensure_extension_files()
    save_model(str(assistant.CONFIG.get("ollama", {}).get("model", "qwen2.5:7b")))

    if assistant.CONFIG.get("auto_start", False):
        try:
            desktop_integration.set_autostart(True)
        except Exception as exc:
            assistant.logger.warning("同步开机自启快捷方式失败: %s", exc)

    refresh_system_status()

    threading.Thread(target=status_monitor, daemon=True).start()
    threading.Thread(target=analysis_consumer, daemon=True).start()

    try:
        assistant.register_hotkeys()
    except Exception as exc:
        assistant.logger.warning("快捷键注册失败: %s", exc)

    threading.Thread(target=assistant.run_tray, daemon=True).start()

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", APP_PORT), Handler)
    except OSError:
        webbrowser.open(APP_URL)
        return

    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log_job("BEAR AI 已启动。")

    if os.environ.get("TASKPILOT_NO_BROWSER") != "1":
        threading.Timer(0.8, lambda: open_app_window(force=True)).start()

    while not QUIT_EVENT.wait(0.3):
        pass

    try:
        httpd.shutdown()
    except Exception:
        pass


if __name__ == "__main__":
    main()
