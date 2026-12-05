# build.spec — PyInstaller spec for fully hidden console
import sys
from pathlib import Path

NAME = "CODEX-RETURNS"
VERSION = "2.0.0"
MAIN_SCRIPT = Path("main.py")
ICON = Path("assets/icon.ico")

BLOCK_CIPHER = None

a = Analysis(
    [str(MAIN_SCRIPT)],
    pathex=[str(Path.cwd())],
    binaries=[],
    datas=[
        ("launcher/ui/assets", "launcher/ui/assets"),
        ("assets/icon.ico", "assets"),
    ],
    hiddenimports=[
        "webview.platforms.edgechromium",
        "webview.platforms.webkit",
        "webview.platforms.winforms",
        "cryptography.hazmat.primitives.ciphers.aead",
        "keyring.backends.Windows",
        "psutil._pswindows",
        "win32api",
        "win32con",
        "win32gui",
        "win32process",
        "winreg",
        "signal",
        "atexit",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "numpy", "pandas", "scipy",
        "jupyter", "notebook", "IPython", "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=BLOCK_CIPHER,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=BLOCK_CIPHER)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipped_data,
    a.datas,
    [],
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,           # <── HIDES CONSOLE COMPLETELY
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.exists() else None,
    version_file=None,
)

app = BUNDLE(
    exe,
    name=f"{NAME}.app",
    icon=str(ICON) if ICON.exists() else None,
    bundle_identifier=f"com.returns-codex.{NAME.lower()}",
    info_plist={
        "NSHighResolutionCapable": "True",
        "LSUIElement": "1",  # macOS: hide from dock
    },
)
