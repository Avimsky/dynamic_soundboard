import os
import sys
import time
import subprocess
import threading
import webbrowser

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

# Добавляем базовый каталог в PATH, чтобы server.py всегда видел локальный ffprobe.exe
os.environ["PATH"] = BASE_DIR + os.pathsep + os.environ.get("PATH", "")

from server import HTTPServer, MultiDeckServer

PORT = 8000
URL = f"http://127.0.0.1:{PORT}"

def start_server():
    try:
        httpd = HTTPServer(("127.0.0.1", PORT), MultiDeckServer)
        httpd.serve_forever()
    except Exception as e:
        print(f"Server error: {e}")

def get_chromium_browsers():
    local = os.environ.get("LOCALAPPDATA", "")
    prog = os.environ.get("ProgramFiles", "C:\\Program Files")
    prog86 = os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")

    candidates = [
        # Яндекс Браузер
        os.path.join(local, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        os.path.join(prog, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        os.path.join(prog86, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        # Google Chrome
        os.path.join(prog, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(prog86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
        # Brave Browser
        os.path.join(prog, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        # Opera / Opera GX
        os.path.join(local, "Programs", "Opera", "launcher.exe"),
        os.path.join(local, "Programs", "Opera GX", "launcher.exe"),
        # Microsoft Edge (если вдруг остался)
        os.path.join(prog86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(prog, "Microsoft", "Edge", "Application", "msedge.exe")
    ]
    return [p for p in candidates if os.path.exists(p)]

def launch_window():
    time.sleep(0.5)
    browsers = get_chromium_browsers()
    app_args = [f"--app={URL}", "--window-size=1320,880"]

    if browsers:
        browser_exe = browsers[0]
        proc = subprocess.Popen([browser_exe] + app_args)
        proc.wait()
    else:
        webbrowser.open(URL)
        while True:
            time.sleep(1)

if __name__ == "__main__":
    t = threading.Thread(target=start_server, daemon=True)
    t.start()
    launch_window()
    sys.exit(0)
