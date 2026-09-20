import os
import sys
import time
import subprocess
import threading
import webbrowser

# Настройка рабочих директорий для PyInstaller
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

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
    """Список путей к популярным Chromium-браузерам на Windows"""
    local = os.environ.get("LOCALAPPDATA", "")
    prog = os.environ.get("ProgramFiles", "C:\\Program Files")
    prog86 = os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")

    candidates = [
        # Google Chrome
        os.path.join(prog, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(prog86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
        # Яндекс Браузер
        os.path.join(local, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        os.path.join(prog, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        os.path.join(prog86, "Yandex", "YandexBrowser", "Application", "browser.exe"),
        # Brave Browser
        os.path.join(prog, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        # Opera / Opera GX
        os.path.join(local, "Programs", "Opera", "launcher.exe"),
        os.path.join(local, "Programs", "Opera GX", "launcher.exe"),
        # Microsoft Edge (на случай если где-то остался)
        os.path.join(prog86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(prog, "Microsoft", "Edge", "Application", "msedge.exe")
    ]
    return [p for p in candidates if os.path.exists(p)]

def launch_app():
    # Даем серверу долю секунды на инициализацию порта
    time.sleep(0.5)

    browsers = get_chromium_browsers()
    app_args = [f"--app={URL}", "--window-size=1320,880"]

    if browsers:
        browser_exe = browsers[0]
        # Запускаем браузер в режиме отдельного изолированного окна
        proc = subprocess.Popen([browser_exe] + app_args)
        proc.wait()
    else:
        # Если ни один Chromium не найден — открываем системный браузер по умолчанию
        webbrowser.open(URL)
        # Держим процесс активным
        while True:
            time.sleep(1)

if __name__ == "__main__":
    # 1. Запуск бэкенда в фоновом потоке
    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()

    # 2. Запуск интерфейса (при закрытии окна браузера процесс сам завершится)
    launch_app()
    sys.exit(0)
