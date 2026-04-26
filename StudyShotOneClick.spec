# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

project = Path.cwd()
app_icon = project / "desktop" / "studyshot.ico"

datas = []
excluded_data_roots = {
    Path("backend/.env"),
    Path("backend/.venv"),
    Path("backend/__pycache__"),
    Path("backend/uploads"),
    Path("backend/studyshot.sqlite3"),
    Path("desktop/.venv"),
    Path("desktop/__pycache__"),
    Path("desktop/desktop_config.json"),
    Path("desktop/studyshot_icon_source.png"),
}


def is_relative_to(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def should_bundle(rel_path):
    if rel_path.suffix.lower() in {".pyc", ".pyo"}:
        return False
    return not any(rel_path == root or is_relative_to(rel_path, root) for root in excluded_data_roots)


for folder in ["backend", "desktop", "web"]:
    path = project / folder
    if not path.exists():
        continue
    for item in path.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(project)
        if should_bundle(rel):
            datas.append((str(item), str(rel.parent)))

hiddenimports = [
    "tkinter",
    "tkinter.ttk",
    "tkinter.messagebox",
    "_tkinter",
]

for pkg in [
    "uvicorn",
    "fastapi",
    "starlette",
    "sqlalchemy",
    "pydantic",
    "dotenv",
    "jwt",
    "requests",
    "PIL",
    "pynput",
    "pystray",
    "openai",
    "httpx",
    "anyio",
    "multipart",
]:
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

a = Analysis(
    ["StudyShotOneClick.py"],
    pathex=[str(project)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "numpy.tests",
        "pandas.tests",
        "scipy",
        "torch",
        "tensorflow",
    ],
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
    name="StudyShotOneClick",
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
    icon=str(app_icon) if app_icon.exists() else None,
)
