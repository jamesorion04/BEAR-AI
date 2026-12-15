# -*- coding: utf-8 -*-
import json
from pathlib import Path

p = Path(__file__).with_name("app.py")
s = p.read_text(encoding="utf-8")

hero = "自动完成 Ollama 检测/安装、qwen2.5 本地模型下载、Node.js 与 OpenClaw（龙虾）安装、 模型接入和网关启动。简单问题可直接在本地免费回答；复杂编程任务可一键进入 Codex，其他任务按类型跳转最合适的主流 AI。 模型约 4.7GB，首次下载需要保持网络畅通；安装系统组件时如弹出 UAC 或安全确认，请选择“允许”。"
lane1 = "选中文字分析、提示词改写、分类、摘要和简单问答优先走本机 qwen2.5，不按云端 Token 计费，内容不离开电脑。"
lane2 = "需要本地服务、工具调用、消息渠道或自动化执行时，进入 OpenClaw 控制台和网关；模型仍可使用本机 Ollama。"
lane3 = "复杂编程、长文献、多模态、联网研究等任务，按类型推荐 Codex、Claude、Gemini、DeepSeek、Kimi 等平台，并一键打开。"
note = "说明：BEAR AI 不绕过官方账号、频率、地区或付费限制；云端平台使用你本人登录的会话，不会自动发送消息。"
placeholder = "输入一个简单问题，例如：帮我把这段通知改得更专业；或解释这个报错的大致原因。"
guide1 = "点击顶部 “一键安装并启动 BEAR AI”，等待日志显示“BEAR AI 已就绪”。已下载的组件和模型会自动跳过。"
guide2 = "如果 OpenClaw 控制台要求登录令牌，点击下方“龙虾 OpenClaw 部署中心”的 网关状态/诊断，在弹出的本机终端中查看提示；令牌只在你的电脑上显示。"
guide3 = "在任意软件中选中文字，按你设置的快捷键即可分析；默认快捷键可在“快捷键自定义”卡片查看和修改。"
guide4 = "结果出现后可选择 ChatGPT、Claude、Gemini、DeepSeek、Kimi、豆包等平台。首次使用请在浏览器里手动登录，BEAR AI 不保存账号密码、不读取 Cookie、不绕过验证码，也不会自动发送消息。"
guide5 = "浏览器自动填入需要安装本软件附带的扩展；若没有自动填入，提示词已经复制，可在网页输入框手动粘贴。"
guide6 = "“账号入口中心”只保存平台网址、账号显示名/邮箱和备注；点击打开官方登录页后，由浏览器密码管理器或 Passkey 完成登录，BEAR AI 不保存密码或验证码。"
guide7 = "日常使用只需双击桌面的 BEAR AI 图标。若一键安装被网络或权限拦截，可展开下方 OpenClaw 卡片使用官方安装窗口和诊断功能。"

zh_keys = [
    hero, lane1, lane2, lane3, note, guide1, guide2, guide3, guide4, guide5, guide6, guide7,
    "未检测到 Ollama", "本地 API 未运行", "暂无", "（执行中）",
    "Node 未装", "Ollama 未启动", "qwen2.5 未下载", "OpenClaw 已装", "OpenClaw 未装", "网关未启动",
    "智能适配（按任务推荐）", "保存 AI 偏好", "本地模型与默认 AI", "保存模型",
]

translations = {
"en-US": {
hero: "Automatically checks/installs Ollama, downloads the qwen2.5 model, installs Node.js and OpenClaw, connects the model, and starts the gateway. Simple questions are answered locally at no token cost; difficult programming tasks can open Codex in one click, and other tasks are routed to the most suitable mainstream AI. The model is about 4.7 GB and needs a stable network on first download. If UAC or a security prompt appears while installing system components, choose Allow.",
lane1: "Selected-text analysis, prompt rewriting, classification, summarization, and simple Q&A prefer local qwen2.5. There is no cloud token charge and your content does not leave the computer.",
lane2: "When you need local services, tool calls, messaging channels, or automation, open the OpenClaw console and gateway; it can still use local Ollama models.",
lane3: "For complex programming, long documents, multimodal tasks, or web research, get recommendations for Codex, Claude, Gemini, DeepSeek, Kimi and similar platforms and open them in one click.",
note: "Note: BEAR AI does not bypass official account, rate, region, or payment limits. Cloud platforms use your own signed-in session and messages are never sent automatically.",
guide1: "Click “Install & Start BEAR AI” at the top and wait until the log shows that BEAR AI is ready. Already downloaded components and models are skipped automatically.",
guide2: "If the OpenClaw console asks for a token, click Gateway Status/Diagnostics in the OpenClaw Deployment Center and read the prompt in the local terminal. The token is shown only on your computer.",
guide3: "Select text in any application and press your configured hotkey to analyze it. The default hotkeys can be viewed and changed in the Hotkey Customization card.",
guide4: "Then choose ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao or another platform. Sign in manually in your browser on first use. BEAR AI does not save passwords, read cookies, bypass CAPTCHAs, or send messages automatically.",
guide5: "Browser auto-fill requires the bundled extension. If auto-fill does not run, the prompt has already been copied and can be pasted manually into the web input box.",
guide6: "The Account Entry Center stores only the platform URL, display name/email, and notes. After opening the official login page, use your browser password manager or Passkey. BEAR AI does not store passwords or verification codes.",
guide7: "For daily use, double-click the BEAR AI icon. If one-click installation is blocked by network or permissions, expand the OpenClaw card and use the official installer and diagnostics.",
"未检测到 Ollama": "Ollama not detected", "本地 API 未运行": "Local API is not running", "暂无": "None", "（执行中）": " (running)",
"Node 未装": "Node missing", "Ollama 未启动": "Ollama stopped", "qwen2.5 未下载": "qwen2.5 not downloaded",
"OpenClaw 已装": "OpenClaw installed", "OpenClaw 未装": "OpenClaw missing", "网关未启动": "Gateway stopped",
"智能适配（按任务推荐）": "Smart routing (recommended by task)", "保存 AI 偏好": "Save AI Preferences",
"本地模型与默认 AI": "Local Model & Default AI", "保存模型": "Save Model",
},
"fr-FR": {
hero: "Vérifie/installe automatiquement Ollama, télécharge le modèle qwen2.5, installe Node.js et OpenClaw, connecte le modèle et démarre la passerelle. Les questions simples reçoivent une réponse locale sans jetons cloud ; les tâches de programmation complexes peuvent ouvrir Codex en un clic, et les autres tâches sont orientées vers l’IA la plus adaptée. Le modèle pèse environ 4,7 Go ; gardez le réseau actif lors du premier téléchargement. Si une invite UAC ou de sécurité apparaît, choisissez Autoriser.",
lane1: "L’analyse de texte sélectionné, la réécriture d’invites, la classification, les résumés et les questions simples utilisent de préférence qwen2.5 en local, sans facturation de jetons cloud ; le contenu reste sur l’ordinateur.",
lane2: "Pour les services locaux, appels d’outils, canaux de messages ou automatisations, ouvrez la console et la passerelle OpenClaw ; le modèle peut toujours utiliser Ollama local.",
lane3: "Pour la programmation complexe, les documents longs, le multimodal ou la recherche web, obtenez une recommandation vers Codex, Claude, Gemini, DeepSeek, Kimi et d’autres plateformes, puis ouvrez-la en un clic.",
note: "Remarque : BEAR AI ne contourne pas les limites officielles de compte, de débit, de région ou de paiement. Les plateformes cloud utilisent votre propre session connectée et aucun message n’est envoyé automatiquement.",
guide1: "Cliquez sur « Installer et démarrer BEAR AI » en haut et attendez que le journal indique que BEAR AI est prêt. Les composants et modèles déjà téléchargés sont ignorés.",
guide2: "Si la console OpenClaw demande un jeton, cliquez sur État/diagnostic de la passerelle dans le centre de déploiement OpenClaw et lisez l’invite dans le terminal local. Le jeton reste uniquement sur votre ordinateur.",
guide3: "Sélectionnez du texte dans une application et utilisez le raccourci configuré. Les raccourcis par défaut sont visibles et modifiables dans la carte Personnalisation des raccourcis.",
guide4: "Choisissez ensuite ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao ou une autre plateforme. Connectez-vous manuellement au navigateur lors de la première utilisation. BEAR AI n’enregistre pas les mots de passe, ne lit pas les cookies, ne contourne pas les CAPTCHA et n’envoie pas de messages automatiquement.",
guide5: "Le remplissage automatique du navigateur nécessite l’extension fournie. S’il ne se lance pas, l’invite a déjà été copiée et peut être collée manuellement.",
guide6: "Le centre d’accès aux comptes enregistre uniquement l’URL, le nom/e-mail d’affichage et des notes. Sur la page de connexion officielle, utilisez le gestionnaire de mots de passe du navigateur ou Passkey. BEAR AI ne stocke ni mot de passe ni code de vérification.",
guide7: "Au quotidien, double-cliquez sur l’icône BEAR AI. Si l’installation en un clic est bloquée par le réseau ou les autorisations, utilisez le programme d’installation officiel et les diagnostics dans la carte OpenClaw.",
"未检测到 Ollama": "Ollama introuvable", "本地 API 未运行": "API locale arrêtée", "暂无": "Aucun", "（执行中）": " (en cours)",
"Node 未装": "Node absent", "Ollama 未启动": "Ollama arrêté", "qwen2.5 未下载": "qwen2.5 non téléchargé",
"OpenClaw 已装": "OpenClaw installé", "OpenClaw 未装": "OpenClaw absent", "网关未启动": "Passerelle arrêtée",
"智能适配（按任务推荐）": "Routage intelligent (recommandé selon la tâche)", "保存 AI 偏好": "Enregistrer les préférences IA",
"本地模型与默认 AI": "Modèle local et IA par défaut", "保存模型": "Enregistrer le modèle",
},
"ja-JP": {
hero: "Ollama の確認/インストール、qwen2.5 モデルのダウンロード、Node.js と OpenClaw のインストール、モデル接続、ゲートウェイ起動を自動で行います。簡単な質問はローカルで無料回答し、難しいプログラミング作業はワンクリックで Codex を開けます。その他のタスクは種類に応じて最適な AI へ案内します。モデルは約 4.7GB で、初回ダウンロード中は安定した通信が必要です。システムコンポーネントのインストールで UAC や安全確認が表示されたら「許可」を選択してください。",
lane1: "選択テキスト分析、プロンプト改善、分類、要約、簡単な Q&A を優先的にローカルの qwen2.5 で処理します。クラウド Token 料金はかからず、内容はパソコンから外に出ません。",
lane2: "ローカルサービス、ツール呼び出し、メッセージ連携、自動化が必要な場合は OpenClaw コンソールとゲートウェイを開きます。モデルは引き続きローカル Ollama を使用できます。",
lane3: "複雑なプログラミング、長文資料、マルチモーダル、Web 調査などには Codex、Claude、Gemini、DeepSeek、Kimi などをタスクに合わせて推奨し、ワンクリックで開けます。",
note: "注意：BEAR AI は公式アカウント、レート、地域、支払いの制限を回避しません。クラウドサービスではご本人のログイン済みセッションを使用し、メッセージを自動送信することはありません。",
guide1: "上部の「BEAR AI をインストールして起動」をクリックし、ログに BEAR AI の準備完了が表示されるまで待ちます。ダウンロード済みのコンポーネントとモデルは自動でスキップされます。",
guide2: "OpenClaw コンソールでトークンを求められたら、OpenClaw 配置センターの「ゲートウェイ状態/診断」をクリックし、表示されるローカル端末の指示を確認してください。トークンはお使いの PC にのみ表示されます。",
guide3: "任意のソフトでテキストを選択し、設定したホットキーを押すと分析できます。既定のホットキーは「ホットキーカスタマイズ」カードで確認・変更できます。",
guide4: "結果が表示されたら ChatGPT、Claude、Gemini、DeepSeek、Kimi、Doubao などを選べます。初回はブラウザで手動ログインしてください。BEAR AI はパスワード保存、Cookie 読み取り、CAPTCHA 回避、自動メッセージ送信を行いません。",
guide5: "ブラウザ自動入力には同梱の拡張機能が必要です。自動入力されない場合、プロンプトは既にコピーされているので、入力欄へ手動で貼り付けできます。",
guide6: "「アカウント入口センター」にはプラットフォーム URL、表示名/メール、メモだけを保存します。公式ログインページを開いた後は、ブラウザのパスワードマネージャーまたは Passkey を使用してください。BEAR AI はパスワードや認証コードを保存しません。",
guide7: "普段はデスクトップの BEAR AI アイコンをダブルクリックするだけです。ワンクリックインストールがネットワークや権限で止まる場合は、OpenClaw カードの公式インストーラーと診断を使ってください。",
"未检测到 Ollama": "Ollama が見つかりません", "本地 API 未运行": "ローカル API は停止中", "暂无": "なし", "（执行中）": "（実行中）",
"Node 未装": "Node 未インストール", "Ollama 未启动": "Ollama 停止中", "qwen2.5 未下载": "qwen2.5 未ダウンロード",
"OpenClaw 已装": "OpenClaw 導入済み", "OpenClaw 未装": "OpenClaw 未インストール", "网关未启动": "ゲートウェイ停止中",
"智能适配（按任务推荐）": "スマートルーティング（タスク別おすすめ）", "保存 AI 偏好": "AI 設定を保存",
"本地模型与默认 AI": "ローカルモデルと既定 AI", "保存模型": "モデルを保存",
},
"ko-KR": {
hero: "Ollama 확인/설치, qwen2.5 모델 다운로드, Node.js 및 OpenClaw 설치, 모델 연결과 게이트웨이 시작을 자동으로 수행합니다. 간단한 질문은 로컬에서 무료로 답하고, 복잡한 프로그래밍 작업은 한 번의 클릭으로 Codex를 열며, 다른 작업은 유형에 맞는 주요 AI로 안내합니다. 모델은 약 4.7GB이며 최초 다운로드 시 안정적인 네트워크가 필요합니다. 시스템 구성 요소 설치 중 UAC 또는 보안 확인이 나타나면 “허용”을 선택하세요.",
lane1: "선택 텍스트 분석, 프롬프트 다듬기, 분류, 요약, 간단한 질문은 우선 로컬 qwen2.5로 처리합니다. 클라우드 Token 비용이 없고 내용은 컴퓨터를 떠나지 않습니다.",
lane2: "로컬 서비스, 도구 호출, 메시지 채널 또는 자동화가 필요하면 OpenClaw 콘솔과 게이트웨이를 여세요. 모델은 계속 로컬 Ollama를 사용할 수 있습니다.",
lane3: "복잡한 프로그래밍, 긴 문서, 멀티모달, 웹 조사 등은 Codex, Claude, Gemini, DeepSeek, Kimi 등을 작업 유형에 따라 추천하고 한 번에 엽니다.",
note: "참고: BEAR AI는 공식 계정, 요금, 지역 또는 결제 제한을 우회하지 않습니다. 클라우드 플랫폼은 사용자 본인이 로그인한 세션을 사용하며 메시지를 자동으로 보내지 않습니다.",
guide1: "상단의 “BEAR AI 설치 및 시작”을 클릭하고 로그에 BEAR AI 준비 완료가 표시될 때까지 기다리세요. 이미 다운로드된 구성 요소와 모델은 자동으로 건너뜁니다.",
guide2: "OpenClaw 콘솔에서 토큰을 요구하면 OpenClaw 배포 센터의 게이트웨이 상태/진단을 클릭하고 로컬 터미널의 안내를 확인하세요. 토큰은 사용자 컴퓨터에만 표시됩니다.",
guide3: "모든 프로그램에서 텍스트를 선택하고 설정한 단축키를 누르면 분석됩니다. 기본 단축키는 단축키 사용자 정의 카드에서 보고 변경할 수 있습니다.",
guide4: "결과가 나타나면 ChatGPT, Claude, Gemini, DeepSeek, Kimi, Doubao 등을 선택할 수 있습니다. 최초 사용 시 브라우저에서 직접 로그인하세요. BEAR AI는 비밀번호 저장, Cookie 읽기, CAPTCHA 우회 또는 자동 메시지 전송을 하지 않습니다.",
guide5: "브라우저 자동 입력에는 함께 제공되는 확장 프로그램이 필요합니다. 자동 입력되지 않으면 프롬프트가 이미 복사되어 있으므로 입력창에 수동으로 붙여넣을 수 있습니다.",
guide6: "계정 입구 센터에는 플랫폼 URL, 표시 이름/이메일, 메모만 저장합니다. 공식 로그인 페이지를 연 뒤에는 브라우저 비밀번호 관리자 또는 Passkey를 사용하세요. BEAR AI는 비밀번호나 인증 코드를 저장하지 않습니다.",
guide7: "평소에는 바탕 화면의 BEAR AI 아이콘을 두 번 클릭하세요. 원클릭 설치가 네트워크 또는 권한으로 막히면 OpenClaw 카드의 공식 설치 창과 진단 기능을 사용하세요.",
"未检测到 Ollama": "Ollama가 감지되지 않음", "本地 API 未运行": "로컬 API가 실행 중이 아님", "暂无": "없음", "（执行中）": " (실행 중)",
"Node 未装": "Node 미설치", "Ollama 未启动": "Ollama 중지됨", "qwen2.5 未下载": "qwen2.5 미다운로드",
"OpenClaw 已装": "OpenClaw 설치됨", "OpenClaw 未装": "OpenClaw 미설치", "网关未启动": "게이트웨이 중지됨",
"智能适配（按任务推荐）": "스마트 라우팅(작업별 추천)", "保存 AI 偏好": "AI 환경설정 저장",
"本地模型与默认 AI": "로컬 모델 및 기본 AI", "保存模型": "모델 저장",
}
}

# Ensure every language has all keys; missing keys fall back to Chinese at runtime.
for code in ("en-US", "fr-FR", "ja-JP", "ko-KR"):
    translations[code].setdefault(hero, hero)

extra = "  const EXTRA_DICT = " + json.dumps(translations, ensure_ascii=False, indent=2) + ";\n"
extra += "  for (const [code, entries] of Object.entries(EXTRA_DICT)) Object.assign(DICT[code], entries);\n"
marker = "  const ATTR_MAP = {"
if "const EXTRA_DICT" not in s:
    if marker not in s:
        raise SystemExit("ATTR_MAP marker not found")
    s = s.replace(marker, extra + marker, 1)

attr_patch = """    '备注（请勿填写密码、验证码、Cookie、Token 或密钥）':{en:'Note (do not enter passwords, codes, cookies, tokens or keys)',fr:'Note (aucun secret)',ja:'メモ（秘密情報は入力しない）',ko:'메모(비밀번호 등 입력 금지)'},
    '输入一个简单问题，例如：帮我把这段通知改得更专业；或解释这个报错的大致原因。':{en:'Ask a simple question, e.g. make this notice more professional or explain this error.',fr:'Posez une question simple, par ex. rendre ce message plus professionnel ou expliquer cette erreur.',ja:'簡単な質問を入力（例：この通知をより丁寧に書き換える、エラーの原因を説明する）。',ko:'간단한 질문을 입력하세요. 예: 이 공지를 더 전문적으로 다듬거나 이 오류의 원인을 설명해 줘.'}
"""
old_attr_line = "    '备注（请勿填写密码、验证码、Cookie、Token 或密钥）':{en:'Note (do not enter passwords, codes, cookies, tokens or keys)',fr:'Note (aucun secret)',ja:'メモ（秘密情報は入力しない）',ko:'메모(비밀번호 등 입력 금지)'}\n"
if "输入一个简单问题，例如" not in s.split("const ATTR_MAP",1)[1].split("};",1)[0]:
    if old_attr_line not in s:
        raise SystemExit("ATTR line not found")
    s = s.replace(old_attr_line, attr_patch, 1)

old_translate = """    const key = norm(original);
    return dictFor(lang)[key] || raw;
"""
new_translate = """    const key = norm(original);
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
"""
if "const prefixes = [" not in s:
    if old_translate not in s:
        raise SystemExit("translate block not found")
    s = s.replace(old_translate, new_translate, 1)

p.write_text(s, encoding="utf-8")
print("patched", p)
