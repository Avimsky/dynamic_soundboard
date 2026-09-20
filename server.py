import os
import sys
import json
import shutil
import subprocess
from http.server import HTTPServer, SimpleHTTPRequestHandler

PORT = 8000

# Определяем базовую директорию (рядом со скриптом или скомпилированным exe)
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

LIBRARY_DIR = os.path.join(BASE_DIR, "library")

# Поиск ffprobe: 1) рядом с программой (ffprobe.exe на Windows), 2) в PATH, 3) brew
local_ffprobe = os.path.join(BASE_DIR, "ffprobe.exe" if sys.platform == "win32" else "ffprobe")
if os.path.exists(local_ffprobe):
    FFPROBE_BIN = local_ffprobe
elif shutil.which("ffprobe"):
    FFPROBE_BIN = shutil.which("ffprobe")
elif os.path.exists("/opt/homebrew/bin/ffprobe"):
    FFPROBE_BIN = "/opt/homebrew/bin/ffprobe"
else:
    FFPROBE_BIN = None

def get_track_duration(file_path):
    if not FFPROBE_BIN:
        return 0
    try:
        cmd = [
            FFPROBE_BIN, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return float(res.stdout.strip())
    except Exception:
        return 0

class MultiDeckServer(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        clean_path = path.split('?', 1)[0].split('#', 1)[0]
        if clean_path in ('/', '/index.html'):
            return os.path.join(BASE_DIR, "index.html")
        return super().translate_path(path)

    def do_GET(self):
        clean_path = self.path.split('?', 1)[0]
        if clean_path == "/api/tracks":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            tracks = []
            if os.path.exists(LIBRARY_DIR):
                valid_exts = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}
                for root, _, files in os.walk(LIBRARY_DIR):
                    for file in files:
                        ext = os.path.splitext(file)[1].lower()
                        if ext in valid_exts:
                            full_path = os.path.join(root, file)
                            rel_path = os.path.relpath(full_path, BASE_DIR).replace("\\", "/")
                            category = os.path.basename(root) if root != LIBRARY_DIR else "Общее"
                            dur = get_track_duration(full_path)
                            tracks.append({
                                "name": os.path.splitext(file)[0],
                                "url": "/" + rel_path,
                                "category": category,
                                "duration": dur
                            })

            self.wfile.write(json.dumps(tracks, ensure_ascii=False).encode("utf-8"))
            return

        return super().do_GET()

def run_multideck_server():
    os.chdir(BASE_DIR)
    os.makedirs(LIBRARY_DIR, exist_ok=True)
    server = HTTPServer(("127.0.0.1", PORT), MultiDeckServer)
    server.serve_forever()

if __name__ == "__main__":
    run_multideck_server()
