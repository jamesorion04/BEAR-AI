from __future__ import annotations

from typing import Any

AI_SITES: list[dict[str, Any]] = [
    {
        "id": "chatgpt",
        "name": "ChatGPT",
        "url": "https://chatgpt.com/",
        "login_url": "https://chatgpt.com/auth/login",
        "domains": ["chatgpt.com", "chat.openai.com"],
        "strengths": ["强推理", "代码调试", "数据分析", "通用任务"],
        "fill": True,
    },
    {
        "id": "codex",
        "name": "Codex 编程 Agent",
        "url": "https://chatgpt.com/codex",
        "login_url": "https://chatgpt.com/codex",
        "domains": ["chatgpt.com", "chat.openai.com"],
        "strengths": ["复杂编程", "项目重构", "自动执行开发任务", "代码审查"],
        "fill": True,
    },
    {
        "id": "claude",
        "name": "Claude",
        "url": "https://claude.ai/new",
        "login_url": "https://claude.ai/login",
        "domains": ["claude.ai"],
        "strengths": ["长文写作", "代码重构", "文献总结"],
        "fill": True,
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "url": "https://gemini.google.com/app",
        "login_url": "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fgemini.google.com%2Fapp",
        "domains": ["gemini.google.com"],
        "strengths": ["多模态", "图表理解", "资料检索"],
        "fill": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "url": "https://chat.deepseek.com/",
        "login_url": "https://chat.deepseek.com/sign_in",
        "domains": ["chat.deepseek.com"],
        "strengths": ["代码", "数学", "推理", "免费可用"],
        "fill": True,
    },
    {
        "id": "kimi",
        "name": "Kimi",
        "url": "https://www.kimi.com/",
        "login_url": "https://www.kimi.com/",
        "domains": ["kimi.com", "kimi.moonshot.cn"],
        "strengths": ["长文档", "PDF", "资料整理"],
        "fill": True,
    },
    {
        "id": "doubao",
        "name": "豆包",
        "url": "https://www.doubao.com/chat/",
        "login_url": "https://www.doubao.com/chat/",
        "domains": ["doubao.com"],
        "strengths": ["中文写作", "PPT", "图片与视频创意", "日常任务"],
        "fill": True,
    },
    {
        "id": "qwen",
        "name": "通义千问",
        "url": "https://chat.qwen.ai/",
        "login_url": "https://chat.qwen.ai/",
        "domains": ["qwen.ai", "tongyi.aliyun.com"],
        "strengths": ["中文", "表格数据", "代码", "办公"],
        "fill": True,
    },
    {
        "id": "copilot",
        "name": "Microsoft Copilot",
        "url": "https://copilot.microsoft.com/",
        "login_url": "https://copilot.microsoft.com/",
        "domains": ["copilot.microsoft.com"],
        "strengths": ["微软办公", "网页检索", "Windows 场景"],
        "fill": True,
    },
    {
        "id": "perplexity",
        "name": "Perplexity",
        "url": "https://www.perplexity.ai/",
        "login_url": "https://www.perplexity.ai/",
        "domains": ["perplexity.ai"],
        "strengths": ["联网检索", "资料引用", "研究综述"],
        "fill": True,
    },
    {
        "id": "yuanbao",
        "name": "腾讯元宝",
        "url": "https://yuanbao.tencent.com/",
        "login_url": "https://yuanbao.tencent.com/",
        "domains": ["yuanbao.tencent.com"],
        "strengths": ["中文搜索", "文档解读", "办公写作"],
        "fill": True,
    },
]

SITE_MAP = {site["id"]: site for site in AI_SITES}

RECOMMEND_RULES: list[tuple[tuple[str, ...], str, str, list[str]]] = [
    (
        ("代码报错", "调试", "异常", "traceback", "bug", "程序错误", "代码开发", "python", "java", "重构", "pr", "github", "codex"),
        "codex",
        "检测到代码、报错、重构或项目级开发任务，可一键进入 Codex 编程 Agent；需要免费网页模型时可用 DeepSeek，复杂方案再用 Claude 交叉验证。",
        ["deepseek", "claude"],
    ),
    (
        ("表格", "数据分析", "excel", "csv", "pandas", "公式", "数据透视"),
        "chatgpt",
        "表格和数据分析适合使用带代码执行/文件处理能力的 ChatGPT，也可用通义千问或 DeepSeek 生成公式与脚本。",
        ["qwen", "deepseek"],
    ),
    (
        ("视觉", "截图", "OCR", "图片", "图像", "设计", "海报"),
        "gemini",
        "图像、截图和界面问题适合多模态模型；中文创意设计也可以使用豆包。",
        ["doubao", "chatgpt"],
    ),
    (
        ("pdf", "文献", "论文", "长文档", "报告解读", "资料"),
        "kimi",
        "长 PDF 和文献整理优先尝试长上下文工具 Kimi；需要严谨写作时可再交给 Claude 或 ChatGPT。",
        ["claude", "perplexity"],
    ),
    (
        ("写作", "润色", "文书", "简历", "邮件", "作文", "报告"),
        "claude",
        "长文写作、文书润色和逻辑重构适合 Claude；中文办公场景也可使用豆包或通义千问。",
        ["doubao", "qwen"],
    ),
    (
        ("ppt", "演示文稿", "幻灯片"),
        "doubao",
        "PPT 结构、页面文案和中文汇报表达可优先使用豆包或 Kimi。",
        ["kimi", "qwen"],
    ),
    (
        ("视频", "剪辑", "口播", "脚本"),
        "doubao",
        "中文口播稿、短视频结构和创意脚本可优先使用豆包。",
        ["kimi", "chatgpt"],
    ),
    (
        ("联网", "检索", "最新", "新闻", "调研", "引用"),
        "perplexity",
        "需要联网检索和来源引用时，优先使用 Perplexity。",
        ["gemini", "yuanbao"],
    ),
]


def public_sites() -> list[dict[str, Any]]:
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "url": item["url"],
            "login_url": item["login_url"],
            "strengths": item["strengths"],
            "fill": item["fill"],
        }
        for item in AI_SITES
    ]


def get_site(provider_id: str) -> dict[str, Any] | None:
    return SITE_MAP.get((provider_id or "").strip().lower())


def recommend_for_result(result: dict[str, Any] | None, default_provider: str = "auto") -> dict[str, Any]:
    result = result if isinstance(result, dict) else {}
    text = " ".join(
        str(result.get(key, ""))
        for key in ("task_type", "reason", "prompt", "recommended_model")
    ).lower()

    provider_id = ""
    reason = "未识别到强类型任务，使用你设置的默认 AI 平台。"
    alternatives: list[str] = []

    for keywords, candidate, explanation, alt in RECOMMEND_RULES:
        if any(keyword.lower() in text for keyword in keywords):
            provider_id = candidate
            reason = explanation
            alternatives = alt
            break

    if not provider_id:
        configured = (default_provider or "auto").strip().lower()
        if configured in SITE_MAP:
            provider_id = configured
        else:
            provider_id = "chatgpt"

    site = SITE_MAP[provider_id]
    alt_sites = [SITE_MAP[item] for item in alternatives if item in SITE_MAP and item != provider_id]
    return {
        "provider": provider_id,
        "name": site["name"],
        "url": site["url"],
        "login_url": site["login_url"],
        "reason": reason,
        "alternatives": [
            {"id": item["id"], "name": item["name"], "url": item["url"]}
            for item in alt_sites
        ],
    }


def resolve_provider(provider_id: str, result: dict[str, Any] | None = None, default_provider: str = "auto") -> dict[str, Any]:
    provider_id = (provider_id or "auto").strip().lower()
    if provider_id in {"", "auto", "recommended"}:
        return recommend_for_result(result, default_provider)
    site = get_site(provider_id)
    if site is None:
        return recommend_for_result(result, default_provider)
    return {
        "provider": site["id"],
        "name": site["name"],
        "url": site["url"],
        "login_url": site["login_url"],
        "reason": f"已手动选择 {site['name']}。",
        "alternatives": [],
    }
