"""
smoke_test.py — checks that a built TubiShift binary actually starts and serves

    python smoke_test.py dist/TubiShift.exe

A successful PyInstaller run does not prove this: a missing module or a syntax
error in server.py still builds. The app runs against a temporary data folder,
so your own channel and cookies are not touched. Quit TubiShift first, because
the test needs port 5000.
"""

import ctypes
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:5000"
STARTUP_TIMEOUT_SECS = 60
TRAY_SETTLE_SECS = 5    # tray.py creates its icon 1.2s after starting the server


class SmokeTestError(Exception):
    pass


def fetch(path: str) -> bytes:
    # The empty ProxyHandler keeps localhost requests away from HTTP_PROXY
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(BASE_URL + path, timeout=5) as resp:
        return resp.read()


def port_in_use() -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", 5000)) == 0


def tray_window_exists() -> bool:
    """Windows only: look for the hidden window that pystray creates for the icon."""
    from ctypes import wintypes
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        name = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(wintypes.HWND(hwnd), name, len(name))
        # pystray names the class "<icon name><id>SystemTrayIcon"
        if name.value.startswith("TubiShift") and name.value.endswith("SystemTrayIcon"):
            found.append(hwnd)
        return True

    ctypes.windll.user32.EnumWindows(visit, 0)
    return bool(found)


def prepare_data_dir(home: Path, marker: str) -> dict:
    """Create an isolated data folder and return the environment that selects it."""
    data_dir = home / ("TubiShift" if os.name == "nt" else ".tubishift")
    data_dir.mkdir()
    # The marker proves that the answers come from this process and not from
    # another copy of the app. Having a cookies.txt also stops the app from
    # reading browser cookies and from printing its login banner, whose
    # box-drawing characters crash it when stdout is a cp1252 log file.
    (data_dir / "cookies.txt").write_text(f"{marker}=1", encoding="ascii")
    # The temp variables cover PyInstaller's unpacked files, which a killed app leaves behind
    names = ["APPDATA", "LOCALAPPDATA", "HOME", "TEMP", "TMP", "TMPDIR"]
    return {**os.environ, **dict.fromkeys(names, str(home))}


def check_app_healthy(proc: subprocess.Popen, log_path: Path):
    # A crash in the server thread or the tray does not always end the process
    if proc.poll() is not None:
        raise SmokeTestError(f"app exited with code {proc.returncode}")
    if b"Traceback (most recent call last)" in log_path.read_bytes():
        raise SmokeTestError("app logged an exception")


def wait_for_server(proc: subprocess.Popen, log_path: Path, marker: str):
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECS
    while time.monotonic() < deadline:
        check_app_healthy(proc, log_path)
        try:
            status = json.loads(fetch("/api/auth/status"))
        except OSError:
            time.sleep(0.5)
            continue
        if marker not in status["cookie_names"]:
            raise SmokeTestError("port 5000 was answered by a different copy of TubiShift")
        return
    raise SmokeTestError(f"server did not answer within {STARTUP_TIMEOUT_SECS}s")


def check_responses():
    if fetch("/") != (HERE / "static" / "index.html").read_bytes():
        raise SmokeTestError("dashboard does not match static/index.html")

    if json.loads(fetch("/api/channel")) != {}:
        raise SmokeTestError("a new database should have an empty channel")

    ext_dir = HERE / "tubishift-extension"
    expected = {
        f"tubishift-extension/{f.relative_to(ext_dir).as_posix()}": f.read_bytes()
        for f in ext_dir.rglob("*") if f.is_file() and not f.name.startswith(".")
    }
    with zipfile.ZipFile(io.BytesIO(fetch("/api/extension/download"))) as zf:
        actual = {name: zf.read(name) for name in zf.namelist()}
    if actual != expected:
        raise SmokeTestError("extension download does not match tubishift-extension/")


def stop(proc: subprocess.Popen):
    # A onefile binary is a parent and a child process, and the child is the server
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait(timeout=10)


def run(binary: Path):
    if port_in_use():
        raise SmokeTestError("port 5000 is already in use, quit TubiShift and try again")
    if os.name == "nt" and tray_window_exists():
        raise SmokeTestError("TubiShift is already running, quit it and try again")

    marker = f"smoke-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        log_path = Path(tmp) / "app.log"
        env = prepare_data_dir(Path(tmp), marker)
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(
                [str(binary), "--silent"], env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt",
            )
        try:
            wait_for_server(proc, log_path, marker)
            check_responses()
            time.sleep(TRAY_SETTLE_SECS)
            check_app_healthy(proc, log_path)
            # tray.py keeps serving without an icon if pystray cannot be imported,
            # which would leave users no way to open or quit the app
            if os.name == "nt" and not tray_window_exists():
                raise SmokeTestError("server is running but there is no tray icon")
        finally:
            stop(proc)
            print("--- app output ---")
            print(log_path.read_bytes().decode("utf-8", "replace") or "(none)")
            print("------------------")


def main() -> int:
    # Redirected output on Windows is usually cp1252, which cannot print every character
    sys.stdout.reconfigure(errors="backslashreplace")

    if len(sys.argv) != 2:
        print("Usage: python smoke_test.py <path to TubiShift binary>")
        return 2
    binary = Path(sys.argv[1]).resolve()
    if not binary.is_file():
        print(f"Smoke test failed: {binary} does not exist")
        return 1
    try:
        run(binary)
    except (SmokeTestError, OSError) as e:
        print(f"Smoke test failed: {e}")
        return 1
    print("Smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
