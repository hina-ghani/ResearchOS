"""Starts the app. Run it with:  python start.py

The first time, it makes a private folder (.venv) for the app's packages and downloads them (about 50 MB).
After that it starts in a few seconds and opens your browser.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import venv
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
WANTED = HERE / "requirements.txt"
INSTALLED = VENV / "installed.txt"            # a copy of requirements.txt, made when the install succeeded


def stop(message):
    print("\n" + message + "\n")
    raise SystemExit(1)


def check_python():
    """Some packages have no version for the very newest Python yet, so look for one that works."""
    if not (3, 12) <= sys.version_info[:2] <= (3, 14):
        for version in ("3.13", "3.14", "3.12"):
            command = ["py", f"-{version}"] if os.name == "nt" else [f"python{version}"]
            if shutil.which(command[0]) and subprocess.run([*command, "--version"], capture_output=True).returncode == 0:
                raise SystemExit(subprocess.run([*command, __file__, *sys.argv[1:]]).returncode)
        stop(f"This app needs Python 3.12, 3.13 or 3.14. You are using {sys.version.split()[0]}.\n"
             "On Windows, type this and press Enter, then start the app again:\n\n    py install 3.13\n\n"
             "If that does not work, install Python 3.13 from https://www.python.org/downloads/windows/")
    if not (HERE / "models" / "meaning.onnx").exists():
        stop("The models folder is missing or incomplete. Unzip the whole project again and run start.py from inside it.")


def install():
    if INSTALLED.exists() and INSTALLED.read_text() == WANTED.read_text():
        return
    print("Setting up for the first time. This needs the internet and takes a minute or two.")
    if not PYTHON.exists():
        venv.create(VENV, with_pip=True)
    result = subprocess.run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(WANTED)])
    if result.returncode:
        stop("The packages could not be installed. Check your internet connection, then run start.py again.")
    if subprocess.run([str(PYTHON), "-c", "import onnxruntime"], capture_output=True).returncode:
        stop("Windows is missing a part from Microsoft that the search models need (Visual C++ Redistributable).\n"
             "Download and install it from  https://aka.ms/vc14/vc_redist.x64.exe  and then start the app again."
             if os.name == "nt" else "The package onnxruntime does not start on this computer.")
    INSTALLED.write_text(WANTED.read_text())


def free_port():
    """8000 if nobody is using it and the computer allows it, otherwise the next number that works."""
    for port in range(8000, 8020):
        with socket.socket() as visitor, socket.socket() as owner:
            visitor.settimeout(0.5)
            if os.name != "nt":
                owner.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                if visitor.connect_ex(("127.0.0.1", port)):      # nobody answers there
                    owner.bind(("127.0.0.1", port))              # and we may use it (Windows keeps some ports for itself)
                    return port
            except OSError:
                pass
    stop("Ports 8000 to 8019 are all in use. Close other programs or restart the computer.")


def open_browser(address):
    for _ in range(120):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", int(address.rsplit(":", 1)[1]))) == 0:
                webbrowser.open(address)
                return
        time.sleep(0.5)


def main():
    check_python()
    os.chdir(HERE)
    install()
    if not (HERE / ".env").exists():
        shutil.copy(HERE / ".env.example", HERE / ".env")
    port = free_port()
    address = f"http://127.0.0.1:{port}"
    print(f"\nThe app is running at {address}\nKeep this window open while you use it. Press Ctrl+C to stop.\n")
    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_browser, args=(address,), daemon=True).start()
    try:
        subprocess.run([str(PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"])
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
