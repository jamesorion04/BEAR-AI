# BEAR AI

**本地优先的 AI 集成器、一键部署中心、账号入口中心与桌面伴侣。**

BEAR AI 将本地 Ollama 问答、OpenClaw 部署状态、主流 AI 官方入口、账号入口资料、全局快捷键和浏览器辅助能力集中到一个 Windows 桌面应用中。

> 当前版本：v1.2.0  
> 平台：Windows 10/11 x64  
> 安装包：`BEAR-AI-Setup-v1.2.0.exe`

## 为什么做 BEAR AI

多数用户把简单问题和困难任务都直接发送给云端大模型，容易消耗额度，也可能让短文本、常用提示词和非敏感资料离开本机。BEAR AI 的策略是：

1. 简单问答、改写、分类、摘要优先交给本机 Ollama；
2. 需要本地 Agent、工具调用或网关时进入 OpenClaw；
3. 复杂编程、调试、长文档、多模态和联网研究任务，由用户一键前往合适的官方 AI 平台。

BEAR AI 不绕过第三方平台的登录、验证码、地区、频率、付费或额度限制，也不自动发送消息。

## 主要功能

- 本地 Ollama 状态检测、模型保存与本地快问。
- OpenClaw/Node.js/npm/Git/Docker/网关状态检测、安装辅助、日志和控制台入口。
- ChatGPT、Codex、Claude、Gemini、DeepSeek、Kimi、豆包、通义千问、Copilot 等官方网站快捷入口。
- 账号入口中心：仅保存平台 URL、显示名/邮箱和备注，敏感资料使用 Windows DPAPI 加密。
- 全局快捷键、选中文本分析、历史记录和可选浏览器扩展。
- 中文、英语、法语、日语、韩语界面切换。
- 苹果风桌面控制台和系统托盘。
- 普通安装与 MSIX/商店数据目录分离，兼容旧 TaskPilot 数据迁移。

## 快速开始

### 普通用户

1. 在 Release 中下载 `BEAR-AI-Setup-v1.2.0.exe`。
2. 双击安装。若出现 SmartScreen，确认文件来源后选择“更多信息 → 仍要运行”。
3. 从桌面或开始菜单启动 BEAR AI。
4. 首次使用可点击“一键安装并启动 BEAR AI”，也可以只使用网页 AI 入口。
5. 如需本地模型，按界面提示安装 Ollama 并下载 `qwen2.5:7b`（约 4.7 GB）。

默认控制台地址：`http://127.0.0.1:17653/`。

### 从源码运行

```powershell
git clone https://github.com/<your-name>/bear-ai.git
cd bear-ai
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

构建 EXE：

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name BEARAI --icon assetsear-ai.ico `
  --add-data "extension;extension" `
  --add-data "privacy-policy.html;." `
  --hidden-import pystray._win32 --hidden-import win32gui `
  --hidden-import win32process --hidden-import win32com.client `
  --distpath dist-bear --workpath build-bear app.py
```

## 数据与隐私

- 普通安装版的数据默认位于安装目录；MSIX 或设置 `BEAR_PACKAGED=1` 时使用 `%LOCALAPPDATA%\BEAR AI`。
- `accounts.dat` 使用 Windows DPAPI 加密，但这不是云端零知识密码管理器。
- BEAR AI 不保存第三方网站密码、验证码、Cookie、Token 或密钥，不自动填充登录表单。
- 隐私政策见 `privacy-policy.html`，支持邮箱为 `wangjiamin2004@gmail.com`。

## 浏览器扩展

扩展位于 `extension/`，仅在用户主动触发时辅助复制或填充提示词，不读取密码、Cookie 或支付信息。Chrome/Edge 需在扩展管理页开启开发者模式后“加载已解压的扩展程序”。

## 发布校验

- Python 编译与前端 JS 语法检查。
- 覆盖安装、启动、API、语言设置、本地问答和安装器自检。
- 安装包 SHA256：`5C731E14697382CDF0C04B65835108F29305A2A48B6DE83EB1564E1124B64044`

## 免责声明

BEAR AI 是独立工具，与 OpenAI、Anthropic、Google、Microsoft、OpenClaw 等第三方品牌无官方授权、合作或背书关系。第三方服务受其自身条款和隐私政策约束。

本项目不提供绕过账号、验证码、地区、频率、付费或 Token 限制的能力。隐私政策按常见数据保护原则编写，但不构成法律意见，也不代表已通过 ISO 27001、SOC 2、等保或 GDPR 认证。

## License

公开发布前请选择并添加许可证。若希望允许他人自由使用、修改和商用，可选择 MIT；若要求衍生作品同样开源，可选择 GPL-3.0。未添加 LICENSE 时，默认保留所有权利。
