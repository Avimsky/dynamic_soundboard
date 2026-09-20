import os
import sys
import threading
import time
import webview
from server import HTTPServer, MultiDeckServer

PORT = 8000

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(BASE_DIR)

def start_server():
    try:
        server = HTTPServer(("127.0.0.1", PORT), MultiDeckServer)
        server.serve_forever()
    except Exception as e:
        print(f"Server error: {e}")

if __name__ == "__main__":
    t = threading.Thread(target=start_server, daemon=True)
    t.start()
    time.sleep(0.4)

    window = webview.create_window(
        title="Dynamic Soundboard",
        url=f"http://127.0.0.1:{PORT}",
        width=1320,
        height=880,
        min_size=(960, 640),
        background_color="#0d0d11"
    )

    webview.start()
    sys.exit(0)
