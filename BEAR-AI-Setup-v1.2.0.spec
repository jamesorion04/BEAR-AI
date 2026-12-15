# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/29836/Doubao/chats/2026-12-15/new-chat-1/taskpilot/installer.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/29836/Doubao/chats/2026-12-15/new-chat-1/taskpilot/payload-bear', 'payload'), ('C:/Users/29836/Doubao/chats/2026-12-15/new-chat-1/taskpilot/extension', 'extension'), ('C:/Users/29836/Doubao/chats/2026-12-15/new-chat-1/taskpilot/privacy-policy.html', '.')],
    hiddenimports=['win32com.client'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='BEAR-AI-Setup-v1.2.0',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/Users/29836/Doubao/chats/2026-12-15/new-chat-1/taskpilot/assets/bear-ai.ico'],
)
