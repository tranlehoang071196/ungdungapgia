# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

webview_datas = collect_data_files("webview")
webview_binaries = collect_dynamic_libs("webview")
certifi_datas = collect_data_files("certifi")

a = Analysis(
    ["../app/main_webview.py"],
    pathex=["../app"],
    binaries=webview_binaries,
    datas=[
        ("../app/data/don_gia_2026.json", "data"),
        ("../app/assets/app_icon.ico", "assets"),
        ("../app/assets/app_icon.png", "assets"),
        ("../app/assets/app_icon.svg", "assets"),
        ("../app/web_ui/static", "web_ui/static"),
        ("../docs/HUONG_DAN_SU_DUNG.txt", "docs"),
    ] + webview_datas + certifi_datas,
    hiddenimports=[
        "openpyxl",
        "webview",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "clr",
        "fitz",
        "requests",
        "certifi",
        "rapidfuzz",
        "core.matching.adjustment_rules",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6",
        "shiboken6",
        "docx",
        "matplotlib",
        "scipy",
        "pandas",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ap_Gia_2026_HaTinh",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="../app/assets/app_icon.ico",
    version="version_info.txt",
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Ap_Gia_2026_HaTinh",
)
