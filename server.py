import os
import sys
import json
import time
import threading
import urllib.parse
import unicodedata
import subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PORT = 8000

# Определение базовой папки: рядом с .exe при сборке или рядом со скриптом
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

LIBRARY_DIR = os.path.join(BASE_DIR, "library")
CONFIG_FILE = os.path.join(LIBRARY_DIR, "config.json")
os.makedirs(LIBRARY_DIR, exist_ok=True)

def norm(text):
    return unicodedata.normalize("NFC", text).strip().lower() if text else ""

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "order": [],
        "folder_decks": {},
        "decks": {"A": {"volume": 0.7}, "B": {"volume": 0.7}, "C": {"volume": 0.7}},
        "deck_folders": {"A": [], "B": [], "C": []},
        "durations": {},
        "favorites": []
    }

def get_embedded_cover(audio_path):
    try:
        with open(audio_path, 'rb') as f:
            data = f.read(1024 * 1024 * 12)
            start = data.find(b'\xff\xd8\xff')
            if start != -1:
                end = data.find(b'\xff\xd9', start)
                if end != -1 and (end - start) > 2048:
                    return data[start:end+2], 'image/jpeg'
            start = data.find(b'\x89PNG\r\n\x1a\n')
            if start != -1:
                end = data.find(b'IEND\xaeB`\x82', start)
                if end != -1:
                    return data[start:end+8], 'image/png'
    except Exception:
        pass
    return None, None

def get_library_data():
    config = load_config()
    durations = config.get("durations", {})
    folders = {}

    if os.path.exists(LIBRARY_DIR):
        audio_exts = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}
        img_exts = {".jpg", ".jpeg", ".png", ".webp"}

        for entry in sorted(os.listdir(LIBRARY_DIR)):
            full_entry_path = os.path.join(LIBRARY_DIR, entry)
            if os.path.isdir(full_entry_path) and not entry.startswith("."):
                folder_name = entry
                folders[folder_name] = []
                try:
                    all_files = sorted(os.listdir(full_entry_path))
                except Exception:
                    continue

                img_dict = {}
                folder_default_cover = None

                for f in all_files:
                    f_base, f_ext = os.path.splitext(f)
                    if f_ext.lower() in img_exts:
                        nb = norm(f_base)
                        img_dict[nb] = f
                        if nb in ("cover", "folder", "album", "front", norm(folder_name)):
                            folder_default_cover = f

                for file in all_files:
                    base_name, ext = os.path.splitext(file)
                    if ext.lower() in audio_exts:
                        n_audio = norm(base_name)
                        enc_folder = urllib.parse.quote(folder_name)
                        enc_file = urllib.parse.quote(file)
                        rel_url = f"/library/{enc_folder}/{enc_file}"
                        raw_key = f"/library/{folder_name}/{file}"
                        dur = durations.get(raw_key, durations.get(rel_url, 0))

                        matched_img = img_dict.get(n_audio)
                        if not matched_img:
                            for img_norm, real_img in img_dict.items():
                                if (img_norm in n_audio) or (n_audio in img_norm):
                                    matched_img = real_img
                                    break

                        if not matched_img and folder_default_cover:
                            matched_img = folder_default_cover

                        if matched_img:
                            cover_url = f"/library/{enc_folder}/{urllib.parse.quote(matched_img)}"
                        else:
                            full_file_path = os.path.join(full_entry_path, file).replace("\\", "/")
                            cover_url = f"/api/cover?path={urllib.parse.quote(full_file_path)}"

                        folders[folder_name].append({
                            "title": base_name,
                            "file": file,
                            "folder": folder_name,
                            "url": rel_url,
                            "cover": cover_url,
                            "duration": dur
                        })

    return {"config": config, "folders": folders, "categories": folders}

def open_folder_in_os(path):
    if not os.path.exists(path):
        return
    if sys.platform == "darwin":
        subprocess.run(["open", path])
    elif sys.platform == "win32":
        subprocess.run(["explorer", os.path.normpath(path)])

class MultiDeckServer(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def translate_path(self, path):
        clean_path = urllib.parse.unquote(path.split('?', 1)[0].split('#', 1)[0])
        if clean_path in ('/', '/index.html'):
            return os.path.join(BASE_DIR, "index.html")
        if clean_path.startswith("/library/"):
            sub_path = clean_path[len("/library/"):].lstrip("/")
            return os.path.join(LIBRARY_DIR, sub_path)
        return super().translate_path(path)

    def do_GET(self):
        clean_path = self.path.split('?', 1)[0]

        if clean_path == "/api/cover":
            query = urllib.parse.urlparse(self.path).query
            file_path = urllib.parse.parse_qs(query).get('path', [None])[0]
            if file_path and os.path.exists(file_path):
                img_data, mime = get_embedded_cover(file_path)
                if img_data:
                    self.send_response(200)
                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Length", str(len(img_data)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(img_data)
                    return
            self.send_response(404)
            self.end_headers()
            return

        if clean_path in ("/api/library", "/api/tracks"):
            data = get_library_data()
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        return super().do_GET()

    def do_POST(self):
        clean_path = self.path.split('?', 1)[0]

        if clean_path == "/api/open_folder":
            open_folder_in_os(LIBRARY_DIR)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        if clean_path == "/api/shutdown":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status":"shutting_down"}')
            def delayed_exit():
                time.sleep(0.5)
                os._exit(0)
            threading.Thread(target=delayed_exit, daemon=True).start()
            return

        if clean_path in ("/api/save_config", "/api/config"):
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                new_cfg = json.loads(body.decode('utf-8'))
                cur_cfg = load_config()
                cur_cfg.update(new_cfg)
                with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                    json.dump(cur_cfg, f, ensure_ascii=False, indent=2)
                resp = json.dumps({"status": "ok"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(e).encode("utf-8"))
                return

        return super().do_POST()

if __name__ == "__main__":
    os.chdir(BASE_DIR)
    print(f"Сервер запущен: http://127.0.0.1:{PORT}")
    print(f"Папка библиотеки: {LIBRARY_DIR}")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), MultiDeckServer)
    server.serve_forever()
