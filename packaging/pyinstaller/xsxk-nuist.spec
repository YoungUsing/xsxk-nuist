# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

block_cipher = None
project = Path(SPECPATH).parents[1]
icon_file = project / "legacy_app" / "assets" / "app-icon.ico"

ddddocr_datas, ddddocr_binaries, ddddocr_hidden = collect_all("ddddocr")
onnx_datas, onnx_binaries, onnx_hidden = collect_all("onnxruntime")

datas = [
    (str(project / "legacy_app" / "templates"), "templates"),
    (str(project / "legacy_app" / "assets"), "assets"),
    (str(project / ".env.example"), "."),
    (str(project / "LICENSE"), "."),
    (str(project / "LICENSES"), "LICENSES"),
    (str(project / "THIRD_PARTY_NOTICES.md"), "."),
]
datas += ddddocr_datas
datas += onnx_datas
datas += collect_data_files("certifi")

binaries = []
binaries += ddddocr_binaries
binaries += onnx_binaries

hiddenimports = sorted(
    set(
        [
            "legacy_app.captcha",
            "legacy_app.logging_config",
            "legacy_app.nuist_xsxk_api",
            "legacy_app.queue_manager",
            "legacy_app.vpnlogin",
            "waitress",
            "flask",
            "requests",
            "Crypto",
            "Crypto.Cipher.AES",
            "dotenv",
            "ddddocr",
            "onnxruntime",
            "PIL",
            "numpy",
            "cv2",
        ]
        + ddddocr_hidden
        + onnx_hidden
    )
)

a = Analysis(
    [str(project / "legacy_app" / "main.py")],
    pathex=[str(project)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="xsxk-nuist",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_file) if sys.platform == "win32" else None,
)
