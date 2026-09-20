import os
import sys
import threading
import time

# Корректные пути к ресурсам для PyInstaller
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

from server import HTTPServer, MultiDeckServer

PORT = 8000

def run_server():
    try:
        httpd = HTTPServer(("127.0.0.1", PORT), MultiDeckServer)
        httpd.serve_forever()
    except Exception as e:
        print(f"Server error: {e}")

if __name__ == "__main__":
    # Запускаем локальный HTTP-сервер в фоновом потоке
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    time.sleep(0.4)

    # Импортируем Qt только внутри main
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView

    app = QApplication(sys.argv)
    app.setApplicationName("Dynamic Soundboard")

    # Создаем нативное окно с встроенным Chromium
    view = QWebEngineView()
    view.setWindowTitle("Dynamic Soundboard")
    view.resize(1320, 880)
    
    # Тёмный цвет фона до загрузки страницы
    view.setStyleSheet("background-color: #0d0d11;")
    
    # Загружаем наш локальный сервер
    view.load(QUrl(f"http://127.0.0.1:{PORT}"))
    view.show()

    sys.exit(app.exec())
