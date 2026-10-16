import sys
import os
import subprocess

# 1. Защита от падения print() в PyInstaller --windowed на Windows
if sys.platform == "win32" and getattr(sys, 'frozen', False):
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w', encoding='utf-8')

# 2. Флаг полного сокрытия консольных окон на Windows
SUBPROCESS_KWARGS = {}
if sys.platform == "win32":
    SUBPROCESS_KWARGS["creationflags"] = subprocess.CREATE_NO_WINDOW

import webbrowser
import json
import time
import shutil
import threading
import urllib.parse
import unicodedata
import re
import uuid
import signal
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PORT = 8000

if getattr(sys, 'frozen', False):
    BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

USER_MUSIC = os.path.join(os.path.expanduser("~"), "Music")
DATA_DIR = os.path.join(USER_MUSIC, "DynamicSoundboard")
LIBRARY_DIR = os.path.join(DATA_DIR, "library")
TOOLS_DIR = os.path.join(DATA_DIR, "bin")
USER_COOKIE_FILE = os.path.join(DATA_DIR, "user_cookies.txt")

os.makedirs(LIBRARY_DIR, exist_ok=True)
os.makedirs(TOOLS_DIR, exist_ok=True)

# Кроссплатформенная настройка PATH
EXTRA_PATHS = [TOOLS_DIR]
if sys.platform != "win32":
    EXTRA_PATHS.extend([
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        os.path.expanduser("~/.local/bin")
    ])
EXTRA_PATHS.append(BASE_DIR)

current_path = os.environ.get("PATH", "")
path_sep = os.pathsep
os.environ["PATH"] = path_sep.join(EXTRA_PATHS) + (f"{path_sep}{current_path}" if current_path else "")

# Мягкая миграция из локальной папки при первом старте
local_lib = os.path.join(BASE_DIR, "library")
if os.path.exists(local_lib) and os.path.abspath(local_lib) != os.path.abspath(LIBRARY_DIR):
    try:
        shutil.copytree(local_lib, LIBRARY_DIR, dirs_exist_ok=True)
    except Exception:
        pass

# Расположение конфигурации строго в DATA_DIR по спецификации AGENTS.md
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
OLD_CONFIG_FILE = os.path.join(LIBRARY_DIR, "config.json")
if not os.path.exists(CONFIG_FILE) and os.path.exists(OLD_CONFIG_FILE):
    try:
        shutil.move(OLD_CONFIG_FILE, CONFIG_FILE)
    except Exception:
        pass

config_lock = threading.RLock()

def is_safe_library_path(target_path, base_dir=LIBRARY_DIR):
    try:
        target_abs = os.path.abspath(target_path)
        base_abs = os.path.abspath(base_dir)
        return os.path.commonpath([target_abs, base_abs]) == base_abs
    except Exception:
        return False


def resolve_binary(bin_name):
    target = os.path.join(TOOLS_DIR, f"{bin_name}.exe" if sys.platform == "win32" else bin_name)
    if os.path.exists(target) and (sys.platform == "win32" or os.access(target, os.X_OK)):
        return target
    base_target = os.path.join(BASE_DIR, f"{bin_name}.exe" if sys.platform == "win32" else bin_name)
    if os.path.exists(base_target) and (sys.platform == "win32" or os.access(base_target, os.X_OK)):
        return base_target
    found = shutil.which(bin_name)
    if found:
        return found
    if sys.platform != "win32":
        for p in ["/opt/homebrew/bin", "/usr/local/bin"]:
            candidate = os.path.join(p, bin_name)
            if os.path.exists(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None

def find_ffprobe():
    return resolve_binary("ffprobe")

def find_ytdlp():
    return resolve_binary("yt-dlp")

def find_ffmpeg():
    return resolve_binary("ffmpeg")

FFPROBE_BIN = find_ffprobe()
YTDL_BIN = find_ytdlp()

def get_binary_version(binary_path, arg="--version"):
    if not binary_path:
        return ""
    try:
        res = subprocess.run([binary_path, arg], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4, **SUBPROCESS_KWARGS)
        out = (res.stdout or res.stderr).strip().splitlines()
        return out[0][:40] if out else ""
    except Exception:
        return ""

def extract_single_track_url(raw_url):
    try:
        parsed = urllib.parse.urlparse(raw_url.strip())
        qs = urllib.parse.parse_qs(parsed.query)
        if 'v' in qs:
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}?v={qs['v'][0]}"
        if 'youtu.be' in parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    except Exception:
        pass
    return re.sub(r'[?&](list|index|t)=[^&]+', '', raw_url.strip())

TOOLS_INSTALL_STATE = {
    "active": False,
    "status": "idle",
    "message": ""
}
tools_lock = threading.Lock()

def kill_process_tree(proc):
    if not proc:
        return
    try:
        if proc.poll() is not None:
            return
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **SUBPROCESS_KWARGS)
        else:
            try:
                pgid = os.getpgid(proc.pid)
                os.killpg(pgid, signal.SIGTERM)
                time.sleep(0.2)
                if proc.poll() is None:
                    os.killpg(pgid, signal.SIGKILL)
            except Exception:
                proc.terminate()
                time.sleep(0.2)
                if proc.poll() is None:
                    proc.kill()
    except Exception:
        pass

def mark_executable(p):
    if sys.platform != "win32" and os.path.exists(p):
        try:
            os.chmod(p, 0o755)
            if sys.platform == "darwin":
                subprocess.run(["xattr", "-d", "com.apple.quarantine", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

def check_tools_installed():
    ytdl_p = find_ytdlp()
    ff_p = find_ffmpeg()
    probe_p = find_ffprobe()
    return {
        "ready": bool(ytdl_p and (ff_p or probe_p)),
        "ytdlp": bool(ytdl_p),
        "ytdlp_path": ytdl_p or "",
        "ytdlp_version": get_binary_version(ytdl_p) if ytdl_p else "",
        "ffmpeg": bool(ff_p),
        "ffmpeg_path": ff_p or "",
        "ffmpeg_version": get_binary_version(ff_p, "-version") if ff_p else "",
        "ffprobe": bool(probe_p),
        "ffprobe_path": probe_p or "",
        "has_custom_cookies": os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0
    }

def run_tools_installer():
    import ssl
    import urllib.request
    import zipfile

    global TOOLS_INSTALL_STATE
    with tools_lock:
        TOOLS_INSTALL_STATE["active"] = True
        TOOLS_INSTALL_STATE["status"] = "installing"
        TOOLS_INSTALL_STATE["message"] = "Начало загрузки компонентов..."

    def download_file(url, target_path, label):
        with tools_lock:
            TOOLS_INSTALL_STATE["message"] = f"Загрузка {label}..."
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(target_path, 'wb') as out_f:
                shutil.copyfileobj(resp, out_f, length=64 * 1024)
        except Exception:
            insecure_ctx = ssl.create_default_context()
            insecure_ctx.check_hostname = False
            insecure_ctx.verify_mode = ssl.CERT_NONE
            with urllib.request.urlopen(req, context=insecure_ctx, timeout=120) as resp, open(target_path, 'wb') as out_f:
                shutil.copyfileobj(resp, out_f, length=64 * 1024)

    try:
        is_win = (sys.platform == "win32")
        ytdl_exe = "yt-dlp.exe" if is_win else "yt-dlp"
        ytdl_bin_path = os.path.join(TOOLS_DIR, ytdl_exe)

        if not os.path.exists(ytdl_bin_path):
            ytdl_url = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe" if is_win else "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos"
            download_file(ytdl_url, ytdl_bin_path, "yt-dlp")
            mark_executable(ytdl_bin_path)

        if is_win:
            ffmpeg_exe = os.path.join(TOOLS_DIR, "ffmpeg.exe")
            ffprobe_exe = os.path.join(TOOLS_DIR, "ffprobe.exe")
            if not os.path.exists(ffmpeg_exe) or not os.path.exists(ffprobe_exe):
                zip_path = os.path.join(TOOLS_DIR, "ffmpeg_win.zip")
                download_file("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", zip_path, "FFmpeg (Windows)")
                with zipfile.ZipFile(zip_path, 'r') as z:
                    for member in z.infolist():
                        bname = os.path.basename(member.filename).lower()
                        if bname in ("ffmpeg.exe", "ffprobe.exe"):
                            with z.open(member) as src, open(os.path.join(TOOLS_DIR, bname), "wb") as dst:
                                shutil.copyfileobj(src, dst)
                if os.path.exists(zip_path):
                    os.remove(zip_path)
        else:
            ffprobe_bin_path = os.path.join(TOOLS_DIR, "ffprobe")
            if not os.path.exists(ffprobe_bin_path):
                probe_zip = os.path.join(TOOLS_DIR, "ffprobe.zip")
                download_file("https://evermeet.cx/ffmpeg/getrelease/ffprobe/zip", probe_zip, "ffprobe")
                with zipfile.ZipFile(probe_zip, 'r') as z:
                    z.extractall(TOOLS_DIR)
                if os.path.exists(probe_zip):
                    os.remove(probe_zip)
                mark_executable(ffprobe_bin_path)

            ffmpeg_bin_path = os.path.join(TOOLS_DIR, "ffmpeg")
            if not os.path.exists(ffmpeg_bin_path):
                ffmpeg_zip = os.path.join(TOOLS_DIR, "ffmpeg.zip")
                download_file("https://evermeet.cx/ffmpeg/getrelease/ffmpeg/zip", ffmpeg_zip, "ffmpeg")
                with zipfile.ZipFile(ffmpeg_zip, 'r') as z:
                    z.extractall(TOOLS_DIR)
                if os.path.exists(ffmpeg_zip):
                    os.remove(ffmpeg_zip)
                mark_executable(ffmpeg_bin_path)

        global FFPROBE_BIN, YTDL_BIN
        FFPROBE_BIN = find_ffprobe()
        YTDL_BIN = find_ytdlp()

        with tools_lock:
            TOOLS_INSTALL_STATE["status"] = "success"
            TOOLS_INSTALL_STATE["message"] = "Утилиты успешно установлены!"
    except Exception as err:
        with tools_lock:
            TOOLS_INSTALL_STATE["status"] = "error"
            TOOLS_INSTALL_STATE["message"] = f"Ошибка: {err}"
    finally:
        with tools_lock:
            TOOLS_INSTALL_STATE["active"] = False

def run_ytdlp_update():
    global TOOLS_INSTALL_STATE
    binary = find_ytdlp()
    with tools_lock:
        TOOLS_INSTALL_STATE["active"] = True
        TOOLS_INSTALL_STATE["status"] = "updating"
        TOOLS_INSTALL_STATE["message"] = "Проверка обновлений yt-dlp..."

    try:
        if binary:
            res = subprocess.run([binary, "-U"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=40, **SUBPROCESS_KWARGS)
            msg = res.stdout.strip() or res.stderr.strip()
            with tools_lock:
                TOOLS_INSTALL_STATE["status"] = "success"
                TOOLS_INSTALL_STATE["message"] = msg.splitlines()[-1] if msg else "yt-dlp обновлен!"
        else:
            run_tools_installer()
    except Exception as e:
        with tools_lock:
            TOOLS_INSTALL_STATE["status"] = "error"
            TOOLS_INSTALL_STATE["message"] = f"Ошибка обновления: {e}"
    finally:
        with tools_lock:
            TOOLS_INSTALL_STATE["active"] = False

DOWNLOAD_TASKS = {}
DOWNLOAD_PROCESSES = {}
tasks_lock = threading.Lock()
download_pool = ThreadPoolExecutor(max_workers=3)

def humanize_ytdl_error(raw_err):
    low = raw_err.lower()
    if "confirm you're not a bot" in low or "sign in to confirm" in low:
        return "YouTube запросил подтверждение бота. Выберите ваш браузер в списке куки или загрузите cookies.txt через интерфейс."
    if "could not copy chrome cookie database" in low or ("cookie" in low and "locked" in low):
        return "База куки заблокирована Chrome на Windows. Загрузите cookies.txt через кнопку в панели или выберите Edge/Firefox."
    if "private video" in low:
        return "Видео приватное. Доступ ограничен автором."
    if "video unavailable" in low or "this video is unavailable" in low:
        return "Видео недоступно или ссылка указана с ошибкой."
    if "http error 429" in low:
        return "Слишком много запросов (HTTP 429). Подождите 1–2 минуты."
    clean = re.sub(r"^ERROR:\s*(\[.*?\]:\s*)?", "", raw_err).strip()
    return clean or raw_err

def execute_download_task(task_id, url, target_folder, browser, mode="single"):
    binary = find_ytdlp()
    if not binary:
        with tasks_lock:
            DOWNLOAD_TASKS[task_id].update({
                "status": "error",
                "message": "yt-dlp не найден! Нажмите 'Установить софт'."
            })
        return

    is_pure_playlist = ("/playlist?list=" in url) or ("list=" in url and "v=" not in url)
    is_playlist_job = (mode == "playlist") or (mode == "auto" and is_pure_playlist)

    target_clean = (target_folder or '').strip().lstrip('/\\')
    dest_folder = os.path.abspath(os.path.join(LIBRARY_DIR, target_clean)) if target_clean else os.path.join(LIBRARY_DIR, "_INCOMING")
    if not is_safe_library_path(dest_folder):
        dest_folder = os.path.join(LIBRARY_DIR, "_INCOMING")
    os.makedirs(dest_folder, exist_ok=True)

    if is_playlist_job:
        out_tmpl = os.path.join(dest_folder, "%(playlist_title,playlist)s", "%(title)s.%(ext)s")
        clean_url = url.split('&t=')[0].split('?t=')[0]
        cmd = [
            binary,
            clean_url,
            "--newline",
            "--yes-playlist",
            "--socket-timeout", "10",
            "-x", "--audio-format", "mp3", "--audio-quality", "0",
            "--write-thumbnail", "--convert-thumbnails", "jpg",
            "--embed-thumbnail", "--add-metadata",
            "--ignore-errors",
            "-o", out_tmpl
        ]
    else:
        out_tmpl = os.path.join(dest_folder, "%(title)s.%(ext)s")
        clean_url = extract_single_track_url(url)
        cmd = [
            binary,
            clean_url,
            "--newline",
            "--no-playlist",
            "--playlist-items", "1",
            "--socket-timeout", "10",
            "-x", "--audio-format", "mp3", "--audio-quality", "0",
            "--write-thumbnail", "--convert-thumbnails", "jpg",
            "--embed-thumbnail", "--add-metadata",
            "-o", out_tmpl
        ]

    # Разделение трёх независимых режимов:
    if browser == "file":
        if os.path.exists(USER_COOKIE_FILE):
            cmd.extend(["--cookies", USER_COOKIE_FILE])
        else:
            with tasks_lock:
                DOWNLOAD_TASKS[task_id].update({
                    "status": "error",
                    "message": "Файл cookies.txt не загружен! Нажмите кнопку 📄 Cookies в панели управления."
                })
            return
    elif browser in ("safari", "chrome", "firefox", "opera", "edge", "brave"):
        cmd.extend(["--cookies-from-browser", browser])

    with tasks_lock:
        DOWNLOAD_TASKS[task_id].update({
            "status": "downloading",
            "message": "Подключение к источнику...",
            "percent": 0
        })

    last_lines = []
    last_error_line = ""
    proc = None
    try:
        popen_kwargs = dict(SUBPROCESS_KWARGS)
        if sys.platform != "win32":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            **popen_kwargs
        )

        with tasks_lock:
            DOWNLOAD_PROCESSES[task_id] = proc

        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue

            last_lines.append(line)
            if len(last_lines) > 8:
                last_lines.pop(0)

            low = line.lower()
            if "error:" in low or "traceback" in low or "exception" in low:
                last_error_line = line

            with tasks_lock:
                if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                    kill_process_tree(proc)
                    break

            with tasks_lock:
                task = DOWNLOAD_TASKS.get(task_id)
                if not task or task.get("status") == "cancelled":
                    kill_process_tree(proc)
                    break

                pl_match = re.search(r"\[download\]\s+Downloading item\s+(\d+)\s+of\s+(\d+)", line)
                if pl_match:
                    task["item_curr"] = int(pl_match.group(1))
                    task["item_total"] = int(pl_match.group(2))
                    task["message"] = f"Трек {task['item_curr']}/{task['item_total']}..."

                pct_match = re.search(r"\[download\]\s+([\d\.]+)%", line)
                if pct_match:
                    task["percent"] = min(99, round(float(pct_match.group(1))))
                    speed_m = re.search(r"at\s+([\d\.]+[A-Za-z/]+)", line)
                    eta_m = re.search(r"ETA\s+([\d:]+)", line)
                    if speed_m:
                        task["speed"] = speed_m.group(1)
                    if eta_m:
                        task["eta"] = eta_m.group(1)
                    if task.get("item_total"):
                        task["message"] = f"Трек {task.get('item_curr', 1)}/{task['item_total']}: {task['percent']}% ({task.get('speed', '')})"
                    else:
                        task["message"] = f"Скачивание: {task['percent']}% ({task.get('speed', '')})"
                elif "[ExtractAudio]" in line or "Destination" in line:
                    task["status"] = "processing"
                    task["percent"] = 98
                    task["message"] = "Конвертация в MP3..."
                elif "[Thumbnails]" in line or "[EmbedThumbnail]" in line:
                    task["message"] = "Вшивание обложки..."

        proc.wait()

        with tasks_lock:
            task = DOWNLOAD_TASKS.get(task_id)
            if task and task.get("status") != "cancelled":
                if proc.returncode == 0:
                    task.update({
                        "status": "finished",
                        "percent": 100,
                        "message": "Успешно завершено!"
                    })
                else:
                    err_source = last_error_line or (last_lines[-1] if last_lines else "Сбой процесса")
                    human_err = humanize_ytdl_error(err_source)
                    task.update({
                        "status": "error",
                        "percent": 0,
                        "message": human_err
                    })
    except Exception as e:
        with tasks_lock:
            task = DOWNLOAD_TASKS.get(task_id)
            if task and task.get("status") != "cancelled":
                task.update({
                    "status": "error",
                    "percent": 0,
                    "message": f"Сбой: {e}"
                })
    finally:
        with tasks_lock:
            DOWNLOAD_PROCESSES.pop(task_id, None)
        threading.Thread(target=run_duration_scanner, daemon=True).start()

SCAN_STATE = {
    "active": False,
    "total": 0,
    "done": 0,
    "remaining": 0,
    "percent": 0,
    "current_file": "",
    "tool": "ffprobe" if FFPROBE_BIN else ("afinfo" if sys.platform == "darwin" else "none")
}
scan_lock = threading.Lock()

def norm(text):
    return unicodedata.normalize("NFC", text).strip().lower() if text else ""

def load_config():
    with config_lock:
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "order": [],
            "folder_decks": {},
            "decks": {
                "A": {"volume": 0.7},
                "B": {"volume": 0.7},
                "C": {"volume": 0.7},
                "D": {"volume": 0.7}
            },
            "deck_folders": {"A": [], "B": [], "C": [], "D": []},
            "durations": {},
            "favorites": []
        }

def save_config(cfg):
    with config_lock:
        try:
            tmp_file = f"{CONFIG_FILE}.tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, CONFIG_FILE)
        except Exception:
            pass

def probe_file_duration(filepath):
    probe_bin = find_ffprobe()
    if probe_bin:
        try:
            cmd = [
                probe_bin,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filepath
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5, **SUBPROCESS_KWARGS)
            val = res.stdout.strip()
            if val:
                return round(float(val))
        except Exception:
            pass

    if sys.platform == "darwin":
        try:
            res = subprocess.run(["afinfo", filepath], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
            for line in res.stdout.splitlines():
                if "duration" in line.lower():
                    parts = line.split(":")[-1].strip().split()
                    if parts:
                        return round(float(parts[0]))
        except Exception:
            pass

    return 0

def run_duration_scanner(force=False):
    global SCAN_STATE
    with scan_lock:
        if SCAN_STATE["active"]:
            return
        SCAN_STATE["active"] = True

    try:
        cfg = load_config()
        durations = cfg.get("durations", {})
        audio_exts = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}

        tasks = []
        for root, _, files in os.walk(LIBRARY_DIR):
            for f in sorted(files):
                _, ext = os.path.splitext(f)
                if ext.lower() in audio_exts:
                    rel_p = os.path.relpath(os.path.join(root, f), LIBRARY_DIR).replace("\\", "/")
                    key = f"/library/{rel_p}"
                    if force or key not in durations or durations[key] == 0:
                        tasks.append((os.path.join(root, f), key, f))

        total_files = len(tasks)
        SCAN_STATE["total"] = total_files
        SCAN_STATE["done"] = 0
        SCAN_STATE["remaining"] = total_files
        SCAN_STATE["percent"] = 100 if total_files == 0 else 0
        SCAN_STATE["current_file"] = ""

        if total_files == 0:
            SCAN_STATE["active"] = False
            return

        def process_one(task):
            filepath, key, filename = task
            SCAN_STATE["current_file"] = filename
            dur = probe_file_duration(filepath)
            with scan_lock:
                if dur > 0:
                    durations[key] = dur
                SCAN_STATE["done"] += 1
                done = SCAN_STATE["done"]
                SCAN_STATE["remaining"] = total_files - done
                SCAN_STATE["percent"] = round((done / total_files) * 100)

        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(process_one, tasks))

        fresh_cfg = load_config()
        fresh_cfg.setdefault("durations", {}).update(durations)
        save_config(fresh_cfg)
    finally:
        SCAN_STATE["active"] = False
        SCAN_STATE["current_file"] = ""
        SCAN_STATE["remaining"] = 0
        SCAN_STATE["percent"] = 100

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

def scan_audio_subfolder(sub_path, cat_name, playlist_name, durations):
    audio_exts = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}
    img_exts = {".jpg", ".jpeg", ".png", ".webp"}

    tracks = []
    cover_url = ""
    try:
        entries = sorted(os.listdir(sub_path))
    except Exception:
        return None

    for f in entries:
        base, ext = os.path.splitext(f)
        if ext.lower() in img_exts:
            enc_cat = urllib.parse.quote(cat_name)
            enc_pl = urllib.parse.quote(playlist_name)
            enc_f = urllib.parse.quote(f)
            cover_url = f"/library/{enc_cat}/{enc_pl}/{enc_f}"
            break

    for f in entries:
        base, ext = os.path.splitext(f)
        if ext.lower() in audio_exts:
            enc_cat = urllib.parse.quote(cat_name)
            enc_pl = urllib.parse.quote(playlist_name)
            enc_f = urllib.parse.quote(f)
            rel_url = f"/library/{enc_cat}/{enc_pl}/{enc_f}"
            raw_key = f"/library/{cat_name}/{playlist_name}/{f}"
            dur = durations.get(raw_key, durations.get(rel_url, 0))

            track_cover = cover_url
            if not track_cover:
                full_f_path = os.path.join(sub_path, f).replace("\\", "/")
                track_cover = f"/api/cover?path={urllib.parse.quote(full_f_path)}"

            tracks.append({
                "title": base,
                "file": f,
                "folder": f"{cat_name}/{playlist_name}",
                "url": rel_url,
                "cover": track_cover,
                "duration": dur
            })

    if not cover_url and tracks:
        cover_url = tracks[0]["cover"]

    return {
        "type": "playlist",
        "title": playlist_name,
        "folder": cat_name,
        "playlist_name": playlist_name,
        "cover": cover_url or "",
        "track_count": len(tracks),
        "tracks": tracks
    }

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

                for item in all_files:
                    sub_item_path = os.path.join(full_entry_path, item)

                    if os.path.isdir(sub_item_path) and not item.startswith("."):
                        pl_data = scan_audio_subfolder(sub_item_path, folder_name, item, durations)
                        if pl_data:
                            folders[folder_name].append(pl_data)
                        continue

                    base_name, ext = os.path.splitext(item)
                    if ext.lower() in audio_exts:
                        n_audio = norm(base_name)
                        enc_folder = urllib.parse.quote(folder_name)
                        enc_file = urllib.parse.quote(item)
                        rel_url = f"/library/{enc_folder}/{enc_file}"
                        raw_key = f"/library/{folder_name}/{item}"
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
                            full_file_path = sub_item_path.replace("\\", "/")
                            cover_url = f"/api/cover?path={urllib.parse.quote(full_file_path)}"

                        folders[folder_name].append({
                            "type": "track",
                            "title": base_name,
                            "file": item,
                            "folder": folder_name,
                            "url": rel_url,
                            "cover": cover_url,
                            "duration": dur
                        })

    return {"config": config, "folders": folders, "categories": folders}

def open_folder_in_os(path):
    target = os.path.abspath(os.path.expanduser(path))
    os.makedirs(target, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", target])
    elif sys.platform == "win32":
        os.startfile(target)

class MultiDeckServer(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def translate_path(self, path):
        clean_path = urllib.parse.unquote(path.split('?', 1)[0].split('#', 1)[0])
        if clean_path in ('/', '/index.html'):
            return os.path.join(BASE_DIR, "index.html")
        if clean_path.startswith("/library/"):
            sub_path = clean_path[len("/library/"):].lstrip("/")
            resolved = os.path.abspath(os.path.join(LIBRARY_DIR, sub_path))
            if is_safe_library_path(resolved):
                return resolved
            return os.path.join(LIBRARY_DIR, "__access_denied__")
        return super().translate_path(path)

    def send_file_with_range(self, file_path, content_type):
        try:
            file_size = os.path.getsize(file_path)
            range_header = self.headers.get('Range')

            if file_size == 0:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", "0")
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                return

            if not range_header:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(file_size))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with open(file_path, 'rb') as f:
                    shutil.copyfileobj(f, self.wfile, length=64 * 1024)
                return

            start = None
            end = None
            range_match = re.match(r"bytes=(\d+)-(\d*)", range_header)
            suffix_match = re.match(r"bytes=-(\d+)", range_header)

            if range_match:
                start = int(range_match.group(1))
                end = int(range_match.group(2)) if range_match.group(2) else file_size - 1
            elif suffix_match:
                suffix_len = int(suffix_match.group(1))
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                self.send_error(416, "Requested Range Not Satisfiable")
                return

            if start >= file_size or end >= file_size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.end_headers()
                return

            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()

            with open(file_path, 'rb') as f:
                f.seek(start)
                bytes_to_send = length
                buf_size = 64 * 1024
                while bytes_to_send > 0:
                    chunk = f.read(min(buf_size, bytes_to_send))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    bytes_to_send -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            try:
                self.send_error(500, str(e))
            except Exception:
                pass

    def do_GET(self):
        clean_path = urllib.parse.unquote(self.path.split('?', 1)[0]).rstrip('/')
        if not clean_path:
            clean_path = '/'

        if clean_path in ('/', '/index.html'):
            idx_file = os.path.join(BASE_DIR, "index.html")
            if os.path.isfile(idx_file):
                with open(idx_file, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            else:
                self.send_error(404, "index.html not found")
                return

        if clean_path.startswith("/library"):
            file_path = self.translate_path(self.path)
            if is_safe_library_path(file_path) and os.path.isfile(file_path):
                ext = os.path.splitext(file_path)[1].lower()
                mime_map = {
                    ".mp3": "audio/mpeg",
                    ".wav": "audio/wav",
                    ".ogg": "audio/ogg",
                    ".flac": "audio/flac",
                    ".m4a": "audio/mp4",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".webp": "image/webp"
                }
                ctype = mime_map.get(ext, "application/octet-stream")
                self.send_file_with_range(file_path, ctype)
                return
            else:
                self.send_error(404, "File not found")
                return

        if clean_path == "/api/tools_status":
            st = check_tools_installed()
            st.update(TOOLS_INSTALL_STATE)
            payload = json.dumps(st, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
            return

        if clean_path == "/api/cookies_status":
            has_cookie = os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0
            size = os.path.getsize(USER_COOKIE_FILE) if has_cookie else 0
            payload = json.dumps({"exists": has_cookie, "size": size}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
            return

        if clean_path in ("/api/download_status", "/api/downloads"):
            query = urllib.parse.urlparse(self.path).query
            task_id = urllib.parse.parse_qs(query).get('task_id', [None])[0]
            with tasks_lock:
                tasks_list = sorted(list(DOWNLOAD_TASKS.values()), key=lambda x: x.get("created_at", 0), reverse=True)
                task = None
                if task_id and task_id in DOWNLOAD_TASKS:
                    task = DOWNLOAD_TASKS[task_id]
                elif tasks_list:
                    active_tasks = [t for t in tasks_list if t.get("status") in ("queued", "downloading", "processing")]
                    task = active_tasks[0] if active_tasks else tasks_list[0]

            if clean_path == "/api/download_status":
                if task:
                    is_active = task.get("status") in ("queued", "downloading", "processing")
                    st = {
                        "active": is_active,
                        "status": task.get("status", "idle"),
                        "message": task.get("message", ""),
                        "percent": task.get("percent", 0),
                        "speed": task.get("speed", ""),
                        "task_id": task.get("id", "")
                    }
                else:
                    st = {"active": False, "status": "idle", "message": "", "percent": 0, "task_id": ""}
                payload = json.dumps(st, ensure_ascii=False).encode("utf-8")
            else:
                payload = json.dumps({"tasks": tasks_list}, ensure_ascii=False).encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
            return

        if clean_path == "/api/scan_status":
            payload = json.dumps(SCAN_STATE, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
            return

        if clean_path == "/api/cover":
            query = urllib.parse.urlparse(self.path).query
            file_path = urllib.parse.parse_qs(query).get('path', [None])[0]
            if file_path and is_safe_library_path(file_path) and os.path.isfile(file_path):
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
        clean_path = urllib.parse.unquote(self.path.split('?', 1)[0]).rstrip('/')

        if clean_path == "/api/upload_cookies":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length <= 0 or content_length > 5 * 1024 * 1024:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Invalid file size (max 5MB)"}')
                    return
                body = self.rfile.read(content_length)
                if not body or len(body) < 10:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Empty file"}')
                    return
                with open(USER_COOKIE_FILE, "wb") as f:
                    f.write(body)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status":"error","message":str(e)}).encode('utf-8'))
                return

        if clean_path == "/api/install_tools":
            if not TOOLS_INSTALL_STATE["active"]:
                threading.Thread(target=run_tools_installer, daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status":"started"}')
            return

        if clean_path == "/api/update_ytdlp":
            if not TOOLS_INSTALL_STATE["active"]:
                threading.Thread(target=run_ytdlp_update, daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status":"started"}')
            return

        if clean_path == "/api/download_youtube":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                url = (req.get('url') or '').strip()
                folder = (req.get('folder') or '').strip().lstrip('/\\')
                browser = (req.get('browser') or req.get('cookies_from') or '').strip().lower()
                mode = (req.get('mode') or 'auto').strip().lower()

                if not url:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Empty URL"}')
                    return

                task_id = str(uuid.uuid4())[:8]
                task_data = {
                    "id": task_id,
                    "url": url,
                    "folder": folder,
                    "browser": browser,
                    "mode": mode,
                    "status": "queued",
                    "percent": 0,
                    "speed": "",
                    "eta": "",
                    "message": "В очереди на загрузку...",
                    "created_at": time.time()
                }

                with tasks_lock:
                    DOWNLOAD_TASKS[task_id] = task_data
                    if len(DOWNLOAD_TASKS) > 30:
                        finished_ids = [tid for tid, t in DOWNLOAD_TASKS.items() if t.get("status") in ("finished", "error", "cancelled")]
                        for fid in finished_ids[:len(DOWNLOAD_TASKS) - 30]:
                            DOWNLOAD_TASKS.pop(fid, None)

                download_pool.submit(execute_download_task, task_id, url, folder, browser, mode)

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "started", "task_id": task_id}).encode('utf-8'))
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                return

        if clean_path == "/api/cancel_download":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                task_id = req.get('task_id')

                with tasks_lock:
                    if task_id in DOWNLOAD_TASKS:
                        DOWNLOAD_TASKS[task_id]["status"] = "cancelled"
                        DOWNLOAD_TASKS[task_id]["message"] = "Загрузка отменена"
                    proc = DOWNLOAD_PROCESSES.pop(task_id, None)

                if proc:
                    kill_process_tree(proc)

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(str(e).encode('utf-8'))
                return

        if clean_path == "/api/clear_downloads":
            with tasks_lock:
                to_delete = [tid for tid, t in DOWNLOAD_TASKS.items() if t["status"] in ("finished", "error", "cancelled")]
                for tid in to_delete:
                    del DOWNLOAD_TASKS[tid]
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        if clean_path == "/api/delete_track":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                folder = req.get('folder', '').strip().lstrip('/\\')
                filename = req.get('file', '').strip()

                target_file = os.path.abspath(os.path.join(LIBRARY_DIR, folder, filename))
                if not is_safe_library_path(target_file):
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Access denied"}')
                    return

                if os.path.exists(target_file):
                    os.remove(target_file)

                    base_name, _ = os.path.splitext(target_file)
                    for ext in ['.jpg', '.jpeg', '.png', '.webp']:
                        if os.path.exists(base_name + ext):
                            try:
                                os.remove(base_name + ext)
                            except Exception:
                                pass

                    cfg = load_config()
                    raw_key = f"/library/{folder}/{filename}"
                    cfg.get("durations", {}).pop(raw_key, None)
                    cfg["favorites"] = [f for f in cfg.get("favorites", []) if not f.endswith(f"/{filename}")]
                    save_config(cfg)

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                return

        if clean_path == "/api/move_track":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                src_folder = req.get('source_folder', '').strip().lstrip('/\\')
                dst_folder = req.get('target_folder', '').strip().lstrip('/\\')
                filename = req.get('file', '').strip()

                if src_folder.startswith("library/"):
                    src_folder = src_folder[8:]
                if dst_folder.startswith("library/"):
                    dst_folder = dst_folder[8:]

                if not src_folder or not dst_folder or not filename:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Missing parameters"}')
                    return

                if src_folder == dst_folder:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')
                    return

                src_path = os.path.abspath(os.path.join(LIBRARY_DIR, src_folder, filename))
                dst_dir = os.path.abspath(os.path.join(LIBRARY_DIR, dst_folder))
                dst_path = os.path.join(dst_dir, filename)

                if not is_safe_library_path(src_path) or not is_safe_library_path(dst_dir) or not is_safe_library_path(dst_path):
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Access denied"}')
                    return

                os.makedirs(dst_dir, exist_ok=True)

                if not os.path.exists(src_path):
                    norm_nfc = unicodedata.normalize('NFC', src_path)
                    norm_nfd = unicodedata.normalize('NFD', src_path)
                    if os.path.exists(norm_nfc):
                        src_path = norm_nfc
                    elif os.path.exists(norm_nfd):
                        src_path = norm_nfd
                    else:
                        self.send_response(404)
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.end_headers()
                        self.wfile.write(json.dumps({"status": "error", "message": f"Файл не найден: {src_path}"}).encode('utf-8'))
                        return

                target_filename = filename
                if os.path.exists(dst_path) and os.path.abspath(src_path) != os.path.abspath(dst_path):
                    base_name, ext = os.path.splitext(filename)
                    counter = 1
                    while os.path.exists(dst_path):
                        target_filename = f"{base_name} ({counter}){ext}"
                        dst_path = os.path.join(dst_dir, target_filename)
                        counter += 1

                shutil.move(src_path, dst_path)

                base_src, _ = os.path.splitext(src_path)
                base_dst = os.path.join(dst_dir, os.path.splitext(target_filename)[0])
                for ext in ['.jpg', '.jpeg', '.png', '.webp']:
                    src_cover = base_src + ext
                    if not os.path.exists(src_cover):
                        src_cover = unicodedata.normalize('NFD', src_cover)
                    if os.path.exists(src_cover):
                        try:
                            shutil.move(src_cover, base_dst + ext)
                        except Exception:
                            pass

                cfg = load_config()
                durations = cfg.get("durations", {})
                old_key = f"/library/{src_folder}/{filename}"
                new_key = f"/library/{dst_folder}/{target_filename}"
                if old_key in durations:
                    durations[new_key] = durations.pop(old_key)

                old_fav = f"{norm(src_folder)}/{norm(filename)}"
                new_fav = f"{norm(dst_folder)}/{norm(target_filename)}"
                cfg["favorites"] = [new_fav if f == old_fav else f for f in cfg.get("favorites", [])]

                if "order" in cfg and isinstance(cfg["order"], dict):
                    if src_folder in cfg["order"] and filename in cfg["order"][src_folder]:
                        cfg["order"][src_folder].remove(filename)
                    if dst_folder in cfg["order"] and target_filename not in cfg["order"][dst_folder]:
                        cfg["order"][dst_folder].append(target_filename)

                save_config(cfg)

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok", "new_file": target_filename}).encode('utf-8'))
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                return

        if clean_path == "/api/create_folder":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                data = json.loads(body.decode('utf-8'))
                folder_name = (data.get('name') or '').strip().lstrip('/\\')
                if not folder_name:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Empty folder name"}')
                    return
                target_p = os.path.abspath(os.path.join(LIBRARY_DIR, folder_name))
                if not is_safe_library_path(target_p):
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Access denied"}')
                    return
                os.makedirs(target_p, exist_ok=True)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                return

        if clean_path == "/api/upload":
            try:
                query = urllib.parse.urlparse(self.path).query
                params = urllib.parse.parse_qs(query)
                folder = params.get('folder', [''])[0].strip().lstrip('/\\')
                filename = params.get('filename', [''])[0].strip()
                filename = os.path.basename(filename)

                if not folder or not filename:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"No folder or filename"}')
                    return

                target_dir = os.path.abspath(os.path.join(LIBRARY_DIR, folder))
                target_file = os.path.abspath(os.path.join(target_dir, filename))
                if not is_safe_library_path(target_dir) or not is_safe_library_path(target_file):
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b'{"status":"error","message":"Access denied"}')
                    return

                os.makedirs(target_dir, exist_ok=True)
                content_length = int(self.headers.get('Content-Length', 0))

                with open(target_file, 'wb') as f:
                    remaining = content_length
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 65536))
                        if not chunk:
                            break
                        f.write(chunk)
                        remaining -= len(chunk)

                threading.Thread(target=run_duration_scanner, daemon=True).start()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                return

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
                with config_lock:
                    cur_cfg = load_config()
                    cur_cfg.update(new_cfg)
                    save_config(cur_cfg)
                resp = json.dumps({"status": "ok"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode("utf-8"))
                return

        self.send_error(404, f"API endpoint not found: {clean_path}")

ACTUAL_PORT = None

def run_server():
    global PORT, ACTUAL_PORT
    os.chdir(BASE_DIR)
    
    import socket
    class ReuseThreadingServer(ThreadingHTTPServer):
        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            super().server_bind()

    server = None
    for p in range(8000, 8025):
        try:
            server = ReuseThreadingServer(("127.0.0.1", p), MultiDeckServer)
            PORT = p
            ACTUAL_PORT = p
            break
        except OSError:
            continue

    if not server:
        raise RuntimeError("Не удалось занять свободный порт")

    print(f"Сервер запущен: http://127.0.0.1:{PORT}")
    threading.Thread(target=run_duration_scanner, daemon=True).start()
    server.serve_forever()

def open_browser():
    for _ in range(60):
        time.sleep(0.1)
        if ACTUAL_PORT:
            break
    port = ACTUAL_PORT or 8000
    time.sleep(0.25)
    webbrowser.open(f"http://127.0.0.1:{port}")

if __name__ == "__main__":
    try:
        threading.Thread(target=open_browser, daemon=True).start()
        run_server()
    except Exception as e:
        log_dir = os.path.expanduser("~/Music/DynamicSoundboard")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "crash.log"), "w", encoding="utf-8") as f:
            import traceback
            traceback.print_exc(file=f)
        sys.exit(1)