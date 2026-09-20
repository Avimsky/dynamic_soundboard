import os
import json
import urllib.parse
import subprocess
import shutil
import platform
import threading
from http.server import SimpleHTTPRequestHandler, HTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LIBRARY_DIR = os.path.join(BASE_DIR, "library")
CONFIG_FILE = os.path.join(LIBRARY_DIR, "config.json")

os.makedirs(LIBRARY_DIR, exist_ok=True)

FFPROBE_BIN = shutil.which("ffprobe")
if not FFPROBE_BIN:
    for candidate in [
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/usr/bin/ffprobe",
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"C:\Program Files\ffmpeg\bin\ffprobe.exe"
    ]:
        if os.path.exists(candidate):
            FFPROBE_BIN = candidate
            break

DEFAULT_CONFIG = {
    "order": {},
    "favorites": [], # Список ключей "folder/filename"
    "deck_folders": {"A": [], "B": [], "C": []},
    "decks": {
        "A": {"volume": 0.8, "autoplay": True},
        "B": {"volume": 0.5, "autoplay": True},
        "C": {"volume": 0.4, "autoplay": False}
    },
    "durations": {}
}

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                for k, v in DEFAULT_CONFIG.items():
                    if k not in data:
                        data[k] = v
                return data
        except Exception:
            pass
    return DEFAULT_CONFIG

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def probe_duration(file_path):
    if not FFPROBE_BIN:
        return 0.0
    try:
        cmd = [
            FFPROBE_BIN, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
        return float(res.stdout.strip())
    except Exception:
        return 0.0

http_server_instance = None

class MultiDeckServer(SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/api/library":
            cfg = load_config()
            durations = cfg.get("durations", {})
            durations_modified = False

            data = {"folders": {}, "config": cfg}
            
            if os.path.exists(LIBRARY_DIR):
                for folder in sorted(os.listdir(LIBRARY_DIR)):
                    folder_path = os.path.join(LIBRARY_DIR, folder)
                    if os.path.isdir(folder_path) and not folder.startswith('.'):
                        files = os.listdir(folder_path)
                        audio_files = [
                            f for f in files
                            if f.lower().endswith(('.mp3', '.wav', '.m4a', '.ogg', '.flac'))
                            and not f.startswith('.')
                        ]
                        
                        track_items = []
                        saved_order = cfg.get("order", {}).get(folder, [])
                        
                        for a in audio_files:
                            cache_key = f"{folder}/{a}"
                            if cache_key in durations:
                                dur = durations[cache_key]
                            else:
                                full_path = os.path.join(folder_path, a)
                                dur = probe_duration(full_path)
                                if dur > 0:
                                    durations[cache_key] = dur
                                    durations_modified = True

                            base_name = os.path.splitext(a)[0]
                            cover = None
                            for ext in ['.jpg', '.jpeg', '.png', '.webp']:
                                if f"{base_name}{ext}" in files:
                                    cover = f"/library/{urllib.parse.quote(folder)}/{urllib.parse.quote(base_name + ext)}"
                                    break
                            if not cover and "cover.jpg" in files:
                                cover = f"/library/{urllib.parse.quote(folder)}/cover.jpg"
                            
                            track_items.append({
                                "file": a,
                                "folder": folder,
                                "title": base_name,
                                "cover": cover,
                                "duration": dur
                            })

                        if saved_order:
                            order_map = {name: idx for idx, name in enumerate(saved_order)}
                            track_items.sort(key=lambda x: order_map.get(x["file"], 9999))

                        data["folders"][folder] = track_items

            if durations_modified:
                cfg["durations"] = durations
                save_config(cfg)

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        else:
            super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        if parsed.path == "/api/shutdown":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Server stopped")
            
            def kill_server():
                global http_server_instance
                if http_server_instance:
                    http_server_instance.shutdown()
                os._exit(0)

            threading.Timer(0.4, kill_server).start()
            return

        elif parsed.path == "/api/open_folder":
            current_os = platform.system()
            if current_os == "Windows":
                os.startfile(LIBRARY_DIR)
            elif current_os == "Darwin":
                subprocess.run(["open", LIBRARY_DIR])
            else:
                subprocess.run(["xdg-open", LIBRARY_DIR])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        elif parsed.path == "/api/save_config":
            cfg_update = json.loads(body.decode("utf-8"))
            cfg = load_config()
            cfg.update(cfg_update)
            save_config(cfg)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        elif parsed.path == "/api/create_folder":
            req = json.loads(body.decode("utf-8"))
            folder_name = req.get("name", "").strip()
            if folder_name:
                os.makedirs(os.path.join(LIBRARY_DIR, folder_name), exist_ok=True)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
            else:
                self.send_response(400)
                self.end_headers()

        elif parsed.path.startswith("/api/upload"):
            query = urllib.parse.parse_qs(parsed.query)
            folder = query.get("folder", [""])[0]
            filename = urllib.parse.unquote(query.get("filename", ["audio.mp3"])[0])
            
            target_dir = os.path.join(LIBRARY_DIR, folder)
            os.makedirs(target_dir, exist_ok=True)
            with open(os.path.join(target_dir, filename), "wb") as f:
                f.write(body)

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

print(f"Сервер запущен: http://localhost:8000 (ffprobe: {FFPROBE_BIN or 'НЕ НАЙДЕН'})")
http_server_instance = HTTPServer(("", 8000), MultiDeckServer)
http_server_instance.serve_forever()
