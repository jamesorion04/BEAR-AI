from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import keyboard
import psutil
import pyperclip
import win32gui
import win32process
from PIL import Image, ImageDraw
import pystray

import paths

try:
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
except Exception:  # 打包环境或精简 Python 可能没有完整 Tcl/Tk
    tk = None
    ttk = None
    ScrolledText = None


APP_NAME = "TaskPilot"  # 保留内部数据/互斥锁名称以兼容旧版本配置
APP_DISPLAY_NAME = "BEAR AI"
APP_TITLE = "BEAR AI · 本地智能副驾"
EVENT_QUEUE: "queue.Queue[tuple[str, object]]" = queue.Queue()
TRAY_ICON: pystray.Icon | None = None
HOTKEY_REMOVERS: list[object] = []


def app_dir() -> Path:
    return paths.data_dir()


BASE_DIR = app_dir()
CONFIG_PATH = BASE_DIR / "config.json"
LOG_PATH = BASE_DIR / "taskpilot.log"

DEFAULT_CONFIG = {
    "ollama": {
        "enabled": True,
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b",
        "timeout_seconds": 60,
    },
    "hotkeys": {
        "analyze": "ctrl+alt+g",
        "ocr": "ctrl+alt+o",
        "quit": "ctrl+alt+q",
    },
    "chatgpt_url": "https://chatgpt.com/",
    "capture_selection": True,
    "restore_clipboard": False,
    "max_context_chars": 6000,
    "privacy": {
        "blocked_keywords": [
            "password",
            "passwd",
            "密码",
            "1password",
            "bitwarden",
            "keepass",
            "网银",
            "银行",
            "支付宝",
            "微信支付",
        ]
    },
    "ui": {
        "open_browser_after_copy": True,
        "language": "zh-CN",
        "theme": "apple-light",
    },
    "auto_start": False,
    "bridge": {
        "enabled": True,
        "token": "",
    },
    "model_routes": {
        "enabled": False,
        "code": "",
        "data": "",
        "vision": "",
        "document": "",
        "writing": "",
    },
    "ai": {
        "default_provider": "auto",
        "copy_before_open": True,
        "use_extension_fill": True,
    },
}


def deep_merge(default: dict, override: dict) -> dict:
    result = dict(default)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(
            json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return DEFAULT_CONFIG.copy()

    try:
        user_config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return deep_merge(DEFAULT_CONFIG, user_config)
    except Exception:
        # 配置损坏时不影响启动，使用默认配置。
        return DEFAULT_CONFIG.copy()


CONFIG = load_config()

logger = logging.getLogger(APP_NAME)
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = RotatingFileHandler(
        LOG_PATH, maxBytes=512_000, backupCount=2, encoding="utf-8"
    )
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)


_SINGLE_INSTANCE_HANDLE = None


def ensure_single_instance(focus_url: str = "") -> None:
    global _SINGLE_INSTANCE_HANDLE
    if os.name != "nt" or _SINGLE_INSTANCE_HANDLE is not None:
        return

    kernel32 = ctypes.windll.kernel32
    mutex_name = "Global\\TaskPilot_SingleInstance_v1"
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if kernel32.GetLastError() == 183:
        if focus_url:
            try:
                webbrowser.open(focus_url)
            except Exception:
                pass
        sys.exit(0)
    _SINGLE_INSTANCE_HANDLE = handle


def truncate(text: str, limit: int | None = None) -> str:
    limit = limit or int(CONFIG.get("max_context_chars", 6000))
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "\n……（内容过长，已截断）"


def is_blocked(title: str, process_name: str) -> bool:
    blob = f"{title} {process_name}".lower()
    keywords = CONFIG.get("privacy", {}).get("blocked_keywords", [])
    return any(str(word).lower() in blob for word in keywords)


def get_foreground_context() -> dict[str, str]:
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd).strip()

    process_name = "unknown"
    pid = 0
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        process_name = psutil.Process(pid).name()
    except Exception as exc:
        logger.warning("读取进程信息失败: %s", exc)

    return {
        "window_title": title or "未获取到窗口标题",
        "process_name": process_name,
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def capture_selected_text() -> str:
    if not CONFIG.get("capture_selection", True):
        return ""

    old_clipboard = ""
    try:
        old_clipboard = pyperclip.paste()
    except Exception:
        pass

    try:
        # 很多软件只响应真实的 Ctrl+C 复制动作。
        keyboard.send("ctrl+c")
        time.sleep(0.18)
        text = pyperclip.paste() or ""

        if CONFIG.get("restore_clipboard", False) and old_clipboard:
            try:
                pyperclip.copy(old_clipboard)
            except Exception:
                pass

        return truncate(text)
    except Exception as exc:
        logger.warning("读取选中文本失败: %s", exc)
        return ""


_OCR_ENGINE = None


def capture_screen_ocr() -> str:
    try:
        import numpy as np
        from PIL import ImageGrab
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:
        raise RuntimeError(
            "OCR 组件未安装。请运行“安装OCR组件.bat”，或改用 Ctrl+Alt+G 读取选中文字。"
        ) from exc

    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = RapidOCR()

    image = ImageGrab.grab(all_screens=True)
    result, _ = _OCR_ENGINE(np.array(image))
    if not result:
        return ""

    lines = []
    for item in result:
        if isinstance(item, (list, tuple)) and len(item) >= 2 and item[1]:
            lines.append(str(item[1]))
    return truncate("\n".join(lines))


def collect_context(use_ocr: bool = False) -> dict[str, str]:
    context = get_foreground_context()

    if is_blocked(context["window_title"], context["process_name"]):
        context["blocked"] = "true"
        context["selected_text"] = ""
        return context

    context["blocked"] = "false"
    if use_ocr:
        context["ocr_text"] = capture_screen_ocr()
        context["selected_text"] = ""
    else:
        context["selected_text"] = capture_selected_text()
        context["ocr_text"] = ""

    return context


def context_to_text(context: dict[str, str]) -> str:
    parts = [
        f"当前窗口：{context.get('window_title', '')}",
        f"进程：{context.get('process_name', '')}",
        f"时间：{context.get('captured_at', '')}",
    ]
    selected = context.get("selected_text", "")
    ocr_text = context.get("ocr_text", "")

    if selected:
        parts.append("用户选中的文本/报错：\n" + selected)
    if ocr_text:
        parts.append("屏幕 OCR 文本：\n" + ocr_text)
    if not selected and not ocr_text:
        parts.append("未获取到选中文字或屏幕文字，只能依据窗口名和软件类型判断。")

    return truncate("\n\n".join(parts), 7000)


def local_analyze(context: dict[str, str], error_note: str = "") -> dict[str, object]:
    title = context.get("window_title", "")
    process_name = context.get("process_name", "")
    selected = context.get("selected_text", "") or context.get("ocr_text", "")
    blob = f"{title} {process_name} {selected}".lower()

    def result(
        task_type: str,
        model: str,
        reason: str,
        prompt: str,
        confidence: float = 0.55,
    ) -> dict[str, object]:
        if error_note:
            reason = f"{reason} {error_note}"
        route_result = {
            "task_type": task_type,
            "recommended_model": model,
            "confidence": confidence,
            "reason": reason,
            "prompt": prompt.strip(),
        }
        route = classify_task_route(route_result, context)
        route_result.update(
            {
                "difficulty": "simple" if route == "local" else "hard",
                "route": route,
                "local_answer": "",
            }
        )
        return route_result

    common_context = context_to_text(context)

    if any(word in blob for word in ["traceback", "exception", "error", "报错", "bug", "崩溃", "无法运行", "failed"]):
        prompt = f"""我正在排查一个程序错误。请按“根因判断 → 最小修复方案 → 可直接复制的代码/命令 → 验证方法”的顺序回答。

如果信息不足，请明确告诉我还需要补充哪一段日志、环境版本或复现步骤。不要只给泛泛建议。

【当前上下文】
{common_context}
"""
        return result(
            "代码报错/调试",
            "代码能力强的推理模型（如 GPT 代码/推理模式）",
            "检测到报错、异常或调试相关关键词。",
            prompt,
            0.78,
        )

    if any(word in blob for word in ["pycharm", "idea64", "code.exe", "cursor", "devenv", "visual studio", "vscode", "python", "java", "javascript", "typescript", "github", "git"]):
        prompt = f"""我正在进行软件开发。请先判断我的目标和现有代码结构，再给出：
1. 推荐实现方案与取舍；
2. 可直接复制的最小代码修改；
3. 需要运行的测试或验证命令；
4. 可能的边界情况。

【当前上下文】
{common_context}
"""
        return result(
            "代码开发",
            "代码模型或强推理模型；大型重构建议使用长上下文模型",
            "当前窗口属于 IDE、终端或代码托管工具。",
            prompt,
            0.72,
        )

    if any(word in blob for word in [".xlsx", ".csv", "excel", "wps.exe", "et.exe", "数据透视", "vlookup", "公式"]):
        prompt = f"""我正在处理表格/数据任务。请根据我的目标给出可直接操作的步骤；如果适合公式，请给 Excel/WPS 公式；如果数据量较大或需要重复处理，请给 Python/pandas 代码，并说明如何验证结果。

【当前上下文】
{common_context}
"""
        return result(
            "表格/数据分析",
            "数据分析模型或带代码执行能力的模型",
            "检测到表格软件、表格文件或数据处理关键词。",
            prompt,
            0.7,
        )

    if any(word in blob for word in ["powerpnt", "wpp.exe", ".pptx", "幻灯片", "ppt"]):
        prompt = f"""我正在准备 PPT。请帮我把当前内容整理成清晰的汇报结构，输出：页面标题、每页核心观点、建议图表/视觉形式、可直接放到页面上的精简文案。风格要求专业、简洁、重点突出。

【当前上下文】
{common_context}
"""
        return result(
            "PPT/演示文稿",
            "通用强模型；需要视觉排版时可配合多模态/设计工具",
            "检测到演示文稿软件或 PPT 相关内容。",
            prompt,
            0.68,
        )

    if any(word in blob for word in ["winword", "wps.exe", ".docx", "论文", "简历", "报告", "文书", "作文"]):
        prompt = f"""我正在处理文档写作任务。请先判断文档类型和目标读者，然后帮我优化结构、逻辑和表达。要求语言自然、专业、避免明显 AI 套话；如需要修改，请给出可直接替换的文本，并说明主要改动原因。

【当前上下文】
{common_context}
"""
        return result(
            "文档写作/润色",
            "长上下文写作模型",
            "检测到文档软件或写作类关键词。",
            prompt,
            0.67,
        )

    if any(word in blob for word in ["photoshop", "illustrator", "figma", "canva", "设计", "海报", "头像", "图片"]):
        prompt = f"""我正在处理图片/设计任务。请帮我明确设计目标、画面结构、配色、字体和可用于 AI 绘图工具的提示词。如果是修图，请给出具体调整步骤和参数方向。

【当前上下文】
{common_context}
"""
        return result(
            "图像/视觉设计",
            "多模态视觉模型 + 图像生成/编辑工具",
            "检测到设计软件或图像相关关键词。",
            prompt,
            0.64,
        )

    if any(word in blob for word in ["premiere", "剪映", "capcut", "davinci", "after effects", "视频", "剪辑"]):
        prompt = f"""我正在处理视频创作任务。请给出剪辑结构、镜头顺序、字幕/配音/配乐建议，以及可直接使用的标题、口播稿或 AI 视频生成提示词。

【当前上下文】
{common_context}
"""
        return result(
            "视频创作/剪辑",
            "长文本创作模型；需要画面生成时配合视频生成模型",
            "检测到视频剪辑软件或视频相关关键词。",
            prompt,
            0.64,
        )

    if any(word in blob for word in [".pdf", "acrobat", "pdf", "文献", "论文", "paper"]):
        prompt = f"""我正在阅读 PDF/文献。请帮我提炼研究问题、方法、实验、结论、局限和可借鉴点；如果我后续要复现或写作，请同时列出关键公式、数据集和引用方式。

【当前上下文】
{common_context}
"""
        return result(
            "PDF/文献解读",
            "长上下文模型；涉及图表时使用多模态模型",
            "检测到 PDF、文献或论文相关内容。",
            prompt,
            0.66,
        )

    prompt = f"""请帮我完成当前电脑任务。先根据窗口信息判断我可能想做什么；如果信息不足，请列出最关键的 1-3 个澄清问题；如果可以直接执行，请给出分步骤方案、可复制内容和验证方法。

【当前上下文】
{common_context}
"""
    return result(
        "通用任务",
        "通用推理模型；若涉及代码、表格、图片或长文档，再切换到对应专用模型",
        "未命中明确分类，使用通用任务模板。",
        prompt,
        0.4,
    )


def classify_task_route(result: dict[str, object], context: dict[str, str] | None = None) -> str:
    """Local-first triage: Codex for hard engineering, cloud for specialized heavy tasks."""
    context = context if isinstance(context, dict) else {}
    parts = [
        str(result.get(key, ""))
        for key in ("task_type", "reason", "prompt", "recommended_model", "difficulty")
    ]
    parts.extend(str(context.get(key, "")) for key in ("window_title", "process_name", "selected_text", "ocr_text"))
    text = " ".join(parts).lower()

    codex_keywords = [
        "traceback", "exception", "报错", "bug", "崩溃", "failed", "error",
        "代码开发", "程序错误", "调试", "重构", "架构", "代码审查", "单元测试",
        "python", "java", "javascript", "typescript", "github", "git", "vscode",
        "pycharm", "cursor", "visual studio", "docker", "kubernetes", "部署脚本",
        "自动化脚本", "批量处理文件", "api 集成", "爬虫", "数据库", "sql 优化",
    ]
    cloud_keywords = [
        "论文", "文献", "pdf", "长文档", "研究综述", "调研报告", "ppt", "幻灯片",
        "视频剪辑", "口播", "海报", "图像设计", "多模态", "图表理解", "联网检索",
        "最新资料", "数据透视", "pandas", "机器学习模型训练", "深度学习",
    ]
    hard_signals = ["复杂", "大型", "系统设计", "性能优化", "多个模块", "完整项目", "生产环境"]

    if any(word in text for word in codex_keywords):
        return "codex"
    if any(word in text for word in cloud_keywords) or any(word in text for word in hard_signals):
        return "cloud"
    return "local"


def parse_model_json(content: str) -> dict:
    content = content.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines)

    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("模型返回不是 JSON 对象")
    return data


def detect_model_route(context: dict[str, str]) -> str:
    blob = " ".join(
        str(context.get(key, ""))
        for key in ["window_title", "process_name", "selected_text", "ocr_text"]
    ).lower()

    if any(word in blob for word in ["traceback", "exception", "error", "bug", "代码", "报错", "python", "java", "javascript", "typescript", "vscode", "pycharm", "idea64", "cursor", "github"]):
        return "code"
    if any(word in blob for word in [".xlsx", ".csv", "excel", "et.exe", "数据透视", "vlookup", "pandas", "表格"]):
        return "data"
    if context.get("ocr_text") or any(word in blob for word in ["photoshop", "illustrator", "figma", "图片", "截图", "图像", "海报"]):
        return "vision"
    if any(word in blob for word in [".pdf", "论文", "文献", "paper", "pdf"]):
        return "document"
    if any(word in blob for word in ["word", "docx", "简历", "报告", "文书", "作文", "写作", "ppt", "pptx"]):
        return "writing"
    return ""


def ollama_model_exists(base_url: str, model: str) -> bool:
    if not model:
        return False
    try:
        request = urllib.request.Request(f"{base_url}/api/tags", method="GET")
        with urllib.request.urlopen(request, timeout=2) as response:
            data = json.loads(response.read().decode("utf-8"))
        names = {
            str(item.get("name", ""))
            for item in data.get("models", [])
            if isinstance(item, dict)
        }
        return model in names or any(name.startswith(f"{model}:") for name in names)
    except Exception:
        return False


def apply_model_routing(context: dict[str, str], base_url: str, default_model: str) -> str:
    routes = CONFIG.get("model_routes", {})
    if not routes.get("enabled", False):
        return default_model

    route_key = detect_model_route(context)
    route_model = str(routes.get(route_key, "")).strip()
    if route_model and ollama_model_exists(base_url, route_model):
        logger.info("使用模型路由 %s -> %s", route_key, route_model)
        return route_model
    return default_model


def ollama_analyze(context: dict[str, str]) -> dict[str, object]:
    ollama_config = CONFIG.get("ollama", {})
    base_url = str(ollama_config.get("base_url", "http://127.0.0.1:11434")).rstrip("/")
    model = str(ollama_config.get("model", "qwen2.5:7b"))
    timeout = int(ollama_config.get("timeout_seconds", 60))

    user_content = context_to_text(context)
    model = apply_model_routing(context, base_url, model)
    system_prompt = """你是一个运行在用户 Windows 电脑上的本地任务分析助手。
根据当前活动窗口、进程名、用户主动选中的文本或 OCR 文本，判断用户正在做什么，并推荐合适的模型类型和可直接粘贴给 ChatGPT 的提示词。

严格要求：
1. 只能依据提供的信息判断，不要假装能看到未提供的屏幕内容。
2. 不要求用户提供密码、验证码、私钥等敏感信息。
3. prompt 必须是中文、可直接复制给 ChatGPT 的完整提示词，包含必要上下文。
4. 只返回 JSON，不要返回 Markdown 代码块或额外解释。
5. JSON 字段固定为：
   task_type: 字符串，任务类型；
   recommended_model: 字符串，推荐的模型类别；
   confidence: 0 到 1 的数字；
   difficulty: 只能是 simple 或 hard；
   route: 只能是 local、codex 或 cloud；简单问答、短文本改写、解释、分类、摘要优先 local；复杂编程、调试、重构、自动化工程优先 codex；长文献、多模态、联网研究、复杂数据/设计任务为 cloud；
   reason: 简短中文判断依据；
   prompt: 可直接发送给 AI 的完整中文提示词；route=local 时该字段也应是可直接回答的问题或任务说明；
   local_answer: route=local 时给出简洁可用的本地答案，其他情况为空字符串。
"""

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.2},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }

    request = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    response_data = json.loads(raw)
    content = response_data.get("message", {}).get("content", "")
    parsed = parse_model_json(content)

    fallback = local_analyze(context)
    prompt = str(parsed.get("prompt") or "").strip() or str(fallback["prompt"])
    result = {
        "task_type": str(parsed.get("task_type") or fallback["task_type"]),
        "recommended_model": str(
            parsed.get("recommended_model") or fallback["recommended_model"]
        ),
        "confidence": float(parsed.get("confidence") or fallback["confidence"]),
        "difficulty": str(parsed.get("difficulty") or "").strip().lower(),
        "route": str(parsed.get("route") or "").strip().lower(),
        "reason": str(parsed.get("reason") or fallback["reason"]),
        "prompt": prompt,
        "local_answer": str(parsed.get("local_answer") or "").strip(),
    }
    if result["route"] not in {"local", "codex", "cloud"}:
        result["route"] = classify_task_route(result, context)
    else:
        # Deterministic safety override: engineering tasks should not be marked local
        # merely because the small model underestimates complexity.
        deterministic_route = classify_task_route(result, context)
        if deterministic_route == "codex":
            result["route"] = "codex"
        elif deterministic_route == "cloud" and result["route"] == "local":
            result["route"] = "cloud"
    if not result["difficulty"]:
        result["difficulty"] = "hard" if result["route"] in {"codex", "cloud"} else "simple"
    return result


def start_analysis(use_ocr: bool = False) -> None:
    def worker() -> None:
        EVENT_QUEUE.put(("loading", "正在读取当前任务并调用本地模型分析……"))
        try:
            context = collect_context(use_ocr=use_ocr)
            if context.get("blocked") == "true":
                result = {
                    "task_type": "已跳过敏感窗口",
                    "recommended_model": "不分析",
                    "confidence": 1.0,
                    "reason": "当前窗口标题或进程命中密码、银行、支付等隐私黑名单，未读取选中内容。",
                    "prompt": "",
                    "difficulty": "skip",
                    "route": "skip",
                    "local_answer": "",
                }
            elif CONFIG.get("ollama", {}).get("enabled", True):
                try:
                    result = ollama_analyze(context)
                except Exception as exc:
                    logger.warning("Ollama 分析失败，使用本地规则: %s", exc)
                    note = f"本地模型暂不可用，已使用规则判断。原因：{exc}"
                    result = local_analyze(context, note)
            else:
                result = local_analyze(context)

            result["context_summary"] = (
                f"{context.get('window_title', '')} | {context.get('process_name', '')}"
            )
            EVENT_QUEUE.put(("result", result))
        except Exception as exc:
            logger.exception("任务分析失败")
            EVENT_QUEUE.put(
                (
                    "result",
                    {
                        "task_type": "分析失败",
                        "recommended_model": "请检查日志",
                        "confidence": 0,
                        "reason": str(exc),
                        "prompt": "",
                        "context_summary": "",
                        "difficulty": "unknown",
                        "route": "cloud",
                        "local_answer": "",
                    },
                )
            )

    threading.Thread(target=worker, daemon=True).start()


class PopupManager:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.win: tk.Toplevel | None = None
        self.prompt_text: ScrolledText | None = None
        self.root.after(120, self.process_events)

    def process_events(self) -> None:
        try:
            while True:
                event_name, payload = EVENT_QUEUE.get_nowait()
                if event_name == "loading":
                    self.show_loading(str(payload))
                elif event_name == "result":
                    self.show_result(payload if isinstance(payload, dict) else {})
                elif event_name == "quit":
                    self.root.quit()
                    return
        except queue.Empty:
            pass
        self.root.after(120, self.process_events)

    def ensure_window(self) -> tk.Toplevel:
        if self.win is not None and self.win.winfo_exists():
            return self.win

        win = tk.Toplevel(self.root)
        self.win = win
        win.title(APP_TITLE)
        win.configure(bg="#f6f8fb")
        win.attributes("-topmost", True)
        win.minsize(620, 540)

        width, height = 660, 600
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        x = max(20, (screen_w - width) // 2)
        y = max(20, (screen_h - height) // 4)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.protocol("WM_DELETE_WINDOW", self.close)
        return win

    def clear_window(self) -> tk.Toplevel:
        win = self.ensure_window()
        for child in win.winfo_children():
            child.destroy()
        return win

    def show_loading(self, message: str) -> None:
        win = self.clear_window()
        header = tk.Frame(win, bg="#2563eb", height=64)
        header.pack(fill="x")
        tk.Label(
            header,
            text="BEAR AI",
            bg="#2563eb",
            fg="white",
            font=("Microsoft YaHei UI", 15, "bold"),
        ).pack(anchor="w", padx=20, pady=(14, 0))
        tk.Label(
            header,
            text="本地分析中，请稍候",
            bg="#2563eb",
            fg="#dbeafe",
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        body = tk.Frame(win, bg="#f6f8fb")
        body.pack(fill="both", expand=True, padx=20, pady=20)
        ttk.Progressbar(body, mode="indeterminate").pack(fill="x", pady=(20, 14))
        tk.Label(
            body,
            text=message,
            bg="#f6f8fb",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            wraplength=580,
            justify="left",
        ).pack(anchor="w")

    def show_result(self, result: dict[str, object]) -> None:
        win = self.clear_window()

        header = tk.Frame(win, bg="#2563eb", height=72)
        header.pack(fill="x")
        tk.Label(
            header,
            text="任务副驾建议",
            bg="#2563eb",
            fg="white",
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(anchor="w", padx=20, pady=(13, 0))
        tk.Label(
            header,
            text="快捷键：Ctrl+Alt+G 分析选中内容｜Ctrl+Alt+O 截图 OCR",
            bg="#2563eb",
            fg="#dbeafe",
            font=("Microsoft YaHei UI", 8),
        ).pack(anchor="w", padx=20, pady=(2, 10))

        body = tk.Frame(win, bg="#f6f8fb")
        body.pack(fill="both", expand=True, padx=20, pady=16)

        task_type = str(result.get("task_type", "未分类"))
        model = str(result.get("recommended_model", "通用模型"))
        confidence = result.get("confidence", "")
        reason = str(result.get("reason", ""))
        context_summary = str(result.get("context_summary", ""))
        prompt = str(result.get("prompt", ""))

        top_card = tk.Frame(body, bg="white", highlightbackground="#e2e8f0", highlightthickness=1)
        top_card.pack(fill="x")

        tk.Label(
            top_card,
            text=f"任务类型：{task_type}",
            bg="white",
            fg="#0f172a",
            font=("Microsoft YaHei UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 4))

        tk.Label(
            top_card,
            text=f"推荐模型：{model}",
            bg="white",
            fg="#1d4ed8",
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
            wraplength=570,
            justify="left",
        ).pack(fill="x", padx=14, pady=2)

        if confidence != "":
            try:
                confidence_text = f"置信度：{float(confidence):.0%}"
            except Exception:
                confidence_text = f"置信度：{confidence}"
            tk.Label(
                top_card,
                text=confidence_text,
                bg="white",
                fg="#64748b",
                font=("Microsoft YaHei UI", 9),
                anchor="w",
            ).pack(fill="x", padx=14, pady=2)

        tk.Label(
            top_card,
            text="判断依据：" + reason,
            bg="white",
            fg="#475569",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
            wraplength=570,
            justify="left",
        ).pack(fill="x", padx=14, pady=(4, 12))

        if context_summary:
            tk.Label(
                body,
                text="来源：" + context_summary,
                bg="#f6f8fb",
                fg="#94a3b8",
                font=("Microsoft YaHei UI", 8),
                anchor="w",
                wraplength=590,
                justify="left",
            ).pack(fill="x", pady=(8, 6))

        tk.Label(
            body,
            text="可复制给 ChatGPT 的提示词（可编辑）",
            bg="#f6f8fb",
            fg="#334155",
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(4, 6))

        self.prompt_text = ScrolledText(
            body,
            height=13,
            wrap="word",
            font=("Consolas", 10),
            bg="white",
            fg="#0f172a",
            relief="solid",
            borderwidth=1,
        )
        self.prompt_text.pack(fill="both", expand=True)
        self.prompt_text.insert("1.0", prompt)

        button_bar = tk.Frame(body, bg="#f6f8fb")
        button_bar.pack(fill="x", pady=(14, 0))

        if prompt.strip():
            primary = tk.Button(
                button_bar,
                text="复制并打开 ChatGPT",
                bg="#2563eb",
                fg="white",
                activebackground="#1d4ed8",
                activeforeground="white",
                font=("Microsoft YaHei UI", 10, "bold"),
                relief="flat",
                padx=14,
                pady=8,
                cursor="hand2",
                command=lambda: self.copy_and_open(prompt),
            )
            primary.pack(side="left")

            tk.Button(
                button_bar,
                text="仅复制",
                bg="white",
                fg="#1e293b",
                activebackground="#e2e8f0",
                font=("Microsoft YaHei UI", 10),
                relief="solid",
                borderwidth=1,
                padx=14,
                pady=7,
                cursor="hand2",
                command=lambda: self.copy_prompt(prompt),
            ).pack(side="left", padx=8)

        tk.Button(
            button_bar,
            text="关闭",
            bg="white",
            fg="#64748b",
            activebackground="#e2e8f0",
            font=("Microsoft YaHei UI", 10),
            relief="solid",
            borderwidth=1,
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.close,
        ).pack(side="right")

    def current_prompt(self) -> str:
        if self.prompt_text is None:
            return ""
        try:
            return self.prompt_text.get("1.0", "end-1c").strip()
        except Exception:
            return ""

    def copy_prompt(self, prompt: str | None = None) -> None:
        text = prompt if prompt is not None else self.current_prompt()
        if text:
            pyperclip.copy(text)

    def copy_and_open(self, prompt: str | None = None) -> None:
        text = prompt if prompt is not None else self.current_prompt()
        if text:
            pyperclip.copy(text)
            webbrowser.open(CONFIG.get("chatgpt_url", "https://chatgpt.com/"))
        self.close()

    def close(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None
        self.prompt_text = None


def create_tray_image() -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((6, 10, 58, 48), radius=14, fill=(37, 99, 235, 255))
    draw.rounded_rectangle((18, 22, 46, 36), radius=7, fill=(255, 255, 255, 255))
    draw.ellipse((22, 25, 27, 30), fill=(37, 99, 235, 255))
    draw.ellipse((37, 25, 42, 30), fill=(37, 99, 235, 255))
    draw.rectangle((28, 48, 36, 55), fill=(37, 99, 235, 255))
    draw.rectangle((20, 55, 44, 59), radius=2, fill=(29, 78, 216, 255))
    return image


def run_tray() -> None:
    global TRAY_ICON

    def analyze(_icon=None, _item=None) -> None:
        start_analysis(False)

    def ocr_analyze(_icon=None, _item=None) -> None:
        start_analysis(True)

    def open_chatgpt(_icon=None, _item=None) -> None:
        webbrowser.open(CONFIG.get("chatgpt_url", "https://chatgpt.com/"))

    def quit_app(icon: pystray.Icon, _item=None) -> None:
        EVENT_QUEUE.put(("quit", None))
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("立即分析当前任务", analyze, default=True),
        pystray.MenuItem("截图 OCR 分析", ocr_analyze),
        pystray.MenuItem("打开 ChatGPT", open_chatgpt),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", quit_app),
    )

    TRAY_ICON = pystray.Icon(
        APP_NAME,
        create_tray_image(),
        APP_TITLE,
        menu,
    )
    TRAY_ICON.run()


HOTKEY_ACTIONS = ("analyze", "ocr", "quit")
MODIFIER_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "ctrl": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "windows": "win",
    "win": "win",
    "cmd": "win",
    "meta": "win",
}
KEY_ALIASES = {
    " ": "space",
    "spacebar": "space",
    "escape": "esc",
    "return": "enter",
    "control": "ctrl",
    "windows": "win",
}


def normalize_hotkey(value: object) -> str:
    """Normalize a frontend/keyboard-library combo and reject unsafe values."""
    if not isinstance(value, str):
        raise ValueError("快捷键必须是字符串")

    raw_parts = [part.strip().lower() for part in re.split(r"[+＋\s]+", value) if part.strip()]
    if not raw_parts:
        raise ValueError("快捷键不能为空")

    modifiers: list[str] = []
    main_key = ""
    for part in raw_parts:
        part = KEY_ALIASES.get(part, part)
        if part in MODIFIER_ALIASES:
            modifier = MODIFIER_ALIASES[part]
            if modifier not in modifiers:
                modifiers.append(modifier)
        else:
            if main_key:
                raise ValueError("每组快捷键只能有一个普通按键")
            main_key = part

    if not main_key:
        raise ValueError("快捷键必须包含一个普通按键，例如 G、F9 或空格")

    # Validate the non-modifier key against the current keyboard layout.
    try:
        keyboard.key_to_scan_codes(main_key)
    except Exception as exc:
        raise ValueError(f"不支持的按键：{main_key}") from exc

    return "+".join(modifiers + [main_key])


def validate_hotkeys(values: dict) -> dict[str, str]:
    if not isinstance(values, dict):
        raise ValueError("快捷键配置格式不正确")

    current = CONFIG.get("hotkeys", {})
    normalized: dict[str, str] = {}
    seen: dict[str, str] = {}

    for action in HOTKEY_ACTIONS:
        candidate = values.get(action, current.get(action))
        combo = normalize_hotkey(candidate)

        # Global hooks should not be single letters, digits, Enter, etc.
        # Quit is also required to use a modifier to avoid accidental exits.
        if "+" not in combo or not any(combo.startswith(prefix) or f"+{prefix}+" in f"+{combo}+" for prefix in ("ctrl", "alt", "win")):
            raise ValueError(f"{action} 快捷键至少需要包含 Ctrl、Alt 或 Win 中的一个修饰键")

        if combo in seen:
            raise ValueError(f"快捷键 {combo.upper()} 同时绑定给了 {seen[combo]} 和 {action}")
        seen[combo] = action
        normalized[action] = combo

    return normalized


def unregister_hotkeys() -> None:
    global HOTKEY_REMOVERS
    for remover in list(HOTKEY_REMOVERS):
        try:
            if callable(remover):
                remover()
        except Exception:
            pass
    HOTKEY_REMOVERS = []

    # Fallback for handles created by older versions or third-party callbacks.
    try:
        keyboard.remove_all_hotkeys()
    except Exception:
        pass


def register_hotkeys() -> None:
    unregister_hotkeys()
    hotkeys = validate_hotkeys(CONFIG.get("hotkeys", {}))
    CONFIG["hotkeys"] = hotkeys

    bindings = [
        ("analyze", lambda: start_analysis(False)),
        ("ocr", lambda: start_analysis(True)),
        ("quit", lambda: EVENT_QUEUE.put(("quit", None))),
    ]
    for action, callback in bindings:
        remover = keyboard.add_hotkey(hotkeys[action], callback)
        HOTKEY_REMOVERS.append(remover)

    logger.info("快捷键已注册: %s", hotkeys)


def reload_hotkeys() -> dict[str, str]:
    register_hotkeys()
    return dict(CONFIG.get("hotkeys", {}))


def main() -> None:
    ensure_single_instance()
    logger.info("TaskPilot 启动，配置目录: %s", BASE_DIR)

    root = tk.Tk()
    root.withdraw()
    PopupManager(root)

    register_hotkeys()
    threading.Thread(target=run_tray, daemon=True).start()

    # 启动后给一个轻提示；不自动读取内容。
    hotkeys = CONFIG.get("hotkeys", {})
    startup_help = (
        f"按 {hotkeys.get('analyze', 'Ctrl+Alt+G')} 分析当前窗口和选中文字；"
        f"按 {hotkeys.get('ocr', 'Ctrl+Alt+O')} 进行截图 OCR；"
        f"{hotkeys.get('quit', 'Ctrl+Alt+Q')} 退出。"
    )
    EVENT_QUEUE.put(
        (
            "result",
            {
                "task_type": "BEAR AI 已在后台运行",
                "recommended_model": "等待你的快捷键指令",
                "confidence": 1,
                "reason": startup_help,
                "prompt": "",
                "context_summary": "程序仅在你主动触发时读取上下文。",
            },
        )
    )

    root.mainloop()
    logger.info("TaskPilot 退出")


if __name__ == "__main__":
    main()
