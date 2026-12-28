"""
build.py — builds TubiShift.exe using PyInstaller

Run on Windows (PyInstaller cannot cross-compile a Windows .exe):
    pip install -r requirements-build.txt
    python build.py

Exits 0 only if PyInstaller succeeded and dist/TubiShift.exe exists.

Output:
    dist/TubiShift.exe   (single file, ~30-50MB)
"""

import importlib.util
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD_DIR = os.path.join(HERE, "build")
DIST_DIR = os.path.join(HERE, "dist")
EXE_PATH = os.path.join(DIST_DIR, "TubiShift.exe")

# PyInstaller still reports success when one of these is missing, but the
# resulting app cannot start its server, so they are checked up front.
REQUIRED_MODULES = [
    "PyInstaller", "pystray", "PIL",
    "flask", "flask_cors", "requests", "browser_cookie3",
]


def install_missing_dependencies():
    # find_spec only locates modules. Importing pystray would need a display.
    missing = [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]
    if missing:
        print(f"Missing {', '.join(missing)}. Installing build requirements...", flush=True)
        subprocess.check_call([
            sys.executable, "-m", "pip", "install",
            "-r", os.path.join(HERE, "requirements-build.txt"),
        ])


def clean_previous_build():
    for path in [BUILD_DIR, os.path.join(DIST_DIR, "TubiShift"), EXE_PATH]:
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)


def main() -> int:
    # Redirected output on Windows is usually cp1252. Without this, printing a
    # path or symbol outside that code page would fail an otherwise good build.
    sys.stdout.reconfigure(errors="backslashreplace")

    install_missing_dependencies()
    clean_previous_build()

    static_dir = os.path.join(HERE, "static")
    ext_dir = os.path.join(HERE, "tubishift-extension")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",                        # single .exe
        "--windowed",                       # no console window
        "--name", "TubiShift",
        "--icon", os.path.join(static_dir, "icon_tray.ico"),  # taskbar icon
        # Bundle the static web UI folder
        "--add-data", f"{static_dir}{os.pathsep}static",
        # Bundle the Chrome extension so it can be served for download
        "--add-data", f"{ext_dir}{os.pathsep}tubishift-extension",
        # Hidden imports Flask and friends need
        "--hidden-import", "flask",
        "--hidden-import", "flask_cors",
        "--hidden-import", "werkzeug",
        "--hidden-import", "jinja2",
        "--hidden-import", "click",
        "--hidden-import", "pystray",
        "--hidden-import", "PIL",
        "--hidden-import", "requests",
        "--hidden-import", "tubi_scraper",
        "--hidden-import", "server",
        "tray.py",
    ]

    print("Running PyInstaller...")
    print(" ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=HERE)

    if result.returncode != 0:
        print(f"\nBuild failed: PyInstaller exited with code {result.returncode}. Check output above.")
        return 1

    if not os.path.exists(EXE_PATH):
        print(f"\nBuild failed: {EXE_PATH} was not created.")
        if os.name != "nt":
            print("PyInstaller only produces a Windows .exe when it runs on Windows.")
        return 1

    size_mb = os.path.getsize(EXE_PATH) / 1024 / 1024
    print("\nBuild successful!")
    print(f"   {EXE_PATH}  ({size_mb:.1f} MB)")
    print("\nDistribute just TubiShift.exe. Users double-click to run.")
    print("tubishift.db and cookies.txt will be created in %APPDATA%\\TubiShift\\ on first run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
