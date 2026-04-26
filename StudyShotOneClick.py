import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

# Force PyInstaller to collect Tkinter/Tcl/Tk.
# desktop_client.py is imported dynamically at runtime, so PyInstaller may miss tkinter without these imports.
try:
    import tkinter  # noqa: F401
    import tkinter.ttk  # noqa: F401
    import _tkinter  # noqa: F401
except Exception:
    pass


APP_NAME = "StudyShot"
PORT = 18000
HOST = "0.0.0.0"


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def source_root() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


def runtime_root() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path.home() / ".local" / "share"
    return base / APP_NAME / "app"


def log_dir() -> Path:
    d = runtime_root().parent / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_log(name: str, text: str) -> None:
    try:
        path = log_dir() / name
        with path.open("a", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
    except Exception:
        pass


def _is_relative_to(path: Path, other: Path) -> bool:
    try:
        path.relative_to(other)
        return True
    except Exception:
        return False


def copy_app_files() -> None:
    src = source_root()
    dst = runtime_root()
    dst.mkdir(parents=True, exist_ok=True)

    folders = ["backend", "desktop", "web"]
    preserve = {
        Path("backend/.env"),
        Path("backend/studyshot.sqlite3"),
        Path("backend/shared_settings.json"),
        Path("desktop/desktop_config.json"),
    }
    preserve_dirs = {
        Path("backend/uploads"),
        Path("backend/__pycache__"),
        Path("desktop/__pycache__"),
    }

    for folder in folders:
        s_folder = src / folder
        d_folder = dst / folder
        if not s_folder.exists():
            continue
        for item in s_folder.rglob("*"):
            rel = item.relative_to(s_folder)
            overall_rel = Path(folder) / rel
            target = d_folder / rel

            if any(overall_rel == p or _is_relative_to(overall_rel, p) for p in preserve_dirs):
                continue
            if overall_rel in preserve:
                continue

            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)

    env_path = dst / "backend" / ".env"
    if not env_path.exists():
        for candidate in [
            dst / "backend" / ".env.example",
            dst / "backend" / "MODEL_ENV_TEMPLATE.txt",
            src / "backend" / ".env.example",
            src / "backend" / "MODEL_ENV_TEMPLATE.txt",
        ]:
            if candidate.exists():
                try:
                    shutil.copy2(candidate, env_path)
                    break
                except Exception:
                    pass


def backend_alive() -> bool:
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1.5) as r:
            return 200 <= r.status < 500
    except Exception:
        return False


def port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1.0):
            return True
    except Exception:
        return False


def start_backend_process(root: Path) -> None:
    if backend_alive():
        write_log("launcher.log", "Backend already alive.")
        return

    if port_open():
        write_log("launcher.log", f"Port {PORT} is occupied, but /health did not respond.")
        return

    exe = Path(sys.executable)
    args = [str(exe), "--backend", str(root)]

    creationflags = 0
    startupinfo = None
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    out = log_dir() / "backend.log"
    with out.open("a", encoding="utf-8") as f:
        subprocess.Popen(
            args,
            cwd=str(root),
            stdout=f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
            startupinfo=startupinfo,
        )

    for _ in range(30):
        if backend_alive():
            write_log("launcher.log", "Backend started.")
            return
        time.sleep(0.3)

    write_log("launcher.log", "Backend start requested, but health check did not become ready.")


def run_backend(root_arg: str) -> None:
    root = Path(root_arg).resolve()
    backend_dir = root / "backend"
    os.chdir(str(backend_dir))
    sys.path.insert(0, str(backend_dir))
    os.environ.setdefault("PYTHONUTF8", "1")

    import uvicorn
    import main as backend_main

    uvicorn.run(
        backend_main.app,
        host=HOST,
        port=PORT,
        log_level="warning",
        access_log=False,
    )


def run_desktop(root: Path) -> None:
    desktop_dir = root / "desktop"
    os.chdir(str(desktop_dir))
    sys.path.insert(0, str(desktop_dir))
    os.environ.setdefault("PYTHONUTF8", "1")

    import desktop_client

    app = desktop_client.StudyShotDesktop()
    app.run()


def create_shortcuts_hint(root: Path) -> None:
    hint = root.parent / "README_StudyShotOneClick.txt"
    if hint.exists():
        return
    hint.write_text(
        "StudyShotOneClick 运行目录\n\n"
        f"运行时文件在：{root}\n"
        f"日志在：{log_dir()}\n\n"
        "电脑浏览器：http://127.0.0.1:18000\n"
        "手机/平板：http://电脑IPv4:18000\n\n"
        "API Key 配置：\n"
        f"打开 {root / 'backend' / '.env'} 填写模型 Key，保存后重启 EXE。\n\n"
        "如果要彻底重置账号和任务，删除 backend\\studyshot.sqlite3 和 backend\\uploads。\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--backend")
    args, _ = parser.parse_known_args()

    if args.backend:
        run_backend(args.backend)
        return

    root = runtime_root()
    copy_app_files()
    create_shortcuts_hint(root)
    start_backend_process(root)
    run_desktop(root)


if __name__ == "__main__":
    main()
