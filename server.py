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
import urllib.error
import urllib.parse
import urllib.request
import http.client
import hashlib
import xml.etree.ElementTree as ET
import ssl
import zipfile
import gzip
import platform
import unicodedata
import re
import uuid
import signal
import queue
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

APP_VERSION = "2.0.5"
__version__ = APP_VERSION
PORT = 8000

SERVER_BOOT_ID = str(uuid.uuid4())
RUNTIME_PLAYBACK_STATE = {}
playback_state_lock = threading.Lock()
REMOTE_CLIENTS = []
remote_clients_lock = threading.Lock()


def broadcast_remote_action(payload: dict) -> int:
    """Push a remote control action payload to all connected SSE clients."""
    with remote_clients_lock:
        clients = list(REMOTE_CLIENTS)
    delivered = 0
    for q in clients:
        try:
            q.put_nowait(payload)
            delivered += 1
        except queue.Full:
            pass
    return delivered

if getattr(sys, 'frozen', False):
    BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

USER_MUSIC = os.path.join(os.path.expanduser("~"), "Music")
_env_data_dir = os.environ.get("DS_DATA_DIR", "").strip()
DATA_DIR = os.path.abspath(os.path.expanduser(_env_data_dir)) if _env_data_dir else os.path.join(USER_MUSIC, "DynamicSoundboard")
LIBRARY_DIR = os.path.join(DATA_DIR, "library")
FX_LIBRARY_DIR = os.path.join(DATA_DIR, "fx_library")
TOOLS_DIR = os.path.join(DATA_DIR, "bin")
USER_COOKIE_FILE = os.path.join(DATA_DIR, "user_cookies.txt")

AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma", ".mp4", ".m4b", ".aiff", ".aif", ".webm"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

os.makedirs(LIBRARY_DIR, exist_ok=True)
os.makedirs(FX_LIBRARY_DIR, exist_ok=True)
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

# Мягкая миграция из локальной папки при первом старте (без затирания пользовательских конфигов)
local_lib = os.path.join(BASE_DIR, "library")
if os.path.exists(local_lib) and os.path.abspath(local_lib) != os.path.abspath(LIBRARY_DIR):
    try:
        def _ignore_configs_and_tmp(d, contents):
            return [c for c in contents if c.lower() in ("config.json", "config.backup.json") or c.endswith(".tmp") or c.startswith(".")]
        shutil.copytree(local_lib, LIBRARY_DIR, dirs_exist_ok=True, ignore=_ignore_configs_and_tmp)
    except Exception:
        pass

# Расположение конфигурации строго в DATA_DIR по спецификации AGENTS.md
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
BACKUP_CONFIG_FILE = os.path.join(DATA_DIR, "config.backup.json")
BACKUPS_DIR = os.path.join(DATA_DIR, "backups")
os.makedirs(BACKUPS_DIR, exist_ok=True)
OLD_CONFIG_FILE = os.path.join(LIBRARY_DIR, "config.json")
if not os.path.exists(CONFIG_FILE) and os.path.exists(OLD_CONFIG_FILE):
    try:
        shutil.move(OLD_CONFIG_FILE, CONFIG_FILE)
    except Exception:
        pass

config_lock = threading.RLock()

def is_safe_library_path(target_path, base_dir=LIBRARY_DIR, allow_base=True):
    try:
        if not target_path:
            return False
        target_resolved = Path(target_path).resolve()
        base_resolved = Path(base_dir).resolve()
        if not target_resolved.is_relative_to(base_resolved):
            return False
        if not allow_base and target_resolved == base_resolved:
            return False
        return True
    except Exception:
        return False


def find_existing_file_variant(path):
    if not path:
        return None
    if os.path.exists(path):
        return path
    norm_nfc = unicodedata.normalize('NFC', path)
    if os.path.exists(norm_nfc):
        return norm_nfc
    norm_nfd = unicodedata.normalize('NFD', path)
    if os.path.exists(norm_nfd):
        return norm_nfd
    # Check alternate quotes/apostrophes: ASCII ' vs typographic ’ vs ʼ
    for q_from, q_to in [("'", "\u2019"), ("\u2019", "'"), ("'", "\u02bc"), ("\u02bc", "'")]:
        if q_from in path:
            alt = path.replace(q_from, q_to)
            if os.path.exists(alt):
                return alt
            alt_nfc = unicodedata.normalize('NFC', alt)
            if os.path.exists(alt_nfc):
                return alt_nfc
            alt_nfd = unicodedata.normalize('NFD', alt)
            if os.path.exists(alt_nfd):
                return alt_nfd
    # Match within parent directory using normalized names
    parent_dir = os.path.dirname(path)
    base_target = os.path.basename(path)
    if not os.path.isdir(parent_dir) and parent_dir and parent_dir != path:
        alt_parent = find_existing_file_variant(parent_dir)
        if alt_parent and os.path.isdir(alt_parent):
            parent_dir = alt_parent
    if os.path.isdir(parent_dir):
        norm_target = norm(base_target)
        try:
            for entry in os.listdir(parent_dir):
                if norm(entry) == norm_target:
                    return os.path.join(parent_dir, entry)
        except Exception:
            pass
    return None

def _normalize_rel_folder(val):
    return re.sub(r'/+', '/', (val or '').replace('\\', '/')).strip().strip('/')

def resolve_library_subpath(subpath):
    if not subpath:
        return None
    subpath = _normalize_rel_folder(subpath)
    p = os.path.abspath(os.path.join(LIBRARY_DIR, subpath))
    if os.path.exists(p):
        return p
    var = find_existing_file_variant(p)
    if var and os.path.exists(var):
        return var
    parts = [seg for seg in subpath.split("/") if seg]
    if len(parts) >= 2 and parts[1] == "Разное":
        alt_subpath = "/".join([parts[0], *parts[2:]])
        alt_p = os.path.abspath(os.path.join(LIBRARY_DIR, alt_subpath))
        if is_safe_library_path(alt_p, allow_base=False):
            if os.path.exists(alt_p):
                return alt_p
            alt_var = find_existing_file_variant(alt_p)
            if alt_var and os.path.exists(alt_var):
                return alt_var
    if os.path.exists(LIBRARY_DIR):
        try:
            for g_entry in sorted(os.listdir(LIBRARY_DIR)):
                if g_entry.startswith((".", "bin", "backups")):
                    continue
                g_path = os.path.join(LIBRARY_DIR, g_entry)
                if os.path.isdir(g_path):
                    cand = os.path.join(g_path, subpath)
                    if os.path.exists(cand):
                        return os.path.abspath(cand)
                    c_var = find_existing_file_variant(cand)
                    if c_var and os.path.exists(c_var):
                        return os.path.abspath(c_var)
        except Exception:
            pass
    return p

def mark_executable(p, force=False):
    # Only ever mutate binaries in user-space TOOLS_DIR (never the read-only .app bundle / BASE_DIR or Homebrew),
    # and skip the chmod/xattr subprocess spawns when the binary is already executable (unless freshly installed).
    if sys.platform != "win32" and os.path.exists(p):
        if not is_safe_library_path(p, base_dir=TOOLS_DIR, allow_base=False):
            return
        if not force and os.access(p, os.X_OK):
            return
        try:
            os.chmod(p, 0o755)
            if sys.platform == "darwin":
                subprocess.run(["xattr", "-d", "com.apple.quarantine", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run(["xattr", "-c", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

def resolve_binary(bin_name):
    target = os.path.join(TOOLS_DIR, f"{bin_name}.exe" if sys.platform == "win32" else bin_name)
    if os.path.exists(target):
        if sys.platform != "win32":
            mark_executable(target)
        if sys.platform == "win32" or os.access(target, os.X_OK):
            return target
    base_target = os.path.join(BASE_DIR, f"{bin_name}.exe" if sys.platform == "win32" else bin_name)
    if os.path.exists(base_target):
        if sys.platform != "win32":
            mark_executable(base_target)
        if sys.platform == "win32" or os.access(base_target, os.X_OK):
            return base_target
    found = shutil.which(bin_name)
    if found:
        return found
    if sys.platform != "win32":
        for p in ["/opt/homebrew/bin", "/usr/local/bin"]:
            candidate = os.path.join(p, bin_name)
            if os.path.exists(candidate):
                mark_executable(candidate)
                if os.access(candidate, os.X_OK):
                    return candidate
    return None

def find_ffprobe():
    return resolve_binary("ffprobe")

def find_ytdlp():
    res = resolve_binary("yt-dlp")
    if not res and sys.platform == "darwin":
        res = resolve_binary("yt-dlp_macos")
    return res

def find_ffmpeg():
    return resolve_binary("ffmpeg")

FFPROBE_BIN = find_ffprobe()
YTDL_BIN = find_ytdlp()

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
                if pgid != os.getpgrp():
                    os.killpg(pgid, signal.SIGTERM)
                    time.sleep(0.15)
                    if proc.poll() is None:
                        os.killpg(pgid, signal.SIGKILL)
                else:
                    proc.terminate()
                    time.sleep(0.15)
                    if proc.poll() is None:
                        proc.kill()
            except ProcessLookupError:
                pass
            except Exception:
                try:
                    proc.terminate()
                    time.sleep(0.15)
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass
    except Exception:
        pass


def run_command_with_timeout(cmd, timeout=35):
    popen_kwargs = dict(SUBPROCESS_KWARGS)
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **popen_kwargs
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return proc.returncode, stdout, stderr
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        try:
            proc.communicate(timeout=1)
        except Exception:
            pass
        raise
    except Exception:
        kill_process_tree(proc)
        try:
            proc.communicate(timeout=1)
        except Exception:
            pass
        raise


def cleanup_orphaned_version_procs():
    """Terminate any orphaned yt-dlp --version processes (ppid == 1) left behind by previous timeouts."""
    if sys.platform not in ("darwin", "linux"):
        return
    try:
        res = subprocess.run(["ps", "-Ao", "pid,ppid,command"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=3)
        for line in res.stdout.splitlines():
            parts = line.strip().split(None, 2)
            if len(parts) >= 3:
                pid, ppid, cmd = parts[0], parts[1], parts[2]
                if ppid == "1" and ("yt-dlp" in cmd or "yt-dlp_macos" in cmd) and "--version" in cmd:
                    try:
                        os.kill(int(pid), signal.SIGKILL)
                    except Exception:
                        pass
    except Exception:
        pass


_BINARY_VERSION_CACHE = {}
_BINARY_FAILURES = {}
_binary_version_lock = threading.Lock()

def get_binary_version(binary_path, arg="--version", timeout=35):
    if not binary_path:
        return ""
    try:
        if not os.path.exists(binary_path):
            return ""
        mtime = os.path.getmtime(binary_path)
        cache_key = (binary_path, arg, mtime)
        if cache_key in _BINARY_VERSION_CACHE:
            return _BINARY_VERSION_CACHE[cache_key]

        with _binary_version_lock:
            if cache_key in _BINARY_VERSION_CACHE:
                return _BINARY_VERSION_CACHE[cache_key]

            last_fail = _BINARY_FAILURES.get(cache_key, 0)
            if time.time() - last_fail < 30:
                return ""

            if sys.platform != "win32":
                mark_executable(binary_path)

            ver = ""
            try:
                rc, stdout, stderr = run_command_with_timeout([binary_path, arg], timeout=timeout)
                raw_text = stdout.strip() if stdout else stderr.strip()
                lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                if rc == 0 and lines:
                    ver = lines[0][:60]
            except Exception:
                ver = ""

            if not ver and sys.platform != "win32" and not getattr(sys, "frozen", False):
                try:
                    rc_py, stdout_py, stderr_py = run_command_with_timeout([sys.executable, binary_path, arg], timeout=timeout)
                    raw_text_py = stdout_py.strip() if stdout_py else stderr_py.strip()
                    lines_py = [ln.strip() for ln in raw_text_py.splitlines() if ln.strip()]
                    if rc_py == 0 and lines_py:
                        ver = lines_py[0][:60]
                except Exception:
                    pass

            if ver:
                _BINARY_VERSION_CACHE[cache_key] = ver
                _BINARY_FAILURES.pop(cache_key, None)
            else:
                _BINARY_FAILURES[cache_key] = time.time()

            return ver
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

def check_tools_installed(fetch_versions=True):
    ytdl_p = find_ytdlp()
    ff_p = find_ffmpeg()
    probe_p = find_ffprobe()

    def _ver(path, arg="--version", timeout=35):
        if not path:
            return ""
        if not fetch_versions:
            mtime = os.path.getmtime(path) if os.path.exists(path) else 0
            return _BINARY_VERSION_CACHE.get((path, arg, mtime), "")
        return get_binary_version(path, arg, timeout=timeout)

    return {
        "ready": bool(ytdl_p and (ff_p or probe_p)),
        "ytdlp": bool(ytdl_p),
        "ytdlp_path": ytdl_p or "",
        "ytdlp_version": _ver(ytdl_p, timeout=35) if ytdl_p else "",
        "ffmpeg": bool(ff_p),
        "ffmpeg_path": ff_p or "",
        "ffmpeg_version": _ver(ff_p, "-version", timeout=15) if ff_p else "",
        "ffprobe": bool(probe_p),
        "ffprobe_path": probe_p or "",
        "ffprobe_version": _ver(probe_p, "-version", timeout=15) if probe_p else "",
        "has_custom_cookies": os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0,
        "cookie_source": (load_config().get("cookie_source") or "")
    }

_health_check_lock = threading.Lock()
_last_health_report = None
_last_health_time = 0

def run_tools_health_check():
    global _last_health_report, _last_health_time
    with _health_check_lock:
        now = time.time()
        if _last_health_report and (now - _last_health_time < 3):
            return _last_health_report

        cleanup_orphaned_version_procs()
        _BINARY_VERSION_CACHE.clear()
        _BINARY_FAILURES.clear()
        report = {
            "ok": True,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "ytdlp": {},
            "ffmpeg": {},
            "ffprobe": {},
            "cookies": {},
            "summary": ""
        }

        # 1. yt-dlp check
        ytdl_p = find_ytdlp()
        if not ytdl_p or not os.path.exists(ytdl_p):
            report["ok"] = False
            report["ytdlp"] = {
                "status": "missing",
                "message": "Бинарник yt-dlp не найден",
                "path": "",
                "version": ""
            }
        else:
            mark_executable(ytdl_p)
            cmd = [ytdl_p, "--version"]
            clean_ver = ""
            try:
                t0 = time.time()
                rc, stdout, stderr = run_command_with_timeout(cmd, timeout=35)
                dt = round(time.time() - t0, 2)
                out_ver = stdout.strip() or stderr.strip()
                if rc == 0 and out_ver:
                    clean_ver = out_ver.splitlines()[0][:40]
                    _BINARY_VERSION_CACHE[(ytdl_p, "--version", os.path.getmtime(ytdl_p))] = clean_ver
                    report["ytdlp"] = {
                        "status": "ok",
                        "version": clean_ver,
                        "path": ytdl_p,
                        "message": f"Готов к работе. Версия {clean_ver} подтверждена ({dt} сек)"
                    }
                else:
                    if getattr(sys, "frozen", False) or sys.platform == "win32":
                        # In a frozen bundle sys.executable is the app itself: never spawn a duplicate server instance
                        rc_py, stdout_py, stderr_py = rc, "", ""
                    else:
                        rc_py, stdout_py, stderr_py = run_command_with_timeout([sys.executable, ytdl_p, "--version"], timeout=35)
                    dt_py = round(time.time() - t0, 2)
                    out_ver_py = stdout_py.strip() or stderr_py.strip()
                    if rc_py == 0 and out_ver_py:
                        clean_ver = out_ver_py.splitlines()[0][:40]
                        _BINARY_VERSION_CACHE[(ytdl_p, "--version", os.path.getmtime(ytdl_p))] = clean_ver
                        report["ytdlp"] = {
                            "status": "ok",
                            "version": clean_ver,
                            "path": ytdl_p,
                            "message": f"Готов к работе (через Python runtime). Версия {clean_ver} ({dt_py} сек)"
                        }
                    else:
                        err = (stderr.strip() or stdout.strip() or f"Код {rc}")[:120]
                        report["ok"] = False
                        report["ytdlp"] = {
                            "status": "error",
                            "version": "",
                            "path": ytdl_p,
                            "message": f"Ошибка выполнения: {err}"
                        }
            except subprocess.TimeoutExpired:
                report["ok"] = False
                report["ytdlp"] = {
                    "status": "error",
                    "version": "",
                    "path": ytdl_p,
                    "message": "Превышено время ожидания ответа yt-dlp (35 сек)"
                }
            except Exception as e:
                report["ok"] = False
                report["ytdlp"] = {
                    "status": "error",
                    "version": "",
                    "path": ytdl_p,
                    "message": f"Сбой при запуске: {e}"
                }

        # 2. ffmpeg check
        ff_p = find_ffmpeg()
        if not ff_p or not os.path.exists(ff_p):
            report["ok"] = False
            report["ffmpeg"] = {
                "status": "missing",
                "message": "Бинарник FFmpeg не найден",
                "path": "",
                "version": ""
            }
        else:
            mark_executable(ff_p)
            ver = get_binary_version(ff_p, "-version", timeout=15)
            test_cmd = [ff_p, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.1", "-f", "null", "-"]
            try:
                t0 = time.time()
                rc, stdout, stderr = run_command_with_timeout(test_cmd, timeout=15)
                dt = round(time.time() - t0, 2)
                if rc == 0:
                    report["ffmpeg"] = {
                        "status": "ok",
                        "version": ver or "Готов",
                        "path": ff_p,
                        "message": f"Готов к работе. Тест синтеза звука lavfi пройден ({dt} сек)"
                    }
                else:
                    err = (stderr.strip() or f"Код {rc}")[:120]
                    report["ok"] = False
                    report["ffmpeg"] = {
                        "status": "error",
                        "version": ver,
                        "path": ff_p,
                        "message": f"Ошибка кодеков FFmpeg: {err}"
                    }
            except subprocess.TimeoutExpired:
                report["ok"] = False
                report["ffmpeg"] = {
                    "status": "error",
                    "version": ver,
                    "path": ff_p,
                    "message": "Превышено время ожидания теста FFmpeg (15 сек)"
                }
            except Exception as e:
                report["ok"] = False
                report["ffmpeg"] = {
                    "status": "error",
                    "version": ver,
                    "path": ff_p,
                    "message": f"Сбой при запуске FFmpeg: {e}"
                }

        # 3. ffprobe check
        probe_p = find_ffprobe()
        if not probe_p or not os.path.exists(probe_p):
            is_mac = (sys.platform == "darwin")
            report["ffprobe"] = {
                "status": "warning" if is_mac else "missing",
                "message": "Не найден (на macOS используется нативный afinfo)" if is_mac else "Бинарник FFprobe не найден",
                "path": "",
                "version": ""
            }
        else:
            mark_executable(probe_p)
            ver = get_binary_version(probe_p, "-version", timeout=15)
            report["ffprobe"] = {
                "status": "ok",
                "version": ver or "Готов",
                "path": probe_p,
                "message": "Готов к работе"
            }

        # 4. Cookies check
        has_cookies = os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0
        report["cookies"] = {
            "file_exists": has_cookies,
            "path": USER_COOKIE_FILE if has_cookies else "",
            "size_bytes": os.path.getsize(USER_COOKIE_FILE) if has_cookies else 0
        }

        if report["ok"]:
            report["summary"] = "Все утилиты установлены, проверены и полностью готовы к работе!"
        else:
            issues = []
            if report["ytdlp"].get("status") != "ok": issues.append("yt-dlp")
            if report["ffmpeg"].get("status") != "ok": issues.append("FFmpeg")
            report["summary"] = f"Обнаружены проблемы с: {', '.join(issues)}. Рекомендуется переустановить утилиты."

        _last_health_report = report
        _last_health_time = time.time()
        return report

def get_secure_ssl_context():
    ctx = ssl.create_default_context()
    if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
        ctx.options |= ssl.OP_IGNORE_UNEXPECTED_EOF
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def urlopen_with_retry(req, timeout=15, retries=4, backoff=0.6):
    last_err = None
    for attempt in range(retries):
        try:
            return urllib.request.urlopen(req, context=get_secure_ssl_context(), timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, ssl.SSLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
            last_err = e
            if attempt + 1 >= retries:
                raise
            time.sleep(backoff * (2 ** attempt))
    raise last_err


def urlopen_read_with_retry(req, timeout=15, retries=4, backoff=0.6):
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, context=get_secure_ssl_context(), timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, ssl.SSLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
            last_err = e
            if attempt + 1 >= retries:
                raise
            time.sleep(backoff * (2 ** attempt))
    raise last_err

def _parse_semver(ver_str):
    clean = str(ver_str or "").strip().lstrip("vV")
    parts = []
    for p in clean.split("."):
        digits = "".join(c for c in p if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_app_update():
    """Check GitHub Releases for a newer version of Dynamic Soundboard."""
    latest_ver = ""
    update_avail = False
    download_url = ""
    asset_name = ""
    release_url = "https://github.com/Avimsky/dynamic_soundboard/releases/latest"
    err_msg = ""

    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/Avimsky/dynamic_soundboard/releases/latest",
            headers={"User-Agent": "DynamicSoundboard", "Accept": "application/vnd.github.v3+json"}
        )
        ctx = get_secure_ssl_context()
        with urllib.request.urlopen(req, context=ctx, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        tag = data.get("tag_name", "").strip()
        latest_ver = tag.lstrip("vV")
        if data.get("html_url"):
            release_url = data["html_url"]

        if latest_ver and _parse_semver(latest_ver) > _parse_semver(APP_VERSION):
            update_avail = True
            target_ext = ".dmg" if sys.platform == "darwin" else ".zip"
            for asset in data.get("assets", []):
                name = asset.get("name", "")
                if name.lower().endswith(target_ext):
                    download_url = asset.get("browser_download_url", "")
                    asset_name = name
                    break
    except Exception as e:
        err_msg = str(e)

    return {
        "current_version": APP_VERSION,
        "latest_version": latest_ver,
        "update_available": update_avail,
        "download_url": download_url,
        "asset_name": asset_name,
        "release_url": release_url,
        "error": err_msg,
    }


def download_and_open_app_update(download_url, asset_name=""):
    """Download the release installer to ~/Downloads and open it."""
    if not download_url or not download_url.startswith("https://"):
        raise ValueError("Invalid download URL")

    downloads_dir = os.path.join(os.path.expanduser("~"), "Downloads")
    os.makedirs(downloads_dir, exist_ok=True)

    safe_name = os.path.basename(asset_name or urllib.parse.urlparse(download_url).path) or "DynamicSoundboard_update.dmg"
    dest_path = os.path.join(downloads_dir, safe_name)

    req = urllib.request.Request(download_url, headers={"User-Agent": "DynamicSoundboard"})
    ctx = get_secure_ssl_context()
    with urllib.request.urlopen(req, context=ctx, timeout=120) as resp, open(dest_path, "wb") as out_f:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out_f.write(chunk)

    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", dest_path])
    elif sys.platform == "win32":
        os.startfile(dest_path)
    else:
        subprocess.Popen(["xdg-open", dest_path])

    return dest_path


def check_tools_updates():
    ytdl_p = find_ytdlp()
    curr_ver = get_binary_version(ytdl_p) if ytdl_p else ""
    latest_ytdl = ""
    update_avail = False
    err_msg = ""

    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest",
            headers={"User-Agent": "DynamicSoundboard", "Accept": "application/vnd.github.v3+json"}
        )
        ctx = get_secure_ssl_context()
        with urllib.request.urlopen(req, context=ctx, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        latest_ytdl = data.get("tag_name", "").strip()
        if latest_ytdl and curr_ver:
            clean_curr = curr_ver.replace("yt-dlp", "").strip()
            if latest_ytdl != clean_curr and latest_ytdl > clean_curr:
                update_avail = True
    except Exception as e:
        err_msg = str(e)

    return {
        "ytdlp": {
            "current_version": curr_ver,
            "latest_version": latest_ytdl,
            "update_available": update_avail,
            "error": err_msg
        },
        "ffmpeg": {
            "current_version": get_binary_version(find_ffmpeg(), "-version"),
            "path": find_ffmpeg() or ""
        },
        "ffprobe": {
            "current_version": get_binary_version(find_ffprobe(), "-version"),
            "path": find_ffprobe() or ""
        }
    }

def safe_extract_zip(z, dest_dir):
    """Extract a zip member-by-member, rejecting symlinks and any entry resolving outside dest_dir (Zip Slip)."""
    members = z.infolist()
    for member in members:
        if os.path.isabs(member.filename) or ((member.external_attr >> 16) & 0o170000) == 0o120000:
            raise RuntimeError(f"Небезопасный элемент в архиве: {member.filename}")
        member_dest = os.path.join(dest_dir, member.filename)
        if not is_safe_library_path(member_dest, base_dir=dest_dir, allow_base=False):
            raise RuntimeError(f"Небезопасный путь в архиве: {member.filename}")
    for member in members:
        member_dest = os.path.join(dest_dir, member.filename)
        if not is_safe_library_path(member_dest, base_dir=dest_dir, allow_base=False):
            raise RuntimeError(f"Небезопасный путь в архиве: {member.filename}")
        z.extract(member, dest_dir)

def run_tools_installer(force=False):
    global TOOLS_INSTALL_STATE, FFPROBE_BIN, YTDL_BIN
    with tools_lock:
        TOOLS_INSTALL_STATE["active"] = True
        TOOLS_INSTALL_STATE["status"] = "installing"
        TOOLS_INSTALL_STATE["message"] = "Подготовка к загрузке компонентов..."

    def download_file_to(url, target_path, label):
        with tools_lock:
            TOOLS_INSTALL_STATE["message"] = f"Загрузка {label}..."
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'})
        ctx = get_secure_ssl_context()
        tmp_path = f"{target_path}.tmp"
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=120) as resp, open(tmp_path, 'wb') as out_f:
                shutil.copyfileobj(resp, out_f, length=64 * 1024)
            os.replace(tmp_path, target_path)
        except ssl.SSLError as ssl_err:
            if os.path.exists(tmp_path):
                try: os.remove(tmp_path)
                except Exception: pass
            raise RuntimeError(f"Ошибка проверки SSL-сертификата при загрузке {label}: {ssl_err}. Соединение отклонено из соображений безопасности.")
        except Exception:
            if os.path.exists(tmp_path):
                try: os.remove(tmp_path)
                except Exception: pass
            raise

    def extract_gz_or_zip(archive_path, target_bin, expected_member_name=None):
        tmp_target = f"{target_bin}.extract.tmp"
        try:
            _extract_gz_or_zip_inner(archive_path, target_bin, tmp_target, expected_member_name)
        finally:
            if os.path.exists(tmp_target):
                try: os.remove(tmp_target)
                except Exception: pass

    def _extract_gz_or_zip_inner(archive_path, target_bin, tmp_target, expected_member_name=None):
        if archive_path.endswith(".gz"):
            with gzip.open(archive_path, 'rb') as gz_in, open(tmp_target, 'wb') as out_f:
                shutil.copyfileobj(gz_in, out_f, length=64 * 1024)
            os.replace(tmp_target, target_bin)
        elif archive_path.endswith(".zip"):
            with zipfile.ZipFile(archive_path, 'r') as z:
                matched = None
                for member in z.infolist():
                    bname = os.path.basename(member.filename).lower()
                    target_bname = (expected_member_name or os.path.basename(target_bin)).lower()
                    if bname in (target_bname, f"{target_bname}.exe"):
                        matched = member
                        break
                if matched:
                    with z.open(matched) as src, open(tmp_target, 'wb') as dst:
                        shutil.copyfileobj(src, dst, length=64 * 1024)
                    os.replace(tmp_target, target_bin)
                else:
                    safe_extract_zip(z, TOOLS_DIR)
        mark_executable(target_bin, force=True)
        if os.path.exists(archive_path):
            try:
                os.remove(archive_path)
            except Exception:
                pass

    try:
        is_win = (sys.platform == "win32")
        ytdl_exe = "yt-dlp.exe" if is_win else "yt-dlp"
        ffmpeg_exe = "ffmpeg.exe" if is_win else "ffmpeg"
        ffprobe_exe = "ffprobe.exe" if is_win else "ffprobe"

        ytdl_bin_path = os.path.join(TOOLS_DIR, ytdl_exe)
        ffmpeg_bin_path = os.path.join(TOOLS_DIR, ffmpeg_exe)
        ffprobe_bin_path = os.path.join(TOOLS_DIR, ffprobe_exe)

        if force:
            with tools_lock:
                TOOLS_INSTALL_STATE["message"] = "Очистка предыдущих версий утилит..."
            for p in (ytdl_bin_path, ffmpeg_bin_path, ffprobe_bin_path):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
            internal_p = os.path.join(TOOLS_DIR, "_internal")
            if os.path.isdir(internal_p):
                shutil.rmtree(internal_p, ignore_errors=True)
            ytdl_alt = os.path.join(TOOLS_DIR, "yt-dlp_macos")
            if os.path.exists(ytdl_alt):
                try: os.remove(ytdl_alt)
                except Exception: pass
            _BINARY_VERSION_CACHE.clear()

        # 1. yt-dlp
        if not os.path.exists(ytdl_bin_path):
            ytdl_sources = (
                [("exe", "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe")]
                if is_win else
                [
                    ("zip", "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos.zip"),
                    ("bin", "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos"),
                    ("bin", "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp")
                ]
            )
            download_ok = False
            last_err = None
            for kind, url in ytdl_sources:
                try:
                    if kind == "zip":
                        zip_path = os.path.join(TOOLS_DIR, "yt-dlp_macos.zip")
                        download_file_to(url, zip_path, "yt-dlp (быстрая версия)")
                        with tools_lock:
                            TOOLS_INSTALL_STATE["message"] = "Распаковка yt-dlp..."
                        with zipfile.ZipFile(zip_path, 'r') as z:
                            safe_extract_zip(z, TOOLS_DIR)
                        if os.path.exists(zip_path):
                            try: os.remove(zip_path)
                            except Exception: pass
                        extracted_bin = os.path.join(TOOLS_DIR, "yt-dlp_macos")
                        if os.path.exists(extracted_bin):
                            if os.path.exists(ytdl_bin_path) and os.path.abspath(extracted_bin) != os.path.abspath(ytdl_bin_path):
                                try: os.remove(ytdl_bin_path)
                                except Exception: pass
                            os.replace(extracted_bin, ytdl_bin_path)
                        mark_executable(ytdl_bin_path, force=True)
                        if sys.platform == "darwin":
                            internal_p = os.path.join(TOOLS_DIR, "_internal")
                            if os.path.exists(internal_p):
                                subprocess.run(["xattr", "-rd", "com.apple.quarantine", internal_p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                                subprocess.run(["xattr", "-c", internal_p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    else:
                        download_file_to(url, ytdl_bin_path, "yt-dlp")
                        mark_executable(ytdl_bin_path, force=True)
                    download_ok = True
                    break
                except Exception as e:
                    last_err = e
                    if os.path.exists(ytdl_bin_path):
                        try:
                            os.remove(ytdl_bin_path)
                        except Exception:
                            pass
            if not download_ok and not os.path.exists(ytdl_bin_path):
                raise RuntimeError(f"Не удалось скачать yt-dlp: {last_err}")

        # 2. ffmpeg & ffprobe
        if is_win:
            if not os.path.exists(ffmpeg_bin_path) or not os.path.exists(ffprobe_bin_path):
                zip_path = os.path.join(TOOLS_DIR, "ffmpeg_win.zip")
                win_sources = [
                    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
                    "https://github.com/ffbinaries/ffbinaries-prebuilt/releases/download/v6.1/ffmpeg-6.1-win-64.zip"
                ]
                installed = False
                for w_url in win_sources:
                    try:
                        download_file_to(w_url, zip_path, "FFmpeg (Windows)")
                        with zipfile.ZipFile(zip_path, 'r') as z:
                            for member in z.infolist():
                                bname = os.path.basename(member.filename).lower()
                                if bname == "ffmpeg.exe":
                                    with z.open(member) as src, open(ffmpeg_bin_path, "wb") as dst:
                                        shutil.copyfileobj(src, dst)
                                elif bname == "ffprobe.exe":
                                    with z.open(member) as src, open(ffprobe_bin_path, "wb") as dst:
                                        shutil.copyfileobj(src, dst)
                        if os.path.exists(zip_path):
                            os.remove(zip_path)
                        installed = os.path.exists(ffmpeg_bin_path) and os.path.exists(ffprobe_bin_path)
                        if installed:
                            break
                    except Exception:
                        if os.path.exists(zip_path):
                            try:
                                os.remove(zip_path)
                            except Exception:
                                pass
                if not installed and (not os.path.exists(ffmpeg_bin_path) or not os.path.exists(ffprobe_bin_path)):
                    probe_zip = os.path.join(TOOLS_DIR, "ffprobe_win.zip")
                    try:
                        download_file_to("https://github.com/ffbinaries/ffbinaries-prebuilt/releases/download/v6.1/ffprobe-6.1-win-64.zip", probe_zip, "FFprobe (Windows)")
                        extract_gz_or_zip(probe_zip, ffprobe_bin_path, "ffprobe.exe")
                    except Exception:
                        pass
        else:
            mach = platform.machine().lower()
            arch = "arm64" if mach in ("arm64", "aarch64") else "x64"

            if not os.path.exists(ffprobe_bin_path):
                probe_sources = [
                    ("gz", f"https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-darwin-{arch}.gz"),
                    ("zip", "https://github.com/ffbinaries/ffbinaries-prebuilt/releases/download/v6.1/ffprobe-6.1-macos-64.zip")
                ]
                probe_ok = False
                for kind, url in probe_sources:
                    arc_path = os.path.join(TOOLS_DIR, f"ffprobe.{kind}")
                    try:
                        download_file_to(url, arc_path, "ffprobe")
                        extract_gz_or_zip(arc_path, ffprobe_bin_path, "ffprobe")
                        probe_ok = True
                        break
                    except Exception:
                        if os.path.exists(arc_path):
                            try:
                                os.remove(arc_path)
                            except Exception:
                                pass
                if not probe_ok:
                    raise RuntimeError("Не удалось скачать ffprobe")

            if not os.path.exists(ffmpeg_bin_path):
                ffmpeg_sources = [
                    ("gz", f"https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-{arch}.gz"),
                    ("zip", "https://github.com/ffbinaries/ffbinaries-prebuilt/releases/download/v6.1/ffmpeg-6.1-macos-64.zip")
                ]
                ffmpeg_ok = False
                for kind, url in ffmpeg_sources:
                    arc_path = os.path.join(TOOLS_DIR, f"ffmpeg.{kind}")
                    try:
                        download_file_to(url, arc_path, "ffmpeg")
                        extract_gz_or_zip(arc_path, ffmpeg_bin_path, "ffmpeg")
                        ffmpeg_ok = True
                        break
                    except Exception:
                        if os.path.exists(arc_path):
                            try:
                                os.remove(arc_path)
                            except Exception:
                                pass
                if not ffmpeg_ok:
                    raise RuntimeError("Не удалось скачать ffmpeg")

        FFPROBE_BIN = find_ffprobe()
        YTDL_BIN = find_ytdlp()
        _BINARY_VERSION_CACHE.clear()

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
    global TOOLS_INSTALL_STATE, YTDL_BIN
    binary = find_ytdlp()
    with tools_lock:
        TOOLS_INSTALL_STATE["active"] = True
        TOOLS_INSTALL_STATE["status"] = "updating"
        TOOLS_INSTALL_STATE["message"] = "Проверка обновлений yt-dlp..."

    try:
        if binary:
            # На macOS: если установлена старая однофайловая версия (нет папки _internal), обновляем до быстрой
            if sys.platform == "darwin" and not os.path.isdir(os.path.join(TOOLS_DIR, "_internal")):
                with tools_lock:
                    TOOLS_INSTALL_STATE["message"] = "Переключение на быструю версию yt-dlp..."
                run_tools_installer(force=True)
                return

            mark_executable(binary)
            rc, stdout_str, stderr_str = run_command_with_timeout([binary, "-U"], timeout=90)
            stdout_str = stdout_str.strip()
            stderr_str = stderr_str.strip()
            msg = stdout_str or stderr_str

            if rc == 0:
                _BINARY_VERSION_CACHE.clear()
                last_line = msg.splitlines()[-1] if msg else "yt-dlp обновлен!"
                with tools_lock:
                    TOOLS_INSTALL_STATE["status"] = "success"
                    TOOLS_INSTALL_STATE["message"] = last_line
            else:
                err_line = stderr_str.splitlines()[-1] if stderr_str else (stdout_str.splitlines()[-1] if stdout_str else f"Код завершения {rc}")
                if any(w in err_line.lower() for w in ("not supported", "installed via", "read-only", "cannot update", "unpackaged")):
                    with tools_lock:
                        TOOLS_INSTALL_STATE["message"] = "Прямое обновление -U недоступно, скачиваем свежий архив..."
                    run_tools_installer(force=True)
                else:
                    with tools_lock:
                        TOOLS_INSTALL_STATE["status"] = "error"
                        TOOLS_INSTALL_STATE["message"] = f"Ошибка обновления: {err_line}"
        else:
            run_tools_installer(force=False)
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

def _safe_task_update(task_id, fields):
    """Caller must hold tasks_lock. Skips evicted/cleared tasks and never resurrects a cancelled task."""
    t = DOWNLOAD_TASKS.get(task_id)
    if not t:
        return
    if t.get("status") == "cancelled" and fields.get("status") != "cancelled":
        return
    t.update(fields)
download_pool = ThreadPoolExecutor(max_workers=3)

def find_yandex_browser_profile():
    user_data_dirs = []
    if sys.platform == "win32":
        roots = []
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            roots.append(local_app)
        home = os.path.expanduser("~")
        if home:
            roots.append(os.path.join(home, "AppData", "Local"))
        roaming = os.environ.get("APPDATA")
        if roaming:
            roots.append(roaming)
        if home:
            roots.append(os.path.join(home, "AppData", "Roaming"))
        for root in roots:
            for sub in [("Yandex", "YandexBrowser", "User Data"), ("YandexBrowser", "User Data"), ("Yandex", "Browser", "User Data")]:
                ud = os.path.join(root, *sub)
                if ud not in user_data_dirs and os.path.isdir(ud):
                    user_data_dirs.append(ud)
    elif sys.platform == "darwin":
        app_sup = os.path.expanduser("~/Library/Application Support")
        for sub in [("Yandex", "YandexBrowser"), ("YandexBrowser",)]:
            ud = os.path.join(app_sup, *sub)
            if ud not in user_data_dirs and os.path.isdir(ud):
                user_data_dirs.append(ud)
    else:
        for p in [os.path.expanduser("~/.config/yandex-browser"), os.path.expanduser("~/.config/yandex")]:
            if p not in user_data_dirs and os.path.isdir(p):
                user_data_dirs.append(p)

    for ud in user_data_dirs:
        best_prof = None
        best_mtime = -1
        try:
            entries = os.listdir(ud)
        except Exception:
            entries = []

        profile_candidates = []
        for e in entries:
            cand = os.path.join(ud, e)
            if os.path.isdir(cand) and (e == "Default" or e.startswith("Profile") or os.path.isfile(os.path.join(cand, "Preferences"))):
                profile_candidates.append(cand)

        default_dir = os.path.join(ud, "Default")
        if default_dir not in profile_candidates and os.path.isdir(default_dir):
            profile_candidates.append(default_dir)

        for cand in profile_candidates:
            for cookie_sub in [("Network", "Cookies"), ("Cookies",)]:
                c_path = os.path.join(cand, *cookie_sub)
                if os.path.isfile(c_path):
                    try:
                        mtime = os.path.getmtime(c_path)
                        if mtime > best_mtime:
                            best_mtime = mtime
                            best_prof = cand
                    except Exception:
                        pass

        if best_prof:
            return best_prof
        if profile_candidates:
            return profile_candidates[0]
        if os.path.isdir(default_dir):
            return default_dir

    return None

def humanize_ytdl_error(raw_err):
    low = raw_err.lower()
    if "confirm you're not a bot" in low or "sign in to confirm" in low:
        return "YouTube запросил подтверждение бота. Выберите ваш браузер в списке куки или загрузите файл cookies.txt (расширение «Get cookies.txt LOCALLY»)."
    if "could not copy chrome cookie database" in low or "winerror 32" in low or "used by another process" in low or ("cookie" in low and any(w in low for w in ("lock", "access is denied", "permission", "cannot access"))):
        return "База куки заблокирована открытым браузером на Windows. Закройте браузер или загрузите файл cookies.txt (расширение «Get cookies.txt LOCALLY» через «❓ Как получить куки?»)."
    if ("yandex" in low or "yandexmusic" in low) and any(w in low for w in ("unauthorized", "403", "subscription", "preview", "not available", "login")):
        return "Яндекс.Музыка требует авторизацию с подпиской Яндекс Плюс. Закройте браузер (если база куки заблокирована) или загрузите cookies.txt через расширение «Get cookies.txt LOCALLY»."
    if "could not find" in low and "cookies database" in low:
        if os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0:
            return "Нет доступа к базе куки выбранного браузера (ограничение macOS или профиль не найден). Переключитесь на «Свой файл авторизации» (cookies.txt уже загружен) и нажмите «Повторить загрузку»."
        return "Нет доступа к базе куки выбранного браузера (ограничение macOS или профиль не найден). Выберите «Свой файл авторизации» и загрузите cookies.txt."
    if "failed to resolve" in low or "nodename nor servname" in low:
        return "Нет доступа к YouTube (ошибка DNS). Проверьте интернет-соединение или VPN."
    if "private video" in low:
        return "Видео приватное. Доступ ограничен автором."
    if "video unavailable" in low or "this video is unavailable" in low:
        return "Видео недоступно или ссылка указана с ошибкой."
    if "http error 429" in low:
        return "Слишком много запросов (HTTP 429). Подождите 1–2 минуты."
    clean = re.sub(r"^ERROR:\s*(\[.*?\]:\s*)?", "", raw_err).strip()
    return clean or raw_err

def sanitize_filename(name):
    s = re.sub(r'[\\/*?:"<>|]', '', name).strip()
    # Leading/trailing dots would allow "." / ".." traversal components (and hidden/invalid names on Windows)
    s = s.strip(". ")
    return s or "track"

_YANDEX_TOKEN_CACHE = {"token": "", "expires": 0}

def parse_cookie_file_yandex(path):
    if not path or not os.path.exists(path):
        return ""
    ESSENTIAL_KEYS = {'Session_id', 'sessionid2', 'yandex_login', 'yandexuid', 'yashr', 'spravka', 'i', 'L', '_yasc', 'ys', 'yp'}
    cookies = {}
    try:
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                parts = line.split('\t')
                if len(parts) >= 7:
                    domain, name, val = parts[0], parts[5], parts[6]
                    if (domain.endswith('.yandex.ru') or domain == 'yandex.ru' or domain.endswith('.yandex.net') or domain.endswith('.yandex.com') or domain.endswith('.yandex.by') or domain.endswith('.yandex.kz')) and not any(sub in domain for sub in ('market', 'dzen', 'kinopoisk', 'avito', 'disk', 'mail', 'gamespot')):
                        if name in ESSENTIAL_KEYS:
                            cookies[name] = val
    except Exception:
        pass
    return "; ".join(f"{k}={v}" for k, v in cookies.items())

def get_yandex_cookie_header(browser):
    if browser == "file" and os.path.exists(USER_COOKIE_FILE):
        return parse_cookie_file_yandex(USER_COOKIE_FILE)

    ytdl = find_ytdlp()
    if ytdl and browser in ("chrome", "yandex", "safari", "firefox", "edge", "brave", "opera"):
        temp_dump = os.path.join(DATA_DIR, f".browser_cookies_{uuid.uuid4().hex[:6]}.txt")
        try:
            cmd = [ytdl, "--simulate", "--cookies", temp_dump]
            can_run = True
            if browser == "yandex":
                prof = find_yandex_browser_profile()
                if prof:
                    cmd.extend(["--cookies-from-browser", f"chromium:{prof}"])
                else:
                    can_run = False
            else:
                cmd.extend(["--cookies-from-browser", browser])
            if can_run:
                cmd.extend(["--", "https://music.yandex.ru"])
                rc, stdout, stderr = run_command_with_timeout(cmd, timeout=30)
                if os.path.exists(temp_dump):
                    c_str = parse_cookie_file_yandex(temp_dump)
                    try: os.remove(temp_dump)
                    except Exception: pass
                    if c_str:
                        return c_str
        except Exception:
            pass
        finally:
            # Never leave plaintext browser cookies on disk (timeout / error paths)
            if os.path.exists(temp_dump):
                try: os.remove(temp_dump)
                except Exception: pass

    if os.path.exists(USER_COOKIE_FILE):
        return parse_cookie_file_yandex(USER_COOKIE_FILE)

    return ""

def get_yandex_oauth_token(browser):
    now = time.time()
    if _YANDEX_TOKEN_CACHE["token"] and now < _YANDEX_TOKEN_CACHE["expires"]:
        return _YANDEX_TOKEN_CACHE["token"]

    cookie_str = get_yandex_cookie_header(browser)
    if not cookie_str:
        return ""

    try:
        url = 'https://mobileproxy.passport.yandex.net/1/bundle/oauth/token_by_sessionid'
        data = urllib.parse.urlencode({
            'client_id': '23cabbbdc6cd418abb4b39c32c41195d',
            'client_secret': '53bc75238f0c4d08a118e51fe9203300'
        }).encode('utf-8')
        req = urllib.request.Request(url, data=data, headers={
            'Ya-Client-Host': 'passport.yandex.ru',
            'Ya-Client-Cookie': cookie_str
        })
        with urllib.request.urlopen(req, context=get_secure_ssl_context(), timeout=10) as resp:
            res = json.loads(resp.read().decode('utf-8'))
            tok = res.get('access_token')
            if tok:
                _YANDEX_TOKEN_CACHE["token"] = tok
                _YANDEX_TOKEN_CACHE["expires"] = now + 86400
                return tok
    except Exception:
        pass
    return ""

PLAYLIST_META_FILE = ".playlist_meta.json"

def detect_playlist_provider(url):
    u = (url or "").strip().lower()
    if ("music.yandex." in u) or ("yandex.ru/album/" in u) or ("yandex.ru/artist/" in u) or ("yandex.ru/track/" in u):
        return "yandex"
    if ("open.spotify.com" in u) or ("spotify.link" in u) or u.startswith("spotify:"):
        return "spotify"
    return "ytdlp"

def load_playlist_meta(pl_dir):
    if not pl_dir:
        return {}
    meta_path = os.path.join(pl_dir, PLAYLIST_META_FILE)
    if not os.path.isfile(meta_path):
        return {}
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_playlist_meta(pl_dir, meta):
    if not pl_dir or not isinstance(meta, dict):
        return
    if not is_safe_library_path(pl_dir, allow_base=False):
        return
    os.makedirs(pl_dir, exist_ok=True)
    meta_path = os.path.join(pl_dir, PLAYLIST_META_FILE)
    tmp_path = os.path.join(pl_dir, f"{PLAYLIST_META_FILE}.tmp")
    try:
        meta["updated_at"] = round(time.time())
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, meta_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

def remove_track_file_and_metadata(folder_rel, filename):
    """Safely delete a track file, its sidecar cover, and its config.json references."""
    if not folder_rel or not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        return False
    target_file = os.path.abspath(os.path.join(LIBRARY_DIR, folder_rel, filename))
    if not is_safe_library_path(target_file, allow_base=False):
        return False
    actual_file = find_existing_file_variant(target_file)
    if not actual_file or not is_safe_library_path(actual_file, allow_base=False) or not os.path.isfile(actual_file):
        return False

    os.remove(actual_file)
    base_name, _ = os.path.splitext(actual_file)
    for ext in ['.jpg', '.jpeg', '.png', '.webp']:
        cov = find_existing_file_variant(base_name + ext)
        if cov and is_safe_library_path(cov, allow_base=False) and os.path.isfile(cov):
            try:
                os.remove(cov)
            except Exception:
                pass

    with config_lock:
        cfg = load_config()
        raw_key = f"/library/{folder_rel}/{filename}"
        norm_key = f"/library/{norm(folder_rel)}/{norm(filename)}"
        durations = cfg.get("durations", {})
        durations_mtime = cfg.get("durations_mtime", {})
        durations.pop(raw_key, None)
        durations.pop(norm_key, None)
        durations_mtime.pop(raw_key, None)
        durations_mtime.pop(norm_key, None)

        target_fav = norm_fav(f"{folder_rel}/{filename}")
        cfg["favorites"] = [f for f in cfg.get("favorites", []) if norm_fav(f) != target_fav]

        if "order" in cfg and isinstance(cfg["order"], dict):
            for f_key in [folder_rel, norm(folder_rel)]:
                if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                    cfg["order"][f_key] = [x for x in cfg["order"][f_key] if x != filename and norm(x) != norm(filename)]

        save_config(cfg)
    return True

def download_single_yandex_track(track_id, dest_dir, oauth_token=None, task_id=None, item_curr=1, item_total=1, out_info=None):
    headers = {
        'User-Agent': 'YandexMusic/2026.08',
        'X-Yandex-Music-Client': 'YandexMusicWeb/1.0',
        'Accept': 'application/json'
    }
    if oauth_token:
        headers['Authorization'] = f'OAuth {oauth_token}'

    meta_url = f"https://api.music.yandex.net/tracks/{track_id}"
    req = urllib.request.Request(meta_url, headers=headers)
    meta_json = json.loads(urlopen_read_with_retry(req, timeout=15).decode('utf-8'))
    results = meta_json.get('result', [])
    if not results:
        raise RuntimeError(f"Трек #{track_id} не найден в каталоге Яндекс.Музыки")
    meta = results[0]

    title = meta.get('title') or f"Track_{track_id}"
    version = meta.get('version')
    if version:
        title = f"{title} ({version})"
    artists_list = [a.get('name', '') for a in meta.get('artists', []) if a.get('name')]
    artists = ', '.join(artists_list) or 'Unknown Artist'
    albums = meta.get('albums', [])
    album_title = albums[0].get('title', '') if albums else ''
    album_year = str(albums[0].get('year', '')) if albums else ''
    cover_uri = meta.get('coverUri', '')

    display_name = f"{artists} - {title}"
    if task_id:
        with tasks_lock:
            t = DOWNLOAD_TASKS.get(task_id)
            if t:
                t["title"] = display_name
                t["message"] = f"Получение аудиопотока: {display_name}..."

    dl_url = f"https://api.music.yandex.net/tracks/{track_id}/download-info"
    dl_req = urllib.request.Request(dl_url, headers=headers)
    dl_json = json.loads(urlopen_read_with_retry(dl_req, timeout=15).decode('utf-8'))
    streams = dl_json.get('result', [])
    if not streams:
        raise RuntimeError(f"Не удалось получить аудиопоток для {display_name}")

    mp3_streams = [s for s in streams if s.get('codec') == 'mp3'] or streams
    best_stream = max(mp3_streams, key=lambda s: (not s.get('preview', False), s.get('bitrateInKbps', 0)))

    is_preview = best_stream.get('preview', False)
    dl_xml_url = best_stream.get('downloadInfoUrl')
    if not dl_xml_url or urllib.parse.urlparse(dl_xml_url).scheme != "https":
        raise RuntimeError(f"Отсутствует адрес загрузки для {display_name}")

    xml_bytes = urlopen_read_with_retry(urllib.request.Request(dl_xml_url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15)
    xml_root = ET.fromstring(xml_bytes.decode('utf-8'))
    host = xml_root.find('host').text
    path = xml_root.find('path').text
    ts = xml_root.find('ts').text
    s = xml_root.find('s').text

    secret = 'XGRlBW9FXlekgbPrRHuSiA'
    sign = hashlib.md5(f'{secret}{path[1:]}{s}'.encode('utf-8')).hexdigest()
    direct_url = f'https://{host}/get-mp3/{sign}/{ts}{path}'

    temp_cover = None
    if cover_uri:
        cover_url = 'https://' + cover_uri.replace('%%', '600x600')
        temp_cover = os.path.join(DATA_DIR, f".temp_cov_{track_id}_{uuid.uuid4().hex[:4]}.jpg")
        try:
            with urllib.request.urlopen(urllib.request.Request(cover_url, headers={'User-Agent': 'Mozilla/5.0'}), context=get_secure_ssl_context(), timeout=10) as c_resp:
                with open(temp_cover, 'wb') as cf:
                    cf.write(c_resp.read())
        except Exception:
            temp_cover = None

    temp_raw = os.path.join(DATA_DIR, f".temp_raw_{track_id}_{uuid.uuid4().hex[:4]}.mp3")
    stream_complete = False
    last_stream_err = None
    try:
        for stream_attempt in range(3):
            curr_url = direct_url
            resp_obj = None
            try:
                for _ in range(5):
                    try:
                        r = urllib.request.Request(curr_url, headers={'User-Agent': 'Mozilla/5.0'})
                        resp_obj = urlopen_with_retry(r, timeout=15, retries=3, backoff=0.5)
                        break
                    except urllib.error.HTTPError as e:
                        if e.code in (301, 302, 303, 307, 308) and 'Location' in e.headers:
                            curr_url = urllib.parse.urljoin(curr_url, e.headers['Location'])
                            if urllib.parse.urlparse(curr_url).scheme != "https":
                                raise RuntimeError("Недопустимый адрес перенаправления аудиосервера")
                            continue
                        raise

                if not resp_obj:
                    raise RuntimeError("Не удалось подключиться к аудиосерверу Яндекс.Музыки")

                total_size = int(resp_obj.headers.get('Content-Length', 0) or 0)
                downloaded = 0
                start_t = time.time()
                with open(temp_raw, 'wb') as out_f:
                    while True:
                        if task_id:
                            with tasks_lock:
                                if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                                    return False, display_name, is_preview

                        chunk = resp_obj.read(65536)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        downloaded += len(chunk)

                        if task_id and total_size > 0:
                            pct = round((downloaded / total_size) * 100)
                            elapsed = time.time() - start_t
                            speed = (downloaded / elapsed) if elapsed > 0 else 0
                            speed_str = f"{speed / 1048576:.1f} MB/s" if speed > 1048576 else f"{speed / 1024:.0f} KB/s"
                            with tasks_lock:
                                t = DOWNLOAD_TASKS.get(task_id)
                                if t and t.get("status") != "cancelled":
                                    t["track_percent"] = pct
                                    t["speed"] = speed_str
                                    quality_tag = " (30с превью)" if is_preview else ""
                                    if item_total > 1:
                                        t["item_curr"] = item_curr
                                        t["item_total"] = item_total
                                        overall = min(99, round(((item_curr - 1) + (pct / 100.0)) / item_total * 100))
                                        t["percent"] = overall
                                        t["message"] = f"Трек {item_curr}/{item_total} ({pct}%){quality_tag} • {speed_str}"
                                    else:
                                        t["percent"] = min(99, pct)
                                        t["message"] = f"Загрузка ({pct}%){quality_tag} • {speed_str}"
                stream_complete = True
                break
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, ssl.SSLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
                last_stream_err = e
                if stream_attempt + 1 >= 3:
                    raise
                time.sleep(0.8 * (2 ** stream_attempt))
            finally:
                if resp_obj:
                    try: resp_obj.close()
                    except Exception: pass
    finally:
        if not stream_complete:
            # Cancel / network error: never leave partial media or cover temp files in DATA_DIR
            for _tmp in (temp_raw, temp_cover):
                if _tmp and os.path.exists(_tmp):
                    try: os.remove(_tmp)
                    except Exception: pass

    clean_fname = sanitize_filename(f"{artists} - {title}") + ".mp3"
    final_path = os.path.join(dest_dir, clean_fname)

    try:
        ffmpeg_bin = find_ffmpeg()
        if ffmpeg_bin:
            cmd = [ffmpeg_bin, "-y", "-i", temp_raw]
            if temp_cover and os.path.exists(temp_cover):
                cmd.extend([
                    "-i", temp_cover,
                    "-map", "0:a", "-map", "1:v",
                    "-c:v", "mjpeg",
                    "-metadata:s:v", "title=Album cover",
                    "-metadata:s:v", "comment=Cover (front)"
                ])
            else:
                cmd.extend(["-map", "0:a"])

            cmd.extend([
                "-c:a", "copy",
                "-id3v2_version", "3",
                "-metadata", f"title={title}",
                "-metadata", f"artist={artists}",
                "-metadata", f"album={album_title}",
                "-metadata", f"date={album_year}",
                final_path
            ])
            try:
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300, **SUBPROCESS_KWARGS)
                ff_ok = res.returncode == 0
            except subprocess.TimeoutExpired:
                ff_ok = False
            if not ff_ok or not os.path.exists(final_path):
                shutil.move(temp_raw, final_path)
        else:
            shutil.move(temp_raw, final_path)
    finally:
        if os.path.exists(temp_raw):
            try: os.remove(temp_raw)
            except Exception: pass
        if temp_cover and os.path.exists(temp_cover):
            try: os.remove(temp_cover)
            except Exception: pass

    if out_info is not None and isinstance(out_info, dict):
        out_info["file"] = clean_fname
        out_info["is_preview"] = bool(is_preview)

    return True, display_name, is_preview

def execute_yandex_download_task(task_id, url, target_folder, browser, mode="single", playlist_dir_name=None, base_dir=LIBRARY_DIR, optimize_fx=False):
    target_clean = _normalize_rel_folder(target_folder)
    dest_folder = os.path.abspath(os.path.join(base_dir, target_clean)) if target_clean else os.path.join(base_dir, "_INCOMING")
    if not is_safe_library_path(dest_folder, base_dir=base_dir, allow_base=False):
        dest_folder = os.path.join(base_dir, "_INCOMING")
    os.makedirs(dest_folder, exist_ok=True)

    with tasks_lock:
        _safe_task_update(task_id, {
            "status": "downloading",
            "message": "Авторизация и получение данных Яндекс.Музыки...",
            "percent": 0
        })

    oauth_token = get_yandex_oauth_token(browser)
    headers = {
        'User-Agent': 'YandexMusic/2026.08',
        'X-Yandex-Music-Client': 'YandexMusicWeb/1.0',
        'Accept': 'application/json'
    }
    if oauth_token:
        headers['Authorization'] = f'OAuth {oauth_token}'

    try:
        track_match = re.search(r'/track/(\d+)', url)
        album_match = re.search(r'/album/(\d+)', url)
        playlist_match = re.search(r'(?:users/([^/]+)/)?playlists/(\d+)', url)
        playlist_uuid_match = re.search(r'/playlists/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})', url)

        # 1. Single track
        if track_match:
            track_id = track_match.group(1)
            ok, name, is_prev = download_single_yandex_track(track_id, dest_folder, oauth_token=oauth_token, task_id=task_id, item_curr=1, item_total=1)
            if not ok:
                return
            with tasks_lock:
                note = " (30с превью: база куки заблокирована или нет Плюса. Закройте браузер или загрузите cookies.txt)" if is_prev else ""
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": f"Готово! {name}{note}"
                })
            return

        # 2. Album
        if album_match and not track_match:
            album_id = album_match.group(1)
            with tasks_lock:
                _safe_task_update(task_id, {"message": f"Загрузка метаданных альбома #{album_id}..."})

            album_api_url = f"https://api.music.yandex.net/albums/{album_id}/with-tracks"
            req = urllib.request.Request(album_api_url, headers=headers)
            alb_data = json.loads(urlopen_read_with_retry(req, timeout=15).decode('utf-8')).get('result', {})

            alb_title = alb_data.get('title') or f"Album_{album_id}"
            artists_list = [a.get('name', '') for a in alb_data.get('artists', []) if a.get('name')]
            alb_artist = ', '.join(artists_list) or 'Unknown Artist'

            album_folder_name = sanitize_filename(f"{alb_artist} - {alb_title}")
            album_dest_dir = os.path.join(dest_folder, album_folder_name)
            if not is_safe_library_path(album_dest_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки альбома")
            os.makedirs(album_dest_dir, exist_ok=True)

            all_tracks = []
            for vol in alb_data.get('volumes', []):
                for trk in vol:
                    t_id = trk.get('id')
                    if t_id:
                        all_tracks.append(str(t_id))

            if not all_tracks:
                raise RuntimeError("В альбоме не найдено треков для загрузки")

            total = len(all_tracks)
            with tasks_lock:
                _safe_task_update(task_id, {
                    "title": f"{alb_artist} — {alb_title}",
                    "item_total": total,
                    "item_curr": 1
                })

            any_preview = False
            for idx, trk_id in enumerate(all_tracks, 1):
                with tasks_lock:
                    if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                        return
                ok, trk_name, is_prev = download_single_yandex_track(trk_id, album_dest_dir, oauth_token=oauth_token, task_id=task_id, item_curr=idx, item_total=total)
                if not ok:
                    return
                if is_prev:
                    any_preview = True

            with tasks_lock:
                note = " (превью: база куки заблокирована или нет Плюса. Закройте браузер или загрузите cookies.txt)" if any_preview else ""
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": f"Альбом загружен ({total} треков)! Папка: {album_folder_name}{note}"
                })
            return

        # 3. Playlist
        if playlist_match or playlist_uuid_match:
            if playlist_uuid_match:
                pl_uuid = playlist_uuid_match.group(1)
                with tasks_lock:
                    _safe_task_update(task_id, {"message": f"Загрузка плейлиста {pl_uuid[:8]}..."})
                pl_api_url = f"https://api.music.yandex.net/playlist/{pl_uuid}"
                pl_fallback_title = f"Playlist_{pl_uuid[:8]}"
            else:
                user = playlist_match.group(1) or 'yamusic-daily'
                kind = playlist_match.group(2)
                with tasks_lock:
                    _safe_task_update(task_id, {"message": f"Загрузка плейлиста #{kind}..."})
                pl_api_url = f"https://api.music.yandex.net/users/{user}/playlists/{kind}"
                pl_fallback_title = f"Playlist_{kind}"

            req = urllib.request.Request(pl_api_url, headers=headers)
            pl_data = json.loads(urlopen_read_with_retry(req, timeout=15).decode('utf-8')).get('result', {})

            pl_title = pl_data.get('title') or pl_fallback_title
            if playlist_dir_name:
                pl_folder_name = playlist_dir_name.strip().lstrip('/\\')
            else:
                pl_folder_name = sanitize_filename(pl_title)
            pl_dest_dir = os.path.abspath(os.path.join(dest_folder, pl_folder_name))
            if not is_safe_library_path(pl_dest_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки плейлиста")
            os.makedirs(pl_dest_dir, exist_ok=True)

            tracks_raw = pl_data.get('tracks', [])
            parsed_tracks = []
            current_ids = set()
            for item in tracks_raw:
                t_obj = item.get('track', item)
                if not isinstance(t_obj, dict):
                    continue
                t_id = t_obj.get('id')
                if not t_id:
                    continue
                t_id_str = str(t_id)
                current_ids.add(t_id_str)
                is_available = (t_obj.get('available', True) is not False) and not t_obj.get('error')
                expected_fname = None
                if t_obj.get('title'):
                    t_title = t_obj.get('title')
                    if t_obj.get('version'):
                        t_title = f"{t_title} ({t_obj.get('version')})"
                    t_artists = ', '.join([a.get('name', '') for a in t_obj.get('artists', []) if a.get('name')]) or 'Unknown Artist'
                    expected_fname = sanitize_filename(f"{t_artists} - {t_title}") + ".mp3"
                parsed_tracks.append((t_id_str, is_available, expected_fname))

            if not parsed_tracks:
                raise RuntimeError("В плейлисте не найдено треков для загрузки")

            meta = load_playlist_meta(pl_dest_dir)
            is_sync = bool(playlist_dir_name) or bool(meta)
            tracked = meta.get("tracks") if isinstance(meta.get("tracks"), dict) else {}
            meta["url"] = url
            meta["provider"] = "yandex"
            meta["tracks"] = tracked

            removed_count = 0
            if is_sync:
                folder_rel = os.path.relpath(pl_dest_dir, base_dir).replace("\\", "/")
                for old_id in list(tracked.keys()):
                    if old_id not in current_ids:
                        old_rec = tracked.get(old_id)
                        old_file = old_rec.get("file") if isinstance(old_rec, dict) else None
                        if old_file and remove_track_file_and_metadata(folder_rel, old_file):
                            removed_count += 1
                        tracked.pop(old_id, None)

            to_download = []
            for t_id_str, is_available, expected_fname in parsed_tracks:
                if not is_available:
                    continue
                rec = tracked.get(t_id_str)
                rec_file = rec.get("file") if isinstance(rec, dict) else None
                rec_preview = bool(rec.get("is_preview")) if isinstance(rec, dict) else False
                on_disk_rec = bool(rec_file and os.path.isfile(os.path.join(pl_dest_dir, rec_file)))
                on_disk_exp = bool(expected_fname and os.path.isfile(os.path.join(pl_dest_dir, expected_fname)))

                if on_disk_rec and not rec_preview:
                    continue
                if not rec_file and on_disk_exp:
                    tracked[t_id_str] = {"file": expected_fname, "is_preview": False}
                    continue
                to_download.append(t_id_str)

            save_playlist_meta(pl_dest_dir, meta)

            if not to_download:
                with tasks_lock:
                    msg = f"Плейлист синхронизирован (+0, -{removed_count})" if removed_count else "Плейлист актуален, новых треков нет"
                    _safe_task_update(task_id, {
                        "title": pl_title,
                        "status": "finished",
                        "percent": 100,
                        "track_percent": 100,
                        "speed": "",
                        "eta": "",
                        "message": msg
                    })
                return

            total = len(to_download)
            with tasks_lock:
                _safe_task_update(task_id, {
                    "title": pl_title,
                    "item_total": total,
                    "item_curr": 1
                })

            any_preview = False
            for idx, trk_id in enumerate(to_download, 1):
                with tasks_lock:
                    if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                        return
                trk_out = {}
                ok, trk_name, is_prev = download_single_yandex_track(trk_id, pl_dest_dir, oauth_token=oauth_token, task_id=task_id, item_curr=idx, item_total=total, out_info=trk_out)
                if not ok:
                    return
                if trk_out.get("file"):
                    tracked[trk_id] = trk_out
                    save_playlist_meta(pl_dest_dir, meta)
                if is_prev:
                    any_preview = True

            with tasks_lock:
                note = " (превью: база куки заблокирована или нет Плюса. Закройте браузер или загрузите cookies.txt)" if any_preview else ""
                if is_sync:
                    summary = f"Плейлист синхронизирован (+{total}, -{removed_count})! Папка: {pl_folder_name}{note}"
                else:
                    summary = f"Плейлист загружен ({total} треков)! Папка: {pl_folder_name}{note}"
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": summary
                })
            return

        raise RuntimeError("Не удалось распознать ссылку Яндекс.Музыки. Поддерживаются треки (/track/...), альбомы (/album/...) и плейлисты (/playlists/...)")

    except Exception as e:
        err_msg = str(e)
        if "403" in err_msg or "unauthorized" in err_msg.lower():
            err_msg = "Яндекс.Музыка отклонила запрос (403). Требуется активная подписка Яндекс Плюс в куки."
        elif "404" in err_msg or "not found" in err_msg.lower():
            err_msg = "Трек или альбом не найден в каталоге Яндекс.Музыки (возможно, удалён или недоступен в регионе)."
        elif "413" in err_msg:
            err_msg = "Слишком большой размер сессии (413). Загрузите чистый cookies.txt только с вкладки music.yandex.ru."
        elif "unexpected_eof" in err_msg.lower() or "eof occurred in violation of protocol" in err_msg.lower() or "ssl:" in err_msg.lower():
            err_msg = "Обрыв SSL-соединения с Яндекс.Музыкой (EOF). Проверьте VPN, прокси или антивирус и повторите попытку."
        with tasks_lock:
            _safe_task_update(task_id, {
                "status": "error",
                "message": err_msg
            })

def is_spotify_url(url):
    if not url:
        return False
    u = url.strip().lower()
    return ("open.spotify.com" in u) or ("spotify.link" in u) or u.startswith("spotify:")

def get_spotify_embed_data(url):
    raw_url = url.strip()
    m_uri = re.match(r'spotify:(track|album|playlist|artist|episode):([a-zA-Z0-9]+)', raw_url, re.I)
    if m_uri:
        entity_type = m_uri.group(1).lower()
        entity_id = m_uri.group(2)
    else:
        if 'spotify.link/' in raw_url:
            try:
                sl = urllib.parse.urlparse(raw_url)
                if sl.scheme != "https" or (sl.hostname or "").lower() != "spotify.link":
                    raise ValueError("untrusted short link")
                req = urllib.request.Request(raw_url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, context=get_secure_ssl_context(), timeout=10) as resp:
                    raw_url = resp.geturl()
            except Exception:
                pass
        raw_url = re.sub(r'/intl-[a-zA-Z-]+/', '/', raw_url)
        raw_url = raw_url.split('?')[0].rstrip('/')
        m = re.search(r'open\.spotify\.com/(track|album|playlist|artist|episode)/([a-zA-Z0-9]+)', raw_url)
        if not m:
            raise RuntimeError("Не удалось распознать ссылку Spotify. Поддерживаются треки, альбомы, плейлисты и страницы артистов.")
        entity_type = m.group(1).lower()
        entity_id = m.group(2)

    embed_url = f"https://open.spotify.com/embed/{entity_type}/{entity_id}"
    req = urllib.request.Request(embed_url, headers={
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8'
    })
    with urllib.request.urlopen(req, context=get_secure_ssl_context(), timeout=15) as resp:
        html = resp.read().decode('utf-8')

    m_json = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html)
    if not m_json:
        raise RuntimeError("Не удалось извлечь данные Spotify из ответа сервиса.")

    data = json.loads(m_json.group(1))
    page_props = data.get('props', {}).get('pageProps', {})
    if page_props.get('status') == 404:
        raise RuntimeError("Материал не найден в каталоге Spotify (404).")

    entity = page_props.get('state', {}).get('data', {}).get('entity')
    if not entity:
        raise RuntimeError("Метаданные Spotify недоступны или трек/плейлист скрыт.")

    return entity_type, entity_id, entity

def get_spotify_image_url(entity):
    imgs = (entity.get('visualIdentity') or {}).get('image') or (entity.get('coverArt') or {}).get('sources') or []
    if not imgs:
        return None
    best = max(imgs, key=lambda x: x.get('maxWidth', 0) or x.get('width', 0) or 0)
    return best.get('url')

def download_single_spotify_track(task_id, ytdlp_bin, ffmpeg_bin, title, artist, album, year, duration_ms, cover_url, dest_dir, item_curr=1, item_total=1, out_info=None):
    with tasks_lock:
        if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
            return False, f"{artist} - {title}", "cancelled"

    track_display = f"{artist} - {title}"
    with tasks_lock:
        t = DOWNLOAD_TASKS.get(task_id)
        if t:
            t["title"] = track_display
            if item_total > 1:
                t["item_curr"] = item_curr
                t["item_total"] = item_total
                t["message"] = f"Трек {item_curr}/{item_total}: поиск {track_display}..."
            else:
                t["message"] = f"Поиск на YouTube: {track_display}..."

    # 1. Поиск кандидатов на YouTube через yt-dlp
    q_artist = re.sub(r'[/\\"\']', ' ', artist).strip()
    q_title = re.sub(r'[/\\"\']', ' ', title).strip()
    search_query = f"{q_artist} - {q_title}"

    search_cmd = [
        ytdlp_bin,
        "--dump-json",
        "--flat-playlist",
        "--socket-timeout", "10",
        "--default-search", "ytsearch5",
    ]
    if ffmpeg_bin:
        search_cmd.extend(["--ffmpeg-location", os.path.dirname(ffmpeg_bin)])
    search_cmd.extend(["--", f"ytsearch5:{search_query}"])

    candidates = []
    try:
        res = subprocess.run(search_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, **SUBPROCESS_KWARGS)
        for line in res.stdout.strip().split('\n'):
            if line:
                try:
                    candidates.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass

    if not candidates:
        main_artist = q_artist.split(',')[0].strip()
        fallback_q = f"{main_artist} {q_title} audio"
        search_cmd[-1] = f"ytsearch5:{fallback_q}"
        try:
            res = subprocess.run(search_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, **SUBPROCESS_KWARGS)
            for line in res.stdout.strip().split('\n'):
                if line:
                    try:
                        candidates.append(json.loads(line))
                    except Exception:
                        pass
        except Exception:
            pass

    if not candidates:
        return False, track_display, "not_found"

    target_dur = (duration_ms / 1000.0) if duration_ms else 0
    def candidate_score(c):
        dur = c.get('duration') or 0
        diff = abs(dur - target_dur) if target_dur > 0 else 0
        t_low = (c.get('title') or '').lower()
        penalty = 0
        if any(w in t_low for w in ['hour', '10 hours', 'loop', 'extended', 'full album']):
            penalty += 200
        if 'live' in t_low and 'live' not in title.lower():
            penalty += 20
        return diff + penalty

    candidates.sort(key=candidate_score)
    best = candidates[0]
    video_id = best.get('id')
    if not video_id or not re.match(r'^[A-Za-z0-9_-]{6,20}$', str(video_id)):
        return False, track_display, "no_video_id"

    video_url = f"https://www.youtube.com/watch?v={video_id}"

    # 2. Загрузка аудиопотока
    temp_uid = uuid.uuid4().hex[:6]
    temp_out_tmpl = os.path.join(DATA_DIR, f".temp_sp_{temp_uid}.%(ext)s")
    dl_cmd = [
        ytdlp_bin,
        "--newline",
        "--no-playlist",
        "--socket-timeout", "15",
        "-x", "--audio-format", "mp3", "--audio-quality", "0",
    ]
    if ffmpeg_bin:
        dl_cmd.extend(["--ffmpeg-location", os.path.dirname(ffmpeg_bin)])
    dl_cmd.extend(["-o", temp_out_tmpl, "--", video_url])

    popen_kwargs = dict(SUBPROCESS_KWARGS)
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True

    proc = None
    sp_cancelled = False

    def _cleanup_sp_temps():
        try:
            for f in os.listdir(DATA_DIR):
                if f.startswith(f".temp_sp_{temp_uid}") or f.startswith(f".temp_cov_{temp_uid}"):
                    try: os.remove(os.path.join(DATA_DIR, f))
                    except Exception: pass
        except Exception:
            pass

    try:
        proc = subprocess.Popen(
            dl_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **popen_kwargs
        )
        with tasks_lock:
            DOWNLOAD_PROCESSES[task_id] = proc

        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            with tasks_lock:
                if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                    sp_cancelled = True
                    break
            pct_match = re.search(r"\[download\]\s+([\d\.]+)%", line)
            if pct_match:
                raw_pct = float(pct_match.group(1))
                speed_m = re.search(r"at\s+([\d\.]+[A-Za-z/]+)", line)
                eta_m = re.search(r"ETA\s+([\d:]+)", line)
                with tasks_lock:
                    t = DOWNLOAD_TASKS.get(task_id)
                    if t and t.get("status") != "cancelled":
                        if speed_m:
                            t["speed"] = speed_m.group(1)
                        if eta_m:
                            t["eta"] = eta_m.group(1)
                        t["track_percent"] = min(100, round(raw_pct))
                        if item_total > 1:
                            overall = min(99, round(((item_curr - 1) + (raw_pct / 100.0)) / item_total * 100))
                            t["percent"] = overall
                            sp_str = f" • {t['speed']}" if t.get("speed") else ""
                            t["message"] = f"Трек {item_curr}/{item_total} ({round(raw_pct)}%){sp_str}"
                        else:
                            t["percent"] = min(99, round(raw_pct))
                            sp_str = f" • {t['speed']}" if t.get("speed") else ""
                            t["message"] = f"Загрузка ({round(raw_pct)}%){sp_str}"
        if sp_cancelled:
            # kill outside tasks_lock (kill_process_tree sleeps / runs taskkill)
            kill_process_tree(proc)
        proc.wait()
    finally:
        if proc is not None:
            if proc.poll() is None:
                kill_process_tree(proc)
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        with tasks_lock:
            DOWNLOAD_PROCESSES.pop(task_id, None)
        if sp_cancelled:
            _cleanup_sp_temps()

    if sp_cancelled:
        return False, track_display, "cancelled"

    with tasks_lock:
        sp_cancelled = DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled"
    if sp_cancelled:
        _cleanup_sp_temps()
        return False, track_display, "cancelled"

    temp_audio = None
    for f in os.listdir(DATA_DIR):
        if f.startswith(f".temp_sp_{temp_uid}") and not f.endswith(".jpg") and not f.endswith(".part"):
            temp_audio = os.path.join(DATA_DIR, f)
            break

    if not temp_audio or not os.path.exists(temp_audio):
        _cleanup_sp_temps()
        return False, track_display, "download_failed"

    # 3. Скачивание оригинальной обложки Spotify
    temp_cover = None
    try:
        if cover_url and urllib.parse.urlparse(cover_url).scheme == "https":
            temp_cover = os.path.join(DATA_DIR, f".temp_cov_{temp_uid}.jpg")
            try:
                with urllib.request.urlopen(urllib.request.Request(cover_url, headers={'User-Agent': 'Mozilla/5.0'}), context=get_secure_ssl_context(), timeout=10) as c_resp:
                    with open(temp_cover, 'wb') as cf:
                        cf.write(c_resp.read())
            except Exception:
                temp_cover = None

        # 4. Встраивание метаданных и обложки через FFmpeg
        clean_name = sanitize_filename(f"{artist} - {title}")
        if len(clean_name) > 180:
            clean_name = clean_name[:180].strip()
        clean_fname = clean_name + ".mp3"
        final_path = os.path.join(dest_dir, clean_fname)

        if ffmpeg_bin:
            ff_cmd = [ffmpeg_bin, "-y", "-i", temp_audio]
            if temp_cover and os.path.exists(temp_cover):
                ff_cmd.extend([
                    "-i", temp_cover,
                    "-map", "0:a", "-map", "1:v",
                    "-c:v", "mjpeg",
                    "-metadata:s:v", "title=Album cover",
                    "-metadata:s:v", "comment=Cover (front)"
                ])
            else:
                ff_cmd.extend(["-map", "0:a"])

            if temp_audio.lower().endswith(".mp3"):
                ff_cmd.extend(["-c:a", "copy"])
            else:
                ff_cmd.extend(["-c:a", "libmp3lame", "-b:a", "320k"])

            ff_cmd.extend([
                "-id3v2_version", "3",
                "-metadata", f"title={title}",
                "-metadata", f"artist={artist}"
            ])
            if album:
                ff_cmd.extend(["-metadata", f"album={album}"])
            if year:
                ff_cmd.extend(["-metadata", f"date={year}"])
            ff_cmd.append(final_path)

            try:
                res = subprocess.run(ff_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300, **SUBPROCESS_KWARGS)
                ff_ok = res.returncode == 0
            except subprocess.TimeoutExpired:
                ff_ok = False
            if not ff_ok or not os.path.exists(final_path):
                shutil.move(temp_audio, final_path)
        else:
            shutil.move(temp_audio, final_path)
    finally:
        # 5. Очистка временных файлов (включая ошибки/отмены)
        if temp_audio and os.path.exists(temp_audio):
            try: os.remove(temp_audio)
            except Exception: pass
        if temp_cover and os.path.exists(temp_cover):
            try: os.remove(temp_cover)
            except Exception: pass
        _cleanup_sp_temps()

    if out_info is not None and isinstance(out_info, dict):
        out_info["file"] = clean_fname
        out_info["is_preview"] = False

    return True, track_display, "ok"

def execute_spotify_download_task(task_id, url, target_folder, browser, mode="single", playlist_dir_name=None, base_dir=LIBRARY_DIR, optimize_fx=False):
    binary = find_ytdlp()
    if not binary:
        with tasks_lock:
            _safe_task_update(task_id, {
                "status": "error",
                "message": "yt-dlp не найден! Нажмите 'Установить софт'."
            })
        return

    ffmpeg_bin = find_ffmpeg()

    target_clean = _normalize_rel_folder(target_folder)
    dest_folder = os.path.abspath(os.path.join(base_dir, target_clean)) if target_clean else os.path.join(base_dir, "_INCOMING")
    if not is_safe_library_path(dest_folder, base_dir=base_dir, allow_base=False):
        dest_folder = os.path.join(base_dir, "_INCOMING")
    os.makedirs(dest_folder, exist_ok=True)

    with tasks_lock:
        _safe_task_update(task_id, {
            "status": "downloading",
            "message": "Подключение к каталогу Spotify...",
            "percent": 0
        })

    try:
        entity_type, entity_id, entity = get_spotify_embed_data(url)
        default_cover = get_spotify_image_url(entity)

        # 1. Одиночный трек или подкаст-эпизод
        if entity_type in ("track", "episode"):
            title = entity.get('title') or entity.get('name') or f"Track_{entity_id}"
            artists_list = [a.get('name', '') for a in entity.get('artists', []) if a.get('name')]
            artists = ', '.join(artists_list) or entity.get('subtitle') or 'Unknown Artist'
            duration_ms = entity.get('duration') or 0
            rel_date = (entity.get('releaseDate') or {}).get('isoString', '')
            year = rel_date[:4] if len(rel_date) >= 4 else ""

            ok, name, reason = download_single_spotify_track(
                task_id, binary, ffmpeg_bin,
                title=title, artist=artists, album="", year=year,
                duration_ms=duration_ms, cover_url=default_cover,
                dest_dir=dest_folder, item_curr=1, item_total=1
            )
            if not ok:
                if reason != "cancelled":
                    with tasks_lock:
                        _safe_task_update(task_id, {
                            "status": "error",
                            "message": f"Не удалось скачать трек Spotify: {reason}"
                        })
                return

            with tasks_lock:
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": f"Готово! {name}"
                })
            return

        # 2. Альбом
        if entity_type == "album":
            alb_title = entity.get('name') or entity.get('title') or f"Album_{entity_id}"
            alb_artist = (entity.get('subtitle') or '').replace('\xa0', ' ').strip()
            if not alb_artist and entity.get('artists'):
                alb_artist = ', '.join(a.get('name', '') for a in entity.get('artists', []) if a.get('name'))
            alb_artist = alb_artist or 'Unknown Artist'
            rel_date = (entity.get('releaseDate') or {}).get('isoString', '')
            year = rel_date[:4] if len(rel_date) >= 4 else ""

            folder_name = sanitize_filename(f"{alb_artist} - {alb_title}")
            album_dest_dir = os.path.join(dest_folder, folder_name)
            if not is_safe_library_path(album_dest_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки альбома")
            os.makedirs(album_dest_dir, exist_ok=True)

            raw_tracks = entity.get('trackList', [])
            if not raw_tracks:
                raise RuntimeError("В альбоме Spotify не найдено треков для загрузки")

            total = len(raw_tracks)
            with tasks_lock:
                _safe_task_update(task_id, {
                    "title": f"{alb_artist} — {alb_title}",
                    "item_total": total,
                    "item_curr": 1
                })

            downloaded_count = 0
            for idx, trk in enumerate(raw_tracks, 1):
                with tasks_lock:
                    if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                        return

                t_title = trk.get('title') or f"Track {idx}"
                t_sub = (trk.get('subtitle') or '').replace('\xa0', ' ').strip()
                t_artist = t_sub if t_sub else alb_artist
                t_dur = trk.get('duration') or 0

                ok, trk_name, _ = download_single_spotify_track(
                    task_id, binary, ffmpeg_bin,
                    title=t_title, artist=t_artist, album=alb_title, year=year,
                    duration_ms=t_dur, cover_url=default_cover,
                    dest_dir=album_dest_dir, item_curr=idx, item_total=total
                )
                if ok:
                    downloaded_count += 1

            if downloaded_count == 0:
                raise RuntimeError("Не удалось загрузить треки альбома из источника")

            with tasks_lock:
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": f"Альбом Spotify загружен ({downloaded_count}/{total} треков)! Папка: {folder_name}"
                })
            return

        # 3. Плейлист
        if entity_type == "playlist":
            pl_title = entity.get('title') or entity.get('name') or f"Playlist_{entity_id}"
            if playlist_dir_name:
                folder_name = playlist_dir_name.strip().lstrip('/\\')
            else:
                folder_name = sanitize_filename(pl_title)
            pl_dest_dir = os.path.abspath(os.path.join(dest_folder, folder_name))
            if not is_safe_library_path(pl_dest_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки плейлиста")
            os.makedirs(pl_dest_dir, exist_ok=True)

            raw_tracks = entity.get('trackList', [])
            if not raw_tracks:
                raise RuntimeError("В плейлисте Spotify не найдено треков для загрузки")

            meta = load_playlist_meta(pl_dest_dir)
            is_sync = bool(playlist_dir_name) or bool(meta)
            tracked = meta.get("tracks") if isinstance(meta.get("tracks"), dict) else {}
            meta["url"] = url
            meta["provider"] = "spotify"
            meta["tracks"] = tracked

            parsed_sp = []
            current_keys = set()
            for idx, trk in enumerate(raw_tracks, 1):
                t_title = trk.get('title') or f"Track {idx}"
                t_sub = (trk.get('subtitle') or '').replace('\xa0', ' ').strip()
                t_artist = t_sub if t_sub else 'Unknown Artist'
                t_dur = trk.get('duration') or 0
                t_key = trk.get('uri') or f"{t_artist} - {t_title}"
                is_playable = trk.get('isPlayable', True) is not False
                current_keys.add(t_key)
                clean_name = sanitize_filename(f"{t_artist} - {t_title}")
                if len(clean_name) > 180:
                    clean_name = clean_name[:180].strip()
                expected_fname = clean_name + ".mp3"
                parsed_sp.append((t_key, is_playable, t_title, t_artist, t_dur, expected_fname))

            removed_count = 0
            if is_sync:
                folder_rel = os.path.relpath(pl_dest_dir, base_dir).replace("\\", "/")
                for old_key in list(tracked.keys()):
                    if old_key not in current_keys:
                        old_rec = tracked.get(old_key)
                        old_file = old_rec.get("file") if isinstance(old_rec, dict) else None
                        if old_file and remove_track_file_and_metadata(folder_rel, old_file):
                            removed_count += 1
                        tracked.pop(old_key, None)

            to_download = []
            for item_sp in parsed_sp:
                t_key, is_playable, t_title, t_artist, t_dur, expected_fname = item_sp
                if not is_playable:
                    continue
                rec = tracked.get(t_key)
                rec_file = rec.get("file") if isinstance(rec, dict) else None
                if rec_file and os.path.isfile(os.path.join(pl_dest_dir, rec_file)):
                    continue
                if os.path.isfile(os.path.join(pl_dest_dir, expected_fname)):
                    tracked[t_key] = {"file": expected_fname, "is_preview": False}
                    continue
                to_download.append(item_sp)

            save_playlist_meta(pl_dest_dir, meta)

            if not to_download:
                with tasks_lock:
                    msg = f"Плейлист синхронизирован (+0, -{removed_count})" if removed_count else "Плейлист актуален, новых треков нет"
                    _safe_task_update(task_id, {
                        "title": pl_title,
                        "status": "finished",
                        "percent": 100,
                        "track_percent": 100,
                        "speed": "",
                        "eta": "",
                        "message": msg
                    })
                return

            total = len(to_download)
            with tasks_lock:
                _safe_task_update(task_id, {
                    "title": pl_title,
                    "item_total": total,
                    "item_curr": 1
                })

            downloaded_count = 0
            for idx, (t_key, _, t_title, t_artist, t_dur, _) in enumerate(to_download, 1):
                with tasks_lock:
                    if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                        return

                trk_out = {}
                ok, trk_name, _ = download_single_spotify_track(
                    task_id, binary, ffmpeg_bin,
                    title=t_title, artist=t_artist, album=pl_title, year="",
                    duration_ms=t_dur, cover_url=default_cover,
                    dest_dir=pl_dest_dir, item_curr=idx, item_total=total, out_info=trk_out
                )
                if ok:
                    downloaded_count += 1
                    if trk_out.get("file"):
                        tracked[t_key] = trk_out
                        save_playlist_meta(pl_dest_dir, meta)

            if downloaded_count == 0:
                raise RuntimeError("Не удалось загрузить треки плейлиста из источника")

            with tasks_lock:
                summary = f"Плейлист синхронизирован (+{downloaded_count}, -{removed_count})! Папка: {folder_name}" if is_sync else f"Плейлист Spotify загружен ({downloaded_count}/{total} треков)! Папка: {folder_name}"
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": summary
                })
            return

        # 4. Страница артиста (популярные треки)
        if entity_type == "artist":
            art_name = entity.get('name') or entity.get('title') or f"Artist_{entity_id}"
            folder_name = sanitize_filename(f"{art_name} - Top Tracks")
            art_dest_dir = os.path.join(dest_folder, folder_name)
            if not is_safe_library_path(art_dest_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки артиста")
            os.makedirs(art_dest_dir, exist_ok=True)

            raw_tracks = entity.get('trackList', [])
            if not raw_tracks:
                raise RuntimeError("У артиста Spotify не найдено треков для загрузки")

            total = len(raw_tracks)
            with tasks_lock:
                _safe_task_update(task_id, {
                    "title": f"{art_name} — Популярное",
                    "item_total": total,
                    "item_curr": 1
                })

            downloaded_count = 0
            for idx, trk in enumerate(raw_tracks, 1):
                with tasks_lock:
                    if DOWNLOAD_TASKS.get(task_id, {}).get("status") == "cancelled":
                        return

                t_title = trk.get('title') or f"Track {idx}"
                t_sub = (trk.get('subtitle') or '').replace('\xa0', ' ').strip()
                t_artist = t_sub if t_sub else art_name
                t_dur = trk.get('duration') or 0

                ok, trk_name, _ = download_single_spotify_track(
                    task_id, binary, ffmpeg_bin,
                    title=t_title, artist=t_artist, album="Top Tracks", year="",
                    duration_ms=t_dur, cover_url=default_cover,
                    dest_dir=art_dest_dir, item_curr=idx, item_total=total
                )
                if ok:
                    downloaded_count += 1

            if downloaded_count == 0:
                raise RuntimeError("Не удалось загрузить треки артиста из источника")

            with tasks_lock:
                _safe_task_update(task_id, {
                    "status": "finished",
                    "percent": 100,
                    "track_percent": 100,
                    "speed": "",
                    "eta": "",
                    "message": f"Треки артиста Spotify загружены ({downloaded_count}/{total} треков)! Папка: {folder_name}"
                })
            return

        raise RuntimeError(f"Неподдерживаемый тип материала Spotify: {entity_type}")

    except Exception as e:
        err_msg = str(e)
        with tasks_lock:
            _safe_task_update(task_id, {
                "status": "error",
                "message": f"Spotify: {err_msg}"
            })

def _is_soundcloud_collection(url):
    """Return True if URL points to a SoundCloud set, album, artist feed, or profile."""
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        if not (host == "soundcloud.com" or host.endswith(".soundcloud.com")):
            return False
        if host == "on.soundcloud.com":
            return False
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) == 1:
            return True
        if len(parts) >= 2 and parts[1] in ("sets", "tracks", "albums", "likes", "reposts", "popular-tracks"):
            return True
    except Exception:
        pass
    return False


def execute_download_task(task_id, url, target_folder, browser, mode="single", playlist_dir_name=None, base_dir=LIBRARY_DIR, optimize_fx=False):
    is_yandex_url = ("music.yandex." in url) or ("yandex.ru/album/" in url) or ("yandex.ru/artist/" in url) or ("yandex.ru/track/" in url)
    if is_yandex_url:
        execute_yandex_download_task(task_id, url, target_folder, browser, mode, playlist_dir_name=playlist_dir_name, base_dir=base_dir, optimize_fx=optimize_fx)
        if base_dir == FX_LIBRARY_DIR and optimize_fx:
            run_fx_batch_optimization()
        return

    if is_spotify_url(url):
        execute_spotify_download_task(task_id, url, target_folder, browser, mode, playlist_dir_name=playlist_dir_name, base_dir=base_dir, optimize_fx=optimize_fx)
        if base_dir == FX_LIBRARY_DIR and optimize_fx:
            run_fx_batch_optimization()
        return

    binary = find_ytdlp()
    if not binary:
        with tasks_lock:
            _safe_task_update(task_id, {
                "status": "error",
                "message": "yt-dlp не найден! Нажмите 'Установить софт'."
            })
        return

    is_yandex_url = ("music.yandex." in url) or ("yandex.ru/album/" in url) or ("yandex.ru/artist/" in url)
    is_pure_playlist = (
        ("/playlist?list=" in url) or 
        ("list=" in url and "v=" not in url) or
        ("/playlists/" in url) or
        ("/album/" in url and "/track/" not in url) or
        ("/artist/" in url) or
        _is_soundcloud_collection(url)
    )
    is_playlist_job = (mode == "playlist") or (mode == "auto" and is_pure_playlist)

    target_clean = (target_folder or '').strip().lstrip('/\\')
    dest_folder = os.path.abspath(os.path.join(base_dir, target_clean)) if target_clean else os.path.join(base_dir, "_INCOMING")
    if not is_safe_library_path(dest_folder, base_dir=base_dir, allow_base=False):
        dest_folder = os.path.join(base_dir, "_INCOMING")
    os.makedirs(dest_folder, exist_ok=True)

    forced_pl_dir = None
    if is_playlist_job:
        if playlist_dir_name:
            pl_folder_clean = playlist_dir_name.strip().lstrip('/\\')
            forced_pl_dir = os.path.abspath(os.path.join(dest_folder, pl_folder_clean))
            if not is_safe_library_path(forced_pl_dir, base_dir=base_dir, allow_base=False):
                raise RuntimeError("Недопустимое имя папки плейлиста")
            os.makedirs(forced_pl_dir, exist_ok=True)
            out_tmpl = os.path.join(forced_pl_dir, "%(title)s.%(ext)s")
            archive_file = os.path.join(forced_pl_dir, ".ytdlp_archive.txt")
        else:
            out_tmpl = os.path.join(dest_folder, "%(playlist_title,album,playlist)s", "%(title)s.%(ext)s")
            archive_file = None
        clean_url = url.split('&t=')[0].split('?t=')[0]
        cmd = [
            binary,
            "--newline",
            "--yes-playlist",
            "--no-overwrites",
            "--socket-timeout", "10",
            "-x", "--audio-format", "mp3", "--audio-quality", "0",
            "--write-thumbnail", "--convert-thumbnails", "jpg",
            "--embed-thumbnail", "--add-metadata",
            "--ignore-errors",
            "-o", out_tmpl
        ]
        if archive_file:
            cmd.extend(["--download-archive", archive_file])
    else:
        out_tmpl = os.path.join(dest_folder, "%(title)s.%(ext)s")
        clean_url = extract_single_track_url(url)
        cmd = [
            binary,
            "--newline",
            "--no-playlist",
            "--playlist-items", "1",
            "--socket-timeout", "10",
            "-x", "--audio-format", "mp3", "--audio-quality", "0",
            "--write-thumbnail", "--convert-thumbnails", "jpg",
            "--embed-thumbnail", "--add-metadata",
            "-o", out_tmpl
        ]

    # Проверка и настройка куки:
    # Если куки не выбраны явно, но загружен user_cookies.txt — используем его автоматически (в т.ч. для YouTube и Яндекс.Музыки)
    if (not browser or browser == "none") and os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0:
        browser = "file"
    elif is_yandex_url and (not browser or browser == "none"):
        with tasks_lock:
            _safe_task_update(task_id, {
                "status": "error",
                "message": "Для Яндекс.Музыки требуются куки с подпиской Яндекс Плюс! Выберите браузер или загрузите cookies.txt."
            })
        return

    # Разделение независимых режимов куки:
    if browser == "file":
        if os.path.exists(USER_COOKIE_FILE):
            cmd.extend(["--cookies", USER_COOKIE_FILE])
        else:
            with tasks_lock:
                _safe_task_update(task_id, {
                    "status": "error",
                    "message": "Файл cookies.txt не загружен! Нажмите кнопку 📄 Cookies в панели управления."
                })
            return
    elif browser == "yandex":
        yandex_prof = find_yandex_browser_profile()
        if yandex_prof:
            cmd.extend(["--cookies-from-browser", f"chromium:{yandex_prof}"])
        elif os.path.exists(USER_COOKIE_FILE):
            cmd.extend(["--cookies", USER_COOKIE_FILE])
        else:
            with tasks_lock:
                _safe_task_update(task_id, {
                    "status": "error",
                    "message": "Профиль Яндекс.Браузера не найден! Закройте браузер или загрузите cookies.txt (расширение «Get cookies.txt LOCALLY»)."
                })
            return
    elif browser in ("safari", "chrome", "firefox", "opera", "edge", "brave"):
        cmd.extend(["--cookies-from-browser", browser])

    # "--" ends option parsing: the URL can never be interpreted as a yt-dlp flag
    cmd.extend(["--", clean_url])

    with tasks_lock:
        _safe_task_update(task_id, {
            "status": "downloading",
            "message": "Подключение к источнику...",
            "percent": 0
        })

    last_lines = []
    last_error_line = ""
    detected_pl_dir = forced_pl_dir
    proc = None
    stop_requested = False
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
            encoding="utf-8",
            errors="replace",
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
                task = DOWNLOAD_TASKS.get(task_id)
                if not task or task.get("status") == "cancelled":
                    # kill happens after the loop, outside tasks_lock (kill_process_tree sleeps / runs taskkill)
                    stop_requested = True
                    break

                if not task.get("title"):
                    title_m = re.search(r"(?:Destination:\s+|\[download\]\s+Destination:\s+|\[ExtractAudio\]\s+Destination:\s+)(.+?\.(?:mp3|m4a|webm|opus|wav|ogg|part|mkv|flv))", line)
                    if title_m:
                        fpath = title_m.group(1).strip()
                        if is_playlist_job and not detected_pl_dir:
                            cand_dir = os.path.abspath(os.path.dirname(fpath))
                            if cand_dir != os.path.abspath(dest_folder) and is_safe_library_path(cand_dir, allow_base=False):
                                detected_pl_dir = cand_dir
                        fname = os.path.basename(fpath)
                        base_t = os.path.splitext(fname)[0]
                        if base_t.endswith('.part'):
                            base_t = os.path.splitext(base_t)[0]
                        if base_t:
                            task["title"] = base_t
                    else:
                        pl_title_m = re.search(r"Downloading playlist:\s+(.+)$", line)
                        if pl_title_m:
                            task["title"] = pl_title_m.group(1).strip()

                pl_match = re.search(r"\[download\]\s+Downloading item\s+(\d+)\s+of\s+(\d+)", line)
                if pl_match:
                    task["item_curr"] = int(pl_match.group(1))
                    task["item_total"] = int(pl_match.group(2))
                    task["message"] = f"Трек {task['item_curr']}/{task['item_total']}..."

                pct_match = re.search(r"\[download\]\s+([\d\.]+)%", line)
                if pct_match:
                    raw_pct = float(pct_match.group(1))
                    speed_m = re.search(r"at\s+([\d\.]+[A-Za-z/]+)", line)
                    eta_m = re.search(r"ETA\s+([\d:]+)", line)
                    if speed_m:
                        task["speed"] = speed_m.group(1)
                    if eta_m:
                        task["eta"] = eta_m.group(1)

                    if task.get("item_total") and task["item_total"] > 1:
                        c = task.get("item_curr", 1)
                        tot = task["item_total"]
                        overall = min(99, round(((c - 1) + (raw_pct / 100.0)) / tot * 100))
                        task["percent"] = overall
                        task["track_percent"] = min(100, round(raw_pct))
                        sp_str = f" • {task['speed']}" if task.get("speed") else ""
                        eta_str = f" • ETA {task['eta']}" if task.get("eta") else ""
                        task["message"] = f"Трек {c}/{tot} ({task['track_percent']}%){sp_str}{eta_str}"
                    else:
                        task["percent"] = min(99, round(raw_pct))
                        sp_str = f" • {task['speed']}" if task.get("speed") else ""
                        eta_str = f" • ETA {task['eta']}" if task.get("eta") else ""
                        task["message"] = f"Скачивание: {task['percent']}%{sp_str}{eta_str}"
                elif "[ExtractAudio]" in line:
                    task["status"] = "processing"
                    if not task.get("item_total"):
                        task["percent"] = 98
                    task["message"] = "Конвертация в MP3..."
                elif "[Thumbnails]" in line or "[EmbedThumbnail]" in line:
                    task["message"] = "Вшивание обложки..."

        if stop_requested:
            kill_process_tree(proc)
        proc.wait()

        with tasks_lock:
            task = DOWNLOAD_TASKS.get(task_id)
            if task and task.get("status") != "cancelled":
                if proc.returncode == 0:
                    if is_playlist_job and detected_pl_dir and os.path.isdir(detected_pl_dir) and base_dir == LIBRARY_DIR:
                        pl_meta = load_playlist_meta(detected_pl_dir)
                        pl_meta["url"] = url
                        pl_meta["provider"] = "ytdlp"
                        save_playlist_meta(detected_pl_dir, pl_meta)
                    if base_dir == FX_LIBRARY_DIR and optimize_fx:
                        task["message"] = "Оптимизация FX в .m4a..."
                        scan_root = detected_pl_dir if (detected_pl_dir and os.path.isdir(detected_pl_dir)) else dest_folder
                        for r_dir, _, r_files in os.walk(scan_root):
                            for rf in sorted(r_files):
                                if os.path.splitext(rf)[1].lower() in AUDIO_EXTENSIONS and os.path.splitext(rf)[1].lower() != ".m4a":
                                    optimize_single_fx_file(os.path.join(r_dir, rf))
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
        if proc is not None:
            if proc.poll() is None:
                kill_process_tree(proc)
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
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

def norm_fav(s):
    return unicodedata.normalize("NFC", (s or "").replace("\\", "/").replace("\u2019", "'").replace("\u02bc", "'")).strip().lower()

def load_config():
    with config_lock:
        data = None
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = None

        backup_data = None
        if os.path.exists(BACKUP_CONFIG_FILE):
            try:
                with open(BACKUP_CONFIG_FILE, "r", encoding="utf-8") as f:
                    backup_data = json.load(f)
            except Exception:
                backup_data = None

        legacy_data = None
        if os.path.exists(OLD_CONFIG_FILE):
            try:
                with open(OLD_CONFIG_FILE, "r", encoding="utf-8") as f:
                    legacy_data = json.load(f)
            except Exception:
                legacy_data = None

        default_cfg = {
            "order": {},
            "folder_decks": {},
            "decks": {
                "1": {"volume": 0.7},
                "2": {"volume": 0.7},
                "3": {"volume": 0.7},
                "4": {"volume": 0.7}
            },
            "deck_folders": {"1": [], "2": [], "3": [], "4": []},
            "durations": {},
            "durations_mtime": {},
            "favorites": [],
            "presets": {},
            "scene_presets": [
                {"id": 1, "name": "", "folder": ""},
                {"id": 2, "name": "", "folder": ""},
                {"id": 3, "name": "", "folder": ""},
                {"id": 4, "name": "", "folder": ""},
                {"id": 5, "name": "", "folder": ""},
                {"id": 6, "name": "", "folder": ""},
            ]
        }

        cfg = data if isinstance(data, dict) else default_cfg.copy()
        for k, v in default_cfg.items():
            if k not in cfg:
                cfg[k] = v

        if "scene_presets" not in cfg or not isinstance(cfg.get("scene_presets"), list) or len(cfg["scene_presets"]) < 6:
            cur_presets = cfg.get("scene_presets", [])
            if not isinstance(cur_presets, list):
                cur_presets = []
            while len(cur_presets) < 6:
                cur_presets.append({"id": len(cur_presets) + 1, "name": "", "folder": ""})
            cfg["scene_presets"] = cur_presets[:6]

        # Миграция старых буквенных дек A, B, C, D -> 1, 2, 3, 4
        deck_map = {"A": "1", "B": "2", "C": "3", "D": "4"}
        for sec in ("decks", "deck_folders"):
            if sec in cfg and isinstance(cfg[sec], dict):
                for old_k, new_k in deck_map.items():
                    if old_k in cfg[sec]:
                        if new_k not in cfg[sec] or not cfg[sec][new_k]:
                            cfg[sec][new_k] = cfg[sec][old_k]
                        cfg[sec].pop(old_k, None)

        # Автоматическое восстановление избранного и настроек дек из бэкапа или старого пути
        for fallback in (backup_data, legacy_data):
            if fallback and isinstance(fallback, dict):
                # Миграция в fallback
                for sec in ("decks", "deck_folders"):
                    if sec in fallback and isinstance(fallback[sec], dict):
                        for old_k, new_k in deck_map.items():
                            if old_k in fallback[sec]:
                                if new_k not in fallback[sec] or not fallback[sec][new_k]:
                                    fallback[sec][new_k] = fallback[sec][old_k]
                                fallback[sec].pop(old_k, None)

                if not cfg.get("favorites") and fallback.get("favorites"):
                    cfg["favorites"] = fallback["favorites"]
                if not any(cfg.get("deck_folders", {}).values()) and any(fallback.get("deck_folders", {}).values()):
                    cfg["deck_folders"] = fallback["deck_folders"]
                if not cfg.get("presets") and fallback.get("presets"):
                    cfg["presets"] = fallback["presets"]
                if not cfg.get("order") and fallback.get("order"):
                    cfg["order"] = fallback["order"]

        return cfg

def save_config(cfg):
    with config_lock:
        if not isinstance(cfg, dict):
            return
        try:
            tmp_file = f"{CONFIG_FILE}.tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, CONFIG_FILE)

            # Сохраняем дубликат бэкапа, если есть избранные треки или назначенные деки
            if cfg.get("favorites") or any(cfg.get("deck_folders", {}).values()):
                tmp_backup = f"{BACKUP_CONFIG_FILE}.tmp"
                with open(tmp_backup, "w", encoding="utf-8") as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=2)
                os.replace(tmp_backup, BACKUP_CONFIG_FILE)
        except Exception:
            pass

def probe_file_duration(filepath):
    if not filepath or not os.path.exists(filepath):
        return 0

    if sys.platform == "darwin":
        try:
            res = subprocess.run(["afinfo", filepath], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=5)
            for line in res.stdout.splitlines():
                if "duration" in line.lower():
                    parts = line.split(":")[-1].strip().split()
                    if parts:
                        return round(float(parts[0]))
        except Exception:
            pass

    probe_bin = find_ffprobe()
    if probe_bin:
        try:
            cmd = [
                probe_bin,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                "--",
                filepath
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=5, **SUBPROCESS_KWARGS)
            val = res.stdout.strip()
            if val:
                return round(float(val))
        except Exception:
            pass

    return 0

FX_OPT_LOCK = threading.Lock()
FX_OPT_STATE = {
    "running": False,
    "total": 0,
    "done": 0,
    "current": "",
    "saved_bytes": 0,
    "errors": [],
    "last_summary": "",
}


def _probe_fx_audio_info(filepath):
    """Return (duration_sec, bitrate_kbps) using ffprobe."""
    probe_bin = find_ffprobe()
    if not probe_bin or not os.path.exists(filepath):
        return 0.0, 0
    try:
        cmd = [probe_bin, "-v", "quiet", "-print_format", "json", "-show_format", "--", filepath]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=10, **SUBPROCESS_KWARGS)
        fmt = json.loads(res.stdout or "{}").get("format", {})
        dur = float(fmt.get("duration", 0.0) or 0.0)
        br = int(fmt.get("bit_rate", 0) or 0) // 1000
        return dur, br
    except Exception:
        return 0.0, 0


def _detect_aac_encoder(ffmpeg_bin):
    try:
        res = subprocess.run([ffmpeg_bin, "-encoders"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5, **SUBPROCESS_KWARGS)
        if "aac_at" in (res.stdout or ""):
            return "aac_at"
    except Exception:
        pass
    return "aac"


def list_pending_fx_files():
    """Fast scan of FX_LIBRARY_DIR for audio files needing M4A optimization."""
    if not os.path.exists(FX_LIBRARY_DIR):
        return []
    with config_lock:
        durations = load_config().get("durations", {})
    pending = []
    for root, _, files in os.walk(FX_LIBRARY_DIR):
        for fname in sorted(files):
            if fname.startswith(".") or ".opt_tmp." in fname:
                continue
            ext = os.path.splitext(fname)[1].lower()
            if ext not in AUDIO_EXTENSIONS:
                continue
            fpath = os.path.join(root, fname)
            if ext != ".m4a":
                pending.append(fpath)
                continue
            rel = os.path.relpath(fpath, FX_LIBRARY_DIR).replace("\\", "/")
            dur = float(durations.get(f"/fx_library/{rel}") or 0)
            if dur > 10:
                bytes_per_sec = os.path.getsize(fpath) / dur
                if bytes_per_sec > 15500:  # > ~124 kbps
                    pending.append(fpath)
    return pending


def optimize_single_fx_file(src_path, bitrate="96k", halve=True):
    """Convert one FX audio file to 96kbps M4A (+faststart), halving >10m tracks with 6s loop crossfade."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        return False, "ffmpeg не найден", 0, 0
    if not os.path.exists(src_path) or not is_safe_library_path(src_path, base_dir=FX_LIBRARY_DIR, allow_base=False):
        return False, "Недопустимый путь FX", 0, 0

    base, ext = os.path.splitext(src_path)
    ext_low = ext.lower()
    dst_path = base + ".m4a"
    tmp_path = base + ".opt_tmp.m4a"
    old_size = os.path.getsize(src_path)
    if os.path.exists(tmp_path):
        try:
            os.remove(tmp_path)
        except Exception:
            pass

    try:
        dur, br = _probe_fx_audio_info(src_path)
        if dur <= 0:
            dur = float(probe_file_duration(src_path) or 0)
        if dur <= 0:
            return False, f"Не удалось определить длительность: {os.path.basename(src_path)}", old_size, old_size
        if ext_low == ".m4a" and br > 0 and br <= 115:
            return True, "already_optimized", old_size, old_size

        fade_sec = 6.0
        min_floor = 600.0
        target_dur = max(min_floor, dur / 2.0) if (halve and dur > min_floor) else dur
        can_seam = (dur >= target_dur + fade_sec) and (target_dur > fade_sec * 3)
        encoder = _detect_aac_encoder(ffmpeg_bin)

        cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
        if can_seam:
            cmd += ["-t", f"{target_dur + fade_sec + 2.0:.3f}"]
        cmd += ["-i", src_path, "-vn"]

        if can_seam:
            fc = (
                f"[0:a]atrim=start=0:end={fade_sec},asetpts=PTS-STARTPTS[head];"
                f"[0:a]atrim=start={fade_sec}:end={target_dur:.3f},asetpts=PTS-STARTPTS[body];"
                f"[0:a]atrim=start={target_dur:.3f}:end={target_dur + fade_sec:.3f},asetpts=PTS-STARTPTS[tail];"
                f"[tail][head]acrossfade=d={fade_sec}:c1=qsin:c2=qsin[seam];"
                f"[seam][body]concat=n=2:v=0:a=1[out]"
            )
            cmd += ["-filter_complex", fc, "-map", "[out]"]
        elif target_dur < dur - 1.0:
            cmd += ["-t", f"{target_dur:.3f}"]

        cmd += [
            "-c:a", encoder,
            "-b:a", bitrate,
            "-ar", "48000",
            "-movflags", "+faststart",
            "-f", "ipod",
            tmp_path,
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **SUBPROCESS_KWARGS)

        new_dur, _ = _probe_fx_audio_info(tmp_path)
        new_size = os.path.getsize(tmp_path)
        if new_size < 4096 or (new_dur > 0 and abs(new_dur - target_dur) > 12.0):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            return False, f"Ошибка проверки .m4a для {os.path.basename(src_path)}", old_size, old_size

        os.replace(tmp_path, dst_path)
        if ext_low != ".m4a" and os.path.exists(src_path):
            os.remove(src_path)

        rel_old = os.path.relpath(src_path, FX_LIBRARY_DIR).replace("\\", "/")
        rel_new = os.path.relpath(dst_path, FX_LIBRARY_DIR).replace("\\", "/")
        with config_lock:
            cfg = load_config()
            durs = cfg.setdefault("durations", {})
            durs.pop(f"/fx_library/{rel_old}", None)
            if new_dur > 0:
                durs[f"/fx_library/{rel_new}"] = round(new_dur, 2)
            save_config(cfg)

        return True, rel_new, old_size, new_size
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return False, f"{os.path.basename(src_path)}: {e}", old_size, old_size


def run_fx_batch_optimization():
    """Single-flight background batch optimizer for FX_LIBRARY_DIR."""
    if not FX_OPT_LOCK.acquire(blocking=False):
        return False
    try:
        pending = list_pending_fx_files()
        FX_OPT_STATE.update({
            "running": True,
            "total": len(pending),
            "done": 0,
            "current": "",
            "saved_bytes": 0,
            "errors": [],
            "last_summary": "",
        })
        saved = 0
        errors = []
        for idx, fpath in enumerate(pending, 1):
            FX_OPT_STATE["current"] = os.path.basename(fpath)
            ok, msg, old_sz, new_sz = optimize_single_fx_file(fpath)
            if ok:
                saved += max(0, old_sz - new_sz)
            else:
                errors.append(msg)
            FX_OPT_STATE["done"] = idx
            FX_OPT_STATE["saved_bytes"] = saved
            FX_OPT_STATE["errors"] = errors[:10]

        FX_OPT_STATE["current"] = ""
        FX_OPT_STATE["last_summary"] = (
            f"Готово: {len(pending) - len(errors)}/{len(pending)}, "
            f"сэкономлено {saved / (1024 * 1024):.1f} МБ"
        )
        return True
    finally:
        FX_OPT_STATE["running"] = False
        FX_OPT_LOCK.release()

_SCAN_PENDING = {"pending": False, "force": False}

def run_duration_scanner(force=False):
    global SCAN_STATE
    with scan_lock:
        if SCAN_STATE["active"]:
            _SCAN_PENDING["pending"] = True
            _SCAN_PENDING["force"] = _SCAN_PENDING["force"] or bool(force)
            return
        SCAN_STATE["active"] = True
        _SCAN_PENDING["pending"] = False
        _SCAN_PENDING["force"] = False

    try:
        while True:
            cfg = load_config()
            durations = dict(cfg.get("durations", {}))
            durations_mtime = dict(cfg.get("durations_mtime", {}))
            audio_exts = AUDIO_EXTENSIONS

            existing_keys = set()
            tasks = []
            for root, _, files in os.walk(LIBRARY_DIR):
                for f in sorted(files):
                    _, ext = os.path.splitext(f)
                    if ext.lower() in audio_exts:
                        full_p = os.path.join(root, f)
                        rel_p = os.path.relpath(full_p, LIBRARY_DIR).replace("\\", "/")
                        key = f"/library/{rel_p}"
                        existing_keys.add(key)
                        try:
                            cur_mtime = round(os.path.getmtime(full_p))
                        except Exception:
                            cur_mtime = 0
                        cached_mtime = durations_mtime.get(key, 0)
                        cached_dur = durations.get(key, 0)
                        if force or key not in durations or cached_dur == 0 or cached_mtime != cur_mtime:
                            tasks.append((full_p, key, f, cur_mtime))

            total_files = len(tasks)
            with scan_lock:
                SCAN_STATE["total"] = total_files
                SCAN_STATE["done"] = 0
                SCAN_STATE["remaining"] = total_files
                SCAN_STATE["percent"] = 100 if total_files == 0 else 0
                SCAN_STATE["current_file"] = ""

            to_remove = [k for k in list(durations.keys()) if k not in existing_keys and not k.startswith("/fx_library/")]
            probed_updates = {}

            if total_files > 0:
                def process_one(task):
                    filepath, key, filename, cur_mtime = task
                    with scan_lock:
                        SCAN_STATE["current_file"] = filename
                    dur = probe_file_duration(filepath)
                    with scan_lock:
                        if dur > 0:
                            probed_updates[key] = (dur, cur_mtime)
                        SCAN_STATE["done"] += 1
                        done = SCAN_STATE["done"]
                        SCAN_STATE["remaining"] = total_files - done
                        SCAN_STATE["percent"] = round((done / total_files) * 100)

                with ThreadPoolExecutor(max_workers=4) as executor:
                    list(executor.map(process_one, tasks))

            if to_remove or probed_updates:
                with config_lock:
                    fresh_cfg = load_config()
                    cur_durs = fresh_cfg.setdefault("durations", {})
                    cur_mtimes = fresh_cfg.setdefault("durations_mtime", {})
                    for k in to_remove:
                        rel_k = k[len("/library/"):].lstrip("/") if k.startswith("/library/") else ""
                        disk_p = os.path.join(LIBRARY_DIR, rel_k) if rel_k else ""
                        if not disk_p or not os.path.exists(disk_p):
                            cur_durs.pop(k, None)
                            cur_mtimes.pop(k, None)
                    for k, (dur, mtime) in probed_updates.items():
                        rel_k = k[len("/library/"):].lstrip("/") if k.startswith("/library/") else ""
                        disk_p = os.path.join(LIBRARY_DIR, rel_k) if rel_k else ""
                        try:
                            if disk_p and os.path.isfile(disk_p) and round(os.path.getmtime(disk_p)) == mtime:
                                cur_durs[k] = dur
                                cur_mtimes[k] = mtime
                        except Exception:
                            pass
                    save_config(fresh_cfg)

            with scan_lock:
                if _SCAN_PENDING["pending"]:
                    force = _SCAN_PENDING["force"]
                    _SCAN_PENDING["pending"] = False
                    _SCAN_PENDING["force"] = False
                    continue
                SCAN_STATE["active"] = False
                SCAN_STATE["current_file"] = ""
                SCAN_STATE["remaining"] = 0
                SCAN_STATE["percent"] = 100
                break
    finally:
        with scan_lock:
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

def scan_audio_subfolder(sub_path, cat_name, playlist_name, durations, durations_mtime=None, genre=None, theme=None):
    audio_exts = AUDIO_EXTENSIONS
    img_exts = IMAGE_EXTENSIONS
    if durations_mtime is None:
        durations_mtime = {}

    tracks = []
    missing_tasks = []
    cover_url = ""
    try:
        entries = sorted(os.listdir(sub_path))
    except Exception:
        return None, []

    enc_cat = urllib.parse.quote(cat_name)
    enc_pl = urllib.parse.quote(playlist_name)
    img_dict = {}
    audio_norms = set()
    first_img = None
    folder_default_cover = None
    folder_cover_names = {"cover", "folder", "album", "front", norm(playlist_name)}

    for f in entries:
        base, ext = os.path.splitext(f)
        ext_l = ext.lower()
        if ext_l in img_exts:
            if first_img is None:
                first_img = f
            nb = norm(base)
            img_dict[nb] = f
            if nb in folder_cover_names:
                folder_default_cover = f
        elif ext_l in audio_exts:
            audio_norms.add(norm(base))

    chosen_pl_img = folder_default_cover or first_img
    if chosen_pl_img:
        cover_url = f"/library/{enc_cat}/{enc_pl}/{urllib.parse.quote(chosen_pl_img)}"

    for f in entries:
        base, ext = os.path.splitext(f)
        if ext.lower() in audio_exts:
            enc_f = urllib.parse.quote(f)
            rel_url = f"/library/{enc_cat}/{enc_pl}/{enc_f}"
            raw_key = f"/library/{cat_name}/{playlist_name}/{f}"
            full_f_path = os.path.join(sub_path, f)

            try:
                cur_mtime = round(os.path.getmtime(full_f_path))
            except Exception:
                cur_mtime = 0

            dur = durations.get(raw_key, durations.get(rel_url, 0))
            cached_mtime = durations_mtime.get(raw_key, 0)
            if dur == 0 or (cached_mtime > 0 and cached_mtime != cur_mtime):
                missing_tasks.append((full_f_path, raw_key, cur_mtime))

            n_audio = norm(base)
            matched_img = img_dict.get(n_audio)
            if not matched_img:
                for img_norm, real_img in img_dict.items():
                    if img_norm not in audio_norms and img_norm not in folder_cover_names:
                        if (img_norm in n_audio) or (n_audio in img_norm):
                            matched_img = real_img
                            break

            if matched_img:
                track_cover = f"/library/{enc_cat}/{enc_pl}/{urllib.parse.quote(matched_img)}"
            else:
                full_clean = full_f_path.replace("\\", "/")
                track_cover = f"/api/cover?path={urllib.parse.quote(full_clean)}"
                if folder_default_cover:
                    fb_clean = os.path.join(sub_path, folder_default_cover).replace("\\", "/")
                    track_cover += f"&fallback={urllib.parse.quote(fb_clean)}"

            tr_item = {
                "title": base,
                "file": f,
                "folder": f"{cat_name}/{playlist_name}",
                "url": rel_url,
                "cover": track_cover,
                "duration": dur
            }
            if genre:
                tr_item["genre"] = genre
            if theme:
                tr_item["theme"] = theme
            tracks.append(tr_item)

    if not cover_url and tracks:
        cover_url = tracks[0]["cover"]

    pl_meta = load_playlist_meta(sub_path)
    pl_res = {
        "type": "playlist",
        "title": playlist_name,
        "folder": cat_name,
        "playlist_name": playlist_name,
        "source_url": pl_meta.get("url", ""),
        "cover": cover_url or "",
        "track_count": len(tracks),
        "tracks": tracks
    }
    if genre:
        pl_res["genre"] = genre
    if theme:
        pl_res["theme"] = theme

    return pl_res, missing_tasks

def migrate_library_to_genres():
    if not os.path.exists(LIBRARY_DIR):
        return
    with config_lock:
        try:
            cfg = load_config()
            if cfg.get("genre_hierarchy_v1") and (cfg.get("presets_hierarchy_v1") or not cfg.get("presets")):
                return
            default_genre = "Основное"
            main_genre_path = os.path.join(LIBRARY_DIR, default_genre)
            healed_folders = []

            if healed_folders:
                old_durations = cfg.get("durations", {})
                if isinstance(old_durations, dict):
                    new_durations = {}
                    for k, v in old_durations.items():
                        if not isinstance(k, str):
                            continue
                        updated_k = k
                        for hf in healed_folders:
                            prefix = f"/library/{default_genre}/{hf}/"
                            if k.startswith(prefix):
                                updated_k = f"/library/{hf}/" + k[len(prefix):]
                                break
                        new_durations[updated_k] = v
                    cfg["durations"] = new_durations

                old_mtime = cfg.get("durations_mtime", {})
                if isinstance(old_mtime, dict):
                    new_mtime = {}
                    for k, v in old_mtime.items():
                        if not isinstance(k, str):
                            continue
                        updated_k = k
                        for hf in healed_folders:
                            prefix = f"/library/{default_genre}/{hf}/"
                            if k.startswith(prefix):
                                updated_k = f"/library/{hf}/" + k[len(prefix):]
                                break
                        new_mtime[updated_k] = v
                    cfg["durations_mtime"] = new_mtime

                old_favs = cfg.get("favorites", [])
                if isinstance(old_favs, list):
                    new_favs = []
                    for fav in old_favs:
                        if not isinstance(fav, str):
                            continue
                        updated_fav = fav
                        for hf in healed_folders:
                            target_prefix = f"{default_genre}/{hf}"
                            if fav == target_prefix:
                                updated_fav = hf
                                break
                            elif fav.startswith(f"{target_prefix}/"):
                                updated_fav = hf + fav[len(target_prefix):]
                                break
                        new_favs.append(updated_fav)
                    cfg["favorites"] = new_favs

                old_df = cfg.get("deck_folders", {})
                if isinstance(old_df, dict):
                    new_df = {}
                    for d, f_list in old_df.items():
                        if not isinstance(f_list, list):
                            continue
                        new_f_list = []
                        for f in f_list:
                            if not isinstance(f, str):
                                continue
                            updated_f = f
                            for hf in healed_folders:
                                target_prefix = f"{default_genre}/{hf}"
                                if f == target_prefix:
                                    updated_f = hf
                                    break
                                elif f.startswith(f"{target_prefix}/"):
                                    updated_f = hf + f[len(target_prefix):]
                                    break
                            new_f_list.append(updated_f)
                        new_df[d] = new_f_list
                    cfg["deck_folders"] = new_df

                old_scenes = cfg.get("scene_presets", [])
                if isinstance(old_scenes, list):
                    for sc in old_scenes:
                        if isinstance(sc, dict) and sc.get("folder"):
                            f_val = sc["folder"]
                            for hf in healed_folders:
                                target_prefix = f"{default_genre}/{hf}"
                                if f_val == target_prefix:
                                    sc["folder"] = hf
                                    break
                                elif f_val.startswith(f"{target_prefix}/"):
                                    sc["folder"] = hf + f_val[len(target_prefix):]
                                    break

                save_config(cfg)

            # 2. Migrate deck mix presets if unmigrated
            presets = cfg.get("presets", {})
            if presets and isinstance(presets, dict) and not cfg.get("presets_hierarchy_v1"):
                changed_presets = False
                for p_name, p_val in presets.items():
                    if not isinstance(p_val, dict):
                        continue
                    df = p_val.get("deck_folders", {})
                    if isinstance(df, dict):
                        for dk, flist in df.items():
                            if isinstance(flist, list):
                                new_flist = []
                                for f in flist:
                                    if f and isinstance(f, str) and "/" not in f and not f.startswith("."):
                                        cand = os.path.join(LIBRARY_DIR, default_genre, f)
                                        if os.path.exists(cand):
                                            new_flist.append(f"{default_genre}/{f}")
                                            changed_presets = True
                                            continue
                                    new_flist.append(f)
                                df[dk] = new_flist
                    dks = p_val.get("decks", {})
                    if isinstance(dks, dict):
                        for dk, dk_val in dks.items():
                            if isinstance(dk_val, dict):
                                trk = dk_val.get("track")
                                if isinstance(trk, dict) and trk.get("folder"):
                                    f = trk["folder"]
                                    if f and isinstance(f, str) and "/" not in f and not f.startswith("."):
                                        cand = os.path.join(LIBRARY_DIR, default_genre, f)
                                        if os.path.exists(cand):
                                            trk["folder"] = f"{default_genre}/{f}"
                                            changed_presets = True
                cfg["presets_hierarchy_v1"] = True
                save_config(cfg)

            if cfg.get("genre_hierarchy_v1"):
                if not cfg.get("genre_self_heal_v1"):
                    cfg["genre_self_heal_v1"] = True
                    save_config(cfg)
                return

            try:
                entries = [e for e in sorted(os.listdir(LIBRARY_DIR)) if not e.startswith(".") and os.path.isdir(os.path.join(LIBRARY_DIR, e))]
            except Exception:
                entries = []

            if not entries:
                cfg["genre_hierarchy_v1"] = True
                cfg["genre_self_heal_v1"] = True
                save_config(cfg)
                return

            genre_path = os.path.join(LIBRARY_DIR, default_genre)
            moved_folders = []
            for entry in entries:
                if entry in (default_genre, "bin", "backups"):
                    continue
                src = os.path.join(LIBRARY_DIR, entry)
                try:
                    entry_items = os.listdir(src)
                except Exception:
                    continue
                entry_subdirs = [s for s in entry_items if os.path.isdir(os.path.join(src, s)) and not s.startswith(".")]
                entry_audio = [s for s in entry_items if os.path.isfile(os.path.join(src, s)) and os.path.splitext(s)[1].lower() in AUDIO_EXTENSIONS]
                # If directory has subdirectories (catalogs) and no direct audio, it is ALREADY a Genre!
                if len(entry_subdirs) > 0 and len(entry_audio) == 0:
                    continue

                os.makedirs(genre_path, exist_ok=True)
                dst = os.path.join(genre_path, entry)
                try:
                    if os.path.exists(dst):
                        for sub in os.listdir(src):
                            shutil.move(os.path.join(src, sub), os.path.join(dst, sub))
                        shutil.rmtree(src)
                    else:
                        shutil.move(src, dst)
                    moved_folders.append(entry)
                except Exception as e:
                    print(f"[DynamicSoundboard] Migration error for {entry}: {e}")

            if moved_folders:
                old_durations = cfg.get("durations", {})
                if isinstance(old_durations, dict):
                    new_durations = {}
                    for k, v in old_durations.items():
                        if not isinstance(k, str):
                            continue
                        updated_k = k
                        for mf in moved_folders:
                            prefix = f"/library/{mf}/"
                            if k.startswith(prefix):
                                updated_k = f"/library/{default_genre}/{mf}/" + k[len(prefix):]
                                break
                        new_durations[updated_k] = v
                    cfg["durations"] = new_durations

                old_mtime = cfg.get("durations_mtime", {})
                if isinstance(old_mtime, dict):
                    new_mtime = {}
                    for k, v in old_mtime.items():
                        if not isinstance(k, str):
                            continue
                        updated_k = k
                        for mf in moved_folders:
                            prefix = f"/library/{mf}/"
                            if k.startswith(prefix):
                                updated_k = f"/library/{default_genre}/{mf}/" + k[len(prefix):]
                                break
                        new_mtime[updated_k] = v
                    cfg["durations_mtime"] = new_mtime

                old_favs = cfg.get("favorites", [])
                if isinstance(old_favs, list):
                    new_favs = []
                    for fav in old_favs:
                        if not isinstance(fav, str):
                            continue
                        updated_fav = fav
                        for mf in moved_folders:
                            if fav == mf or fav.startswith(f"{mf}/"):
                                updated_fav = f"{default_genre}/{fav}"
                                break
                        new_favs.append(updated_fav)
                    cfg["favorites"] = new_favs

                old_df = cfg.get("deck_folders", {})
                if isinstance(old_df, dict):
                    new_df = {}
                    for d, f_list in old_df.items():
                        if not isinstance(f_list, list):
                            continue
                        new_f_list = []
                        for f in f_list:
                            if not isinstance(f, str):
                                continue
                            if f in moved_folders:
                                new_f_list.append(f"{default_genre}/{f}")
                            else:
                                new_f_list.append(f)
                        new_df[d] = new_f_list
                    cfg["deck_folders"] = new_df

                old_scenes = cfg.get("scene_presets", [])
                if isinstance(old_scenes, list):
                    for sc in old_scenes:
                        if isinstance(sc, dict) and sc.get("folder"):
                            for mf in moved_folders:
                                if sc["folder"] == mf or sc["folder"].startswith(f"{mf}/"):
                                    sc["folder"] = f"{default_genre}/{sc['folder']}"
                                    break

                old_order = cfg.get("order", {})
                if isinstance(old_order, dict):
                    new_order = {}
                    for k, v in old_order.items():
                        if not isinstance(k, str):
                            continue
                        updated_k = k
                        for mf in moved_folders:
                            if k == mf or k.startswith(f"{mf}/"):
                                updated_k = f"{default_genre}/{k}"
                                break
                        new_order[updated_k] = v
                    cfg["order"] = new_order

            cfg["genre_hierarchy_v1"] = True
            cfg["genre_self_heal_v1"] = True
            save_config(cfg)
        except Exception as e:
            print(f"[DynamicSoundboard] Fatal error in migrate_library_to_genres: {e}")
            try:
                cfg = load_config()
                cfg["genre_hierarchy_v1"] = True
                cfg["genre_self_heal_v1"] = True
                save_config(cfg)
            except Exception:
                pass

def scan_fx_library(durations, save_missing=True):
    """Scan dedicated FX_LIBRARY_DIR into structured categories, subfolders, and tracks."""
    categories = []
    if not os.path.exists(FX_LIBRARY_DIR):
        return {"categories": categories}

    missing = []
    for cat_name in sorted(os.listdir(FX_LIBRARY_DIR)):
        if cat_name.startswith("."):
            continue
        cat_path = os.path.join(FX_LIBRARY_DIR, cat_name)
        if not os.path.isdir(cat_path):
            continue

        subs = []
        tracks = []
        try:
            entries = sorted(os.listdir(cat_path))
        except Exception:
            continue

        enc_cat = urllib.parse.quote(cat_name)
        for entry in entries:
            if entry.startswith("."):
                continue
            entry_path = os.path.join(cat_path, entry)
            if os.path.isdir(entry_path):
                sub_name = entry
                subs.append(sub_name)
                enc_sub = urllib.parse.quote(sub_name)
                try:
                    sub_files = sorted(os.listdir(entry_path))
                except Exception:
                    continue
                for f in sub_files:
                    if f.startswith("."):
                        continue
                    f_path = os.path.join(entry_path, f)
                    base, ext = os.path.splitext(f)
                    if os.path.isfile(f_path) and ext.lower() in AUDIO_EXTENSIONS:
                        rel_url = f"/fx_library/{enc_cat}/{enc_sub}/{urllib.parse.quote(f)}"
                        raw_key = f"/fx_library/{cat_name}/{sub_name}/{f}"
                        legacy_key = f"/library/Основное/7 - Звуки. {cat_name}/{sub_name}/{f}"
                        dur = durations.get(raw_key) or durations.get(legacy_key) or 0
                        tr = {
                            "title": base,
                            "file": f,
                            "sub": sub_name,
                            "folder": f"{cat_name}/{sub_name}",
                            "url": rel_url,
                            "duration": dur
                        }
                        if dur == 0:
                            missing.append((f_path, raw_key, tr))
                        tracks.append(tr)
            elif os.path.isfile(entry_path):
                base, ext = os.path.splitext(entry)
                if ext.lower() in AUDIO_EXTENSIONS:
                    rel_url = f"/fx_library/{enc_cat}/{urllib.parse.quote(entry)}"
                    raw_key = f"/fx_library/{cat_name}/{entry}"
                    legacy_key = f"/library/Основное/7 - Звуки. {cat_name}/{entry}"
                    dur = durations.get(raw_key) or durations.get(legacy_key) or 0
                    tr = {
                        "title": base,
                        "file": entry,
                        "sub": "",
                        "folder": cat_name,
                        "url": rel_url,
                        "duration": dur
                    }
                    if dur == 0:
                        missing.append((entry_path, raw_key, tr))
                    tracks.append(tr)

        categories.append({
            "id": cat_name,
            "name": cat_name,
            "subs": subs,
            "tracks": tracks
        })

    if save_missing and missing:
        def _probe_batch(batch):
            new_durs = {}
            for f_path, raw_key, tr in batch:
                try:
                    d = probe_file_duration(f_path)
                    if d > 0:
                        tr["duration"] = d
                        new_durs[raw_key] = d
                except Exception:
                    pass
            if new_durs:
                with config_lock:
                    cfg = load_config()
                    cfg.setdefault("durations", {}).update(new_durs)
                    save_config(cfg)

        _probe_batch(missing[:25])
        if len(missing) > 25:
            threading.Thread(target=_probe_batch, args=(missing[25:],), daemon=True).start()

    return {"categories": categories}


def get_library_data():
    config = load_config()
    durations = config.get("durations", {})
    durations_mtime = config.get("durations_mtime", {})
    genres = {}
    folders = {}
    missing_tasks = []
    updated_durations = False

    if os.path.exists(LIBRARY_DIR):
        audio_exts = AUDIO_EXTENSIONS
        img_exts = IMAGE_EXTENSIONS

        for genre_entry in sorted(os.listdir(LIBRARY_DIR)):
            if genre_entry.startswith(".") or genre_entry in ("bin", "backups"):
                continue
            full_genre_path = os.path.join(LIBRARY_DIR, genre_entry)
            if not os.path.isdir(full_genre_path):
                continue

            genre_name = genre_entry
            genres[genre_name] = {}

            try:
                genre_items = sorted(os.listdir(full_genre_path))
            except Exception:
                continue

            theme_folders = [t for t in genre_items if os.path.isdir(os.path.join(full_genre_path, t)) and not t.startswith(".")]
            direct_audio_in_genre = [f for f in genre_items if os.path.isfile(os.path.join(full_genre_path, f)) and os.path.splitext(f)[1].lower() in audio_exts]
            if direct_audio_in_genre and "Разное" not in theme_folders:
                theme_folders.append("")

            for theme_entry in theme_folders:
                if theme_entry == "":
                    theme_name = "Разное"
                    theme_path = full_genre_path
                    theme_key = f"{genre_name}/{theme_name}"
                    is_direct_genre = True
                else:
                    theme_name = theme_entry
                    theme_path = os.path.join(full_genre_path, theme_entry)
                    theme_key = f"{genre_name}/{theme_name}"
                    is_direct_genre = False

                folders[theme_key] = []
                genres[genre_name][theme_name] = []

                try:
                    all_files = sorted(os.listdir(theme_path))
                except Exception:
                    continue

                img_dict = {}
                folder_default_cover = None

                for f in all_files:
                    f_base, f_ext = os.path.splitext(f)
                    if f_ext.lower() in img_exts:
                        nb = norm(f_base)
                        img_dict[nb] = f
                        if nb in ("cover", "folder", "album", "front", norm(theme_name), norm(genre_name)):
                            folder_default_cover = f

                for item in all_files:
                    sub_item_path = os.path.join(theme_path, item)

                    if os.path.isdir(sub_item_path) and not item.startswith("."):
                        if is_direct_genre:
                            continue
                        pl_data, pl_miss = scan_audio_subfolder(sub_item_path, theme_key, item, durations, durations_mtime, genre=genre_name, theme=theme_name)
                        if pl_data:
                            folders[theme_key].append(pl_data)
                            genres[genre_name][theme_name].append(pl_data)
                        if pl_miss:
                            missing_tasks.extend(pl_miss)
                        continue

                    base_name, ext = os.path.splitext(item)
                    if ext.lower() in audio_exts:
                        n_audio = norm(base_name)
                        if is_direct_genre:
                            enc_genre = urllib.parse.quote(genre_name)
                            enc_file = urllib.parse.quote(item)
                            rel_url = f"/library/{enc_genre}/{enc_file}"
                            raw_key = f"/library/{genre_name}/{item}"
                        else:
                            enc_genre = urllib.parse.quote(genre_name)
                            enc_theme = urllib.parse.quote(theme_name)
                            enc_file = urllib.parse.quote(item)
                            rel_url = f"/library/{enc_genre}/{enc_theme}/{enc_file}"
                            raw_key = f"/library/{genre_name}/{theme_name}/{item}"

                        try:
                            cur_mtime = round(os.path.getmtime(sub_item_path))
                        except Exception:
                            cur_mtime = 0

                        cached_mtime = durations_mtime.get(raw_key, 0)
                        dur = durations.get(raw_key, 0)

                        if dur == 0 or (cached_mtime > 0 and cached_mtime != cur_mtime):
                            missing_tasks.append((sub_item_path, raw_key, cur_mtime))

                        matched_img = img_dict.get(n_audio)
                        if not matched_img:
                            for img_norm, real_img in img_dict.items():
                                if (img_norm in n_audio) or (n_audio in img_norm):
                                    matched_img = real_img
                                    break

                        if not matched_img and folder_default_cover:
                            matched_img = folder_default_cover

                        if matched_img:
                            if is_direct_genre:
                                cover_url = f"/library/{enc_genre}/{urllib.parse.quote(matched_img)}"
                            else:
                                cover_url = f"/library/{enc_genre}/{enc_theme}/{urllib.parse.quote(matched_img)}"
                        else:
                            full_file_path = sub_item_path.replace("\\", "/")
                            cover_url = f"/api/cover?path={urllib.parse.quote(full_file_path)}"

                        trk_obj = {
                            "type": "track",
                            "title": base_name,
                            "file": item,
                            "folder": theme_key,
                            "genre": genre_name,
                            "theme": theme_name,
                            "url": rel_url,
                            "cover": cover_url,
                            "duration": dur
                        }
                        folders[theme_key].append(trk_obj)
                        genres[genre_name][theme_name].append(trk_obj)

    # Synchronously probe up to 20 missing/stale tracks so renamed/replaced files have durations immediately
    probed_immediate = {}
    if missing_tasks:
        immediate_tasks = missing_tasks[:20]
        for f_path, r_key, c_mtime in immediate_tasks:
            try:
                new_dur = probe_file_duration(f_path)
                if new_dur > 0:
                    durations[r_key] = new_dur
                    durations_mtime[r_key] = c_mtime
                    probed_immediate[r_key] = (new_dur, c_mtime)
                    updated_durations = True
                    for cat_list in folders.values():
                        for trk in cat_list:
                            if trk.get("type") == "track":
                                if f"/library/{trk['folder']}/{trk['file']}" == r_key:
                                    trk["duration"] = new_dur
                            elif trk.get("type") == "playlist":
                                for pl_trk in trk.get("tracks", []):
                                    if f"/library/{pl_trk['folder']}/{pl_trk['file']}" == r_key:
                                        pl_trk["duration"] = new_dur
            except Exception:
                pass

        if len(missing_tasks) > 20:
            threading.Thread(target=run_duration_scanner, daemon=True).start()

    if updated_durations and probed_immediate:
        with config_lock:
            cfg = load_config()
            cur_durs = cfg.setdefault("durations", {})
            cur_mtimes = cfg.setdefault("durations_mtime", {})
            for r_key, (new_dur, c_mtime) in probed_immediate.items():
                cur_durs[r_key] = new_dur
                cur_mtimes[r_key] = c_mtime
            save_config(cfg)
            config = cfg

    with playback_state_lock:
        state_copy = json.loads(json.dumps(RUNTIME_PLAYBACK_STATE))
    return {
        "config": config,
        "genres": genres,
        "folders": folders,
        "categories": folders,
        "fx_library": scan_fx_library(durations),
        "version": APP_VERSION,
        "boot_id": SERVER_BOOT_ID,
        "playback_state": state_copy
    }

def generate_backup_manifest():
    with config_lock:
        cfg = load_config()
    lib = get_library_data()
    folders = lib.get("folders", {})

    structure = []
    total_tracks = 0
    total_playlists = 0

    for cat_name, items in sorted(folders.items()):
        cat_obj = {
            "category": cat_name,
            "playlists": [],
            "tracks": []
        }
        for item in items:
            if item.get("type") == "playlist":
                total_playlists += 1
                pl_tracks = []
                for t in item.get("tracks", []):
                    total_tracks += 1
                    pl_tracks.append({
                        "title": t.get("title", ""),
                        "file": t.get("file", ""),
                        "duration": t.get("duration", 0),
                        "folder": t.get("folder", "")
                    })
                cat_obj["playlists"].append({
                    "name": item.get("title", item.get("playlist_name", "")),
                    "folder": item.get("folder", ""),
                    "track_count": len(pl_tracks),
                    "tracks": pl_tracks
                })
            elif item.get("type") == "track":
                total_tracks += 1
                cat_obj["tracks"].append({
                    "title": item.get("title", ""),
                    "file": item.get("file", ""),
                    "duration": item.get("duration", 0),
                    "folder": item.get("folder", "")
                })
        structure.append(cat_obj)

    presets = cfg.get("presets", {})
    scene_presets = cfg.get("scene_presets", [])
    favorites = cfg.get("favorites", [])

    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return {
        "app": "Dynamic Soundboard",
        "version": APP_VERSION,
        "exported_at": now_iso,
        "summary": {
            "categories_count": len(structure),
            "playlists_count": total_playlists,
            "tracks_count": total_tracks,
            "presets_count": len(presets),
            "scene_presets_count": len([s for s in scene_presets if isinstance(s, dict) and s.get("name")]),
            "favorites_count": len(favorites)
        },
        "presets": presets,
        "scene_presets": scene_presets,
        "config": {
            "deck_folders": cfg.get("deck_folders", {}),
            "decks": cfg.get("decks", {}),
            "favorites": favorites,
            "order": cfg.get("order", {}),
            "scene_presets": scene_presets
        },
        "library_structure": structure
    }

def list_backup_snapshots():
    snapshots = []
    if not os.path.exists(BACKUPS_DIR):
        return snapshots
    try:
        for fname in sorted(os.listdir(BACKUPS_DIR), reverse=True):
            if fname.endswith(".json") and not fname.startswith("."):
                fpath = os.path.join(BACKUPS_DIR, fname)
                if os.path.isfile(fpath):
                    st = os.stat(fpath)
                    snapshots.append({
                        "filename": fname,
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                        "date": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
                    })
    except Exception:
        pass
    return snapshots[:30]

def create_backup_snapshot(label=None):
    manifest = generate_backup_manifest()
    ts_str = time.strftime("%Y%m%d_%H%M%S")
    clean_label = re.sub(r'[^a-zA-Z0-9_\-\u0400-\u04FF]', '_', (label or "").strip())
    suffix = f"_{clean_label}" if clean_label else ""
    filename = f"snapshot_{ts_str}{suffix}.json"
    filepath = os.path.join(BACKUPS_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return filename, manifest

def restore_backup_data(payload, options=None):
    if not isinstance(payload, dict):
        raise ValueError("Некорректный формат данных бэкапа")

    options = options or {}
    restore_presets = options.get("presets", True)
    restore_decks = options.get("decks", True)
    restore_favs = options.get("favorites", True)
    restore_order = options.get("order", True)

    with config_lock:
        cur_cfg = load_config()

        try:
            ts_str = time.strftime("%Y%m%d_%H%M%S")
            prerestore_file = os.path.join(BACKUPS_DIR, f"pre_restore_{ts_str}.json")
            with open(prerestore_file, "w", encoding="utf-8") as f:
                json.dump(cur_cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        restored_counts = {
            "presets": 0,
            "favorites": 0,
            "deck_folders": 0,
            "orders": 0
        }

        new_presets = payload.get("presets")
        if not new_presets and isinstance(payload.get("config"), dict):
            new_presets = payload["config"].get("presets")

        if restore_presets and isinstance(new_presets, dict):
            if "presets" not in cur_cfg or not isinstance(cur_cfg["presets"], dict):
                cur_cfg["presets"] = {}
            cur_cfg["presets"].update(new_presets)
            restored_counts["presets"] = len(new_presets)

        cfg_section = payload.get("config", {}) if isinstance(payload.get("config"), dict) else payload

        new_scene_presets = payload.get("scene_presets") or cfg_section.get("scene_presets")
        if restore_presets and isinstance(new_scene_presets, list):
            cur_cfg["scene_presets"] = new_scene_presets
            restored_counts["scene_presets"] = len(new_scene_presets)

        if restore_decks:
            if "deck_folders" in cfg_section and isinstance(cfg_section["deck_folders"], dict):
                cur_cfg["deck_folders"] = cfg_section["deck_folders"]
                restored_counts["deck_folders"] = len(cfg_section["deck_folders"])
            if "decks" in cfg_section and isinstance(cfg_section["decks"], dict):
                cur_cfg["decks"] = cfg_section["decks"]

        if restore_favs and "favorites" in cfg_section and isinstance(cfg_section["favorites"], list):
            existing_favs = cur_cfg.get("favorites", [])
            seen = {norm_fav(f) for f in existing_favs}
            for f in cfg_section["favorites"]:
                nf = norm_fav(f)
                if nf not in seen:
                    existing_favs.append(f)
                    seen.add(nf)
            cur_cfg["favorites"] = existing_favs
            restored_counts["favorites"] = len(cfg_section["favorites"])

        if restore_order and "order" in cfg_section and isinstance(cfg_section["order"], dict):
            if "order" not in cur_cfg or not isinstance(cur_cfg["order"], dict):
                cur_cfg["order"] = {}
            cur_cfg["order"].update(cfg_section["order"])
            restored_counts["orders"] = len(cfg_section["order"])

        save_config(cur_cfg)
        return restored_counts, cur_cfg

def open_folder_in_os(path):
    target = os.path.abspath(os.path.expanduser(path))
    os.makedirs(target, exist_ok=True)
    if sys.platform == "darwin":
        # Открываем только саму целевую папку и поднимаем Finder на передний план
        subprocess.Popen(["/usr/bin/open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            subprocess.Popen([
                "/usr/bin/osascript",
                "-e", 'tell application "Finder" to activate'
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    elif sys.platform == "win32":
        if hasattr(os, "startfile"):
            os.startfile(target)
        else:
            subprocess.Popen(["explorer", target], **SUBPROCESS_KWARGS)
    elif sys.platform.startswith("linux"):
        subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

class MultiDeckServer(SimpleHTTPRequestHandler):
    LOCAL_HOSTNAMES = ("127.0.0.1", "localhost")
    STATIC_ALLOWLIST = ("/icon.png", "/icon.ico", "/favicon.ico")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def _request_is_local(self):
        """Local-only API: reject foreign Origin (CSRF) and foreign Host headers (DNS rebinding)."""
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip()
        if host:
            try:
                hp = urllib.parse.urlsplit("//" + host)
                if hp.hostname not in self.LOCAL_HOSTNAMES or (hp.port is not None and hp.port != port):
                    return False
            except ValueError:
                return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            try:
                op = urllib.parse.urlsplit(origin)
                if op.scheme != "http" or op.hostname not in self.LOCAL_HOSTNAMES or (op.port or 80) != port:
                    return False
            except ValueError:
                return False
        sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_site == "cross-site":
            return False
        return True

    LIBRARY_MIME_MAP = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".opus": "audio/opus",
        ".wma": "audio/x-ms-wma",
        ".mp4": "audio/mp4",
        ".m4b": "audio/mp4",
        ".aiff": "audio/aiff",
        ".aif": "audio/aiff",
        ".webm": "audio/webm",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp"
    }

    @classmethod
    def _library_mime_type(cls, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        return cls.LIBRARY_MIME_MAP.get(ext, "application/octet-stream")

    @staticmethod
    def _is_single_name(name):
        return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name and os.path.basename(name) == name

    def _cors_origin(self):
        origin = (self.headers.get("Origin") or "").strip()
        if origin and self._request_is_local():
            return origin
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def _reject_non_local(self):
        if self._request_is_local():
            return False
        self.send_error(403, "Forbidden: cross-origin request")
        return True

    def send_json(self, data, status=200):
        if isinstance(data, (bytes, bytearray)):
            payload = data
        elif isinstance(data, str):
            payload = data.encode('utf-8')
        else:
            payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_OPTIONS(self):
        if self._reject_non_local():
            return
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def translate_path(self, path):
        clean_path = urllib.parse.unquote(path.split('?', 1)[0].split('#', 1)[0])
        if clean_path in ('/', '/index.html'):
            return os.path.join(BASE_DIR, "index.html")
        if clean_path in ('/hardware', '/hardware.html', '/index_hardware.html'):
            return os.path.join(BASE_DIR, "index_hardware.html")
        if clean_path.startswith("/library/"):
            sub_path = clean_path[len("/library/"):].lstrip("/")
            resolved = resolve_library_subpath(sub_path)
            if is_safe_library_path(resolved):
                return resolved
            return os.path.join(LIBRARY_DIR, "__access_denied__")
        if clean_path.startswith("/fx_library/"):
            sub_path = clean_path[len("/fx_library/"):].lstrip("/")
            resolved = os.path.abspath(os.path.join(FX_LIBRARY_DIR, sub_path))
            if is_safe_library_path(resolved, base_dir=FX_LIBRARY_DIR):
                return resolved
            return os.path.join(FX_LIBRARY_DIR, "__access_denied__")
        return super().translate_path(path)

    def send_file_with_range(self, file_path, content_type, head_only=False):
        headers_sent = False
        try:
            file_size = os.path.getsize(file_path)
            range_header = (self.headers.get('Range') or '').split(',', 1)[0].strip()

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
                headers_sent = True
                if head_only:
                    return
                with open(file_path, 'rb') as f:
                    shutil.copyfileobj(f, self.wfile, length=64 * 1024)
                return

            start = None
            end = None
            range_match = re.match(r"^bytes\s*=\s*(\d+)\s*-\s*(\d*)\s*$", range_header, re.IGNORECASE)
            suffix_match = re.match(r"^bytes\s*=\s*-\s*(\d+)\s*$", range_header, re.IGNORECASE)

            if range_match:
                start = int(range_match.group(1))
                end = int(range_match.group(2)) if range_match.group(2) else file_size - 1
                # RFC 9110 14.1.2: a last-byte-pos beyond EOF is clamped, not rejected
                end = min(end, file_size - 1)
            elif suffix_match and int(suffix_match.group(1)) > 0:
                suffix_len = int(suffix_match.group(1))
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                start, end = file_size, file_size - 1

            if start >= file_size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            headers_sent = True
            if head_only:
                return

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
            if headers_sent:
                # Never inject an HTTP error page into an already-started audio stream
                self.close_connection = True
                return
            try:
                self.send_error(500, str(e))
            except Exception:
                pass

    def do_GET(self):
        if self._reject_non_local():
            return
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
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                self.end_headers()
                self.wfile.write(content)
                return
            else:
                self.send_error(404, "index.html not found")
                return

        if clean_path in ('/hardware', '/hardware.html', '/index_hardware.html'):
            idx_file = os.path.join(BASE_DIR, "index_hardware.html")
            if os.path.isfile(idx_file):
                with open(idx_file, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                self.end_headers()
                self.wfile.write(content)
                return
            else:
                self.send_error(404, "index_hardware.html not found")
                return

        if clean_path.startswith("/library") or clean_path.startswith("/fx_library"):
            base_dir = FX_LIBRARY_DIR if clean_path.startswith("/fx_library") else LIBRARY_DIR
            file_path = self.translate_path(self.path)
            actual_file = find_existing_file_variant(file_path) or file_path
            if is_safe_library_path(actual_file, base_dir=base_dir, allow_base=False) and os.path.isfile(actual_file):
                self.send_file_with_range(actual_file, self._library_mime_type(actual_file))
                return
            else:
                self.send_error(404, "File not found")
                return

        if clean_path in ("/api/version", "/version"):
            self.send_json({"version": APP_VERSION, "app_name": "Dynamic Soundboard"})
            return

        if clean_path == "/api/remote_stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            client_q = queue.Queue(maxsize=64)
            with remote_clients_lock:
                REMOTE_CLIENTS.append(client_q)
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        payload = client_q.get(timeout=15)
                        msg = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                        self.wfile.write(msg)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with remote_clients_lock:
                    if client_q in REMOTE_CLIENTS:
                        REMOTE_CLIENTS.remove(client_q)
            return

        if clean_path == "/api/open_folder":
            query = urllib.parse.urlparse(self.path).query
            target_type = urllib.parse.parse_qs(query).get('target', ['library'])[0]
            if target_type == "bin":
                open_folder_in_os(TOOLS_DIR)
            elif target_type == "fx":
                open_folder_in_os(FX_LIBRARY_DIR)
            else:
                open_folder_in_os(LIBRARY_DIR)
            self.send_json({"status": "ok"})
            return

        if clean_path == "/api/tools_status":
            with tools_lock:
                tools_snapshot = dict(TOOLS_INSTALL_STATE)
            is_active = bool(tools_snapshot.get("active"))
            st = check_tools_installed(fetch_versions=not is_active)
            st.update(tools_snapshot)
            self.send_json(st)
            return

        if clean_path == "/api/tools_check":
            st = run_tools_health_check()
            self.send_json(st)
            return

        if clean_path == "/api/check_updates":
            st = check_tools_updates()
            self.send_json(st)
            return

        if clean_path == "/api/app_update":
            self.send_json(check_app_update())
            return

        if clean_path == "/api/fx/optimize_status":
            pending = list_pending_fx_files()
            st = dict(FX_OPT_STATE)
            st["pending_count"] = len(pending)
            self.send_json(st)
            return

        if clean_path == "/api/cookies_status":
            has_cookie = os.path.isfile(USER_COOKIE_FILE) and os.path.getsize(USER_COOKIE_FILE) > 0
            size = os.path.getsize(USER_COOKIE_FILE) if has_cookie else 0
            self.send_json({"exists": has_cookie, "size": size})
            return

        if clean_path in ("/api/download_status", "/api/downloads"):
            query = urllib.parse.urlparse(self.path).query
            task_id = urllib.parse.parse_qs(query).get('task_id', [None])[0]
            with tasks_lock:
                tasks_list = sorted([dict(t) for t in DOWNLOAD_TASKS.values()], key=lambda x: x.get("created_at", 0), reverse=True)
                task = None
                if task_id and task_id in DOWNLOAD_TASKS:
                    task = dict(DOWNLOAD_TASKS[task_id])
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
                self.send_json(st)
            else:
                self.send_json({"tasks": tasks_list})
            return

        if clean_path == "/api/scan_status":
            with scan_lock:
                scan_snapshot = dict(SCAN_STATE)
            self.send_json(scan_snapshot)
            return

        if clean_path == "/api/cover":
            query = urllib.parse.urlparse(self.path).query
            params = urllib.parse.parse_qs(query)
            file_path = params.get('path', [None])[0]
            fb_path = params.get('fallback', [None])[0]
            img_data, mime = None, None
            if file_path and is_safe_library_path(file_path, allow_base=False):
                actual_file = find_existing_file_variant(file_path) or file_path
                if is_safe_library_path(actual_file, allow_base=False) and os.path.isfile(actual_file):
                    img_data, mime = get_embedded_cover(actual_file)
            if not img_data and fb_path and is_safe_library_path(fb_path, allow_base=False):
                actual_fb = find_existing_file_variant(fb_path) or fb_path
                fb_ext = os.path.splitext(actual_fb)[1].lower()
                if fb_ext in IMAGE_EXTENSIONS and is_safe_library_path(actual_fb, allow_base=False) and os.path.isfile(actual_fb):
                    try:
                        with open(actual_fb, 'rb') as fbf:
                            img_data = fbf.read()
                        mime = {".png": "image/png", ".webp": "image/webp"}.get(fb_ext, "image/jpeg")
                    except Exception:
                        img_data, mime = None, None
            if img_data:
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(img_data)))
                self.send_header("Access-Control-Allow-Origin", self._cors_origin())
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                try:
                    self.wfile.write(img_data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.end_headers()
            return

        if clean_path == "/api/playback_state":
            with playback_state_lock:
                state_copy = json.loads(json.dumps(RUNTIME_PLAYBACK_STATE))
            self.send_json({"boot_id": SERVER_BOOT_ID, "state": state_copy})
            return

        if clean_path == "/api/shutdown":
            # State-changing endpoint: POST only (prevents <img src> / link-triggered shutdown)
            self.send_error(405, "Method Not Allowed")
            return

        if clean_path in ("/api/library", "/api/tracks"):
            try:
                data = get_library_data()
            except Exception as e:
                print(f"[DynamicSoundboard] Error getting library data: {e}")
                data = {
                    "config": load_config(),
                    "genres": {},
                    "folders": {},
                    "categories": {},
                    "version": APP_VERSION,
                    "boot_id": SERVER_BOOT_ID,
                    "playback_state": {}
                }
            self.send_json(data)
            return

        if clean_path in ("/api/backup/export", "/api/backup/download"):
            backup_data = generate_backup_manifest()
            query = urllib.parse.urlparse(self.path).query
            params = urllib.parse.parse_qs(query)
            if "download" in params or clean_path == "/api/backup/download":
                date_str = time.strftime("%Y-%m-%d")
                content = json.dumps(backup_data, ensure_ascii=False, indent=2).encode('utf-8')
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Content-Disposition", f'attachment; filename="dynamic-soundboard-backup-{date_str}.json"')
                self.send_header("Access-Control-Allow-Origin", self._cors_origin())
                self.end_headers()
                try:
                    self.wfile.write(content)
                except Exception:
                    pass
                return
            self.send_json(backup_data)
            return

        if clean_path == "/api/backups":
            snapshots = list_backup_snapshots()
            self.send_json({"snapshots": snapshots})
            return

        if clean_path == "/api/config":
            self.send_json(load_config())
            return

        # Never expose BASE_DIR (server.py, .git, directory listings): only allowlisted static assets
        if clean_path in self.STATIC_ALLOWLIST and os.path.isfile(os.path.join(BASE_DIR, clean_path.lstrip('/'))):
            return super().do_GET()
        self.send_error(404, "Not found")

    def do_HEAD(self):
        if self._reject_non_local():
            return
        clean_path = urllib.parse.unquote(self.path.split('?', 1)[0]).rstrip('/') or '/'
        if clean_path.startswith("/library") or clean_path.startswith("/fx_library"):
            base_dir = FX_LIBRARY_DIR if clean_path.startswith("/fx_library") else LIBRARY_DIR
            file_path = self.translate_path(self.path)
            actual_file = find_existing_file_variant(file_path) or file_path
            if is_safe_library_path(actual_file, base_dir=base_dir, allow_base=False) and os.path.isfile(actual_file):
                self.send_file_with_range(actual_file, self._library_mime_type(actual_file), head_only=True)
            else:
                self.send_error(404, "File not found")
            return
        if clean_path in ('/', '/index.html', '/hardware', '/hardware.html', '/index_hardware.html') or clean_path in self.STATIC_ALLOWLIST:
            return super().do_HEAD()
        self.send_error(404, "Not found")

    def do_POST(self):
        if self._reject_non_local():
            return
        clean_path = urllib.parse.unquote(self.path.split('?', 1)[0]).rstrip('/')

        if clean_path == "/api/remote":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length) if content_length > 0 else b"{}"
                req_data = json.loads(body.decode('utf-8'))
                action = req_data.get("action", "")
                if not action:
                    self.send_json({"status": "error", "message": "Missing action"}, 400)
                    return
                delivered = broadcast_remote_action(req_data)
                self.send_json({"status": "ok", "clients": delivered})
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
            return

        if clean_path == "/api/app_update/download":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length) if content_length > 0 else b"{}"
                req_data = json.loads(body.decode('utf-8'))
                dl_url = req_data.get("download_url", "")
                asset_name = req_data.get("asset_name", "")
                dest_path = download_and_open_app_update(dl_url, asset_name)
                self.send_json({"status": "ok", "path": dest_path})
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
            return

        if clean_path == "/api/cookie_source":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length) if content_length > 0 else b"{}"
                req_data = json.loads(body.decode('utf-8'))
                source = str(req_data.get("source") or "").strip().lower()
                if source not in ("", "none", "file", "chrome", "yandex", "safari", "firefox", "edge", "brave", "opera"):
                    self.send_json({"status": "error", "message": "Unsupported cookie source"}, 400)
                    return
                with config_lock:
                    cfg = load_config()
                    cfg["cookie_source"] = source
                    save_config(cfg)
                self.send_json({"status": "ok", "cookie_source": source})
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
            return

        if clean_path == "/api/upload_cookies":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length <= 0 or content_length > 5 * 1024 * 1024:
                    self.send_json({"status": "error", "message": "Invalid file size (max 5MB)"}, 400)
                    return
                body = self.rfile.read(content_length)
                if not body or len(body) < 10:
                    self.send_json({"status": "error", "message": "Empty file"}, 400)
                    return
                with open(USER_COOKIE_FILE, "wb") as f:
                    f.write(body)
                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path in ("/api/install_tools", "/api/reinstall_tools"):
            force = False
            if "force=1" in self.path or clean_path == "/api/reinstall_tools":
                force = True
            else:
                try:
                    content_length = int(self.headers.get('Content-Length', 0))
                    if content_length > 0:
                        body = self.rfile.read(content_length)
                        req = json.loads(body.decode('utf-8'))
                        if req.get("force"):
                            force = True
                except Exception:
                    pass

            with tools_lock:
                tools_busy = bool(TOOLS_INSTALL_STATE["active"])
                if not tools_busy:
                    TOOLS_INSTALL_STATE["active"] = True
            if not tools_busy:
                try:
                    threading.Thread(target=run_tools_installer, args=(force,), daemon=True).start()
                except Exception:
                    with tools_lock:
                        TOOLS_INSTALL_STATE["active"] = False
                    raise
                self.send_json({"status": "started"})
            else:
                self.send_json({"status": "busy", "message": "Установка уже выполняется"}, 409)
            return

        if clean_path == "/api/update_ytdlp":
            with tools_lock:
                tools_busy = bool(TOOLS_INSTALL_STATE["active"])
                if not tools_busy:
                    TOOLS_INSTALL_STATE["active"] = True
            if not tools_busy:
                try:
                    threading.Thread(target=run_ytdlp_update, daemon=True).start()
                except Exception:
                    with tools_lock:
                        TOOLS_INSTALL_STATE["active"] = False
                    raise
                self.send_json({"status": "started"})
            else:
                self.send_json({"status": "busy", "message": "Операция уже выполняется"}, 409)
            return

        if clean_path == "/api/download_youtube":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                url = (req.get('url') or '').strip()
                folder = _normalize_rel_folder(req.get('folder'))
                playlist_name = (req.get('playlist_name') or '').strip()
                browser = (req.get('browser') or req.get('cookies_from') or '').strip().lower()
                if not browser:
                    browser = (load_config().get('cookie_source') or '').strip().lower()
                mode = (req.get('mode') or 'auto').strip().lower()
                target_type = (req.get('target') or 'library').strip().lower()
                fx_cat = _normalize_rel_folder(req.get('fx_category'))
                fx_sub = _normalize_rel_folder(req.get('fx_sub'))
                optimize_fx = bool(req.get('optimize_fx', True))
                base_dir = FX_LIBRARY_DIR if target_type == "fx" else LIBRARY_DIR
                if target_type == "fx":
                    if not fx_cat or ".." in fx_cat or ".." in fx_sub:
                        self.send_json({"status": "error", "message": "Укажите категорию для FX"}, 400)
                        return
                    folder = f"{fx_cat}/{fx_sub}" if fx_sub else fx_cat

                if playlist_name and not self._is_single_name(playlist_name):
                    self.send_json({"status": "error", "message": "Недопустимое имя плейлиста"}, 400)
                    return

                if not url:
                    self.send_json({"status": "error", "message": "Empty URL"}, 400)
                    return

                # Never let a URL be parsed as a yt-dlp CLI option (e.g. "--exec=...")
                if url.startswith("-") or any(c in url for c in "\r\n\x00"):
                    self.send_json({"status": "error", "message": "Invalid URL"}, 400)
                    return
                url_parsed = urllib.parse.urlparse(url)
                url_scheme = url_parsed.scheme.lower()
                if not url_scheme and "://" not in url:
                    url = "https://" + url
                    url_parsed = urllib.parse.urlparse(url)
                    url_scheme = "https"
                if url_scheme == "spotify":
                    if not re.match(r'^spotify:(track|album|playlist|artist|episode):[A-Za-z0-9]+$', url, re.I):
                        self.send_json({"status": "error", "message": "Некорректный Spotify URI"}, 400)
                        return
                elif url_scheme in ("http", "https"):
                    if not url_parsed.hostname:
                        self.send_json({"status": "error", "message": "Invalid URL"}, 400)
                        return
                else:
                    self.send_json({"status": "error", "message": "Поддерживаются только ссылки http(s)://"}, 400)
                    return

                is_yandex = ("music.yandex." in url) or ("yandex.ru/album/" in url) or ("yandex.ru/artist/" in url) or ("yandex.ru/track/" in url)
                if is_yandex and (not browser or browser == "none") and not os.path.exists(USER_COOKIE_FILE):
                    self.send_json({
                        "status": "error",
                        "message": "Для Яндекс.Музыки требуются куки с активной подпиской Яндекс Плюс! Выберите браузер (например, Яндекс.Браузер) или загрузите cookies.txt."
                    }, 400)
                    return

                task_id = str(uuid.uuid4())[:8]
                task_data = {
                    "id": task_id,
                    "url": url,
                    "title": playlist_name or "",
                    "folder": folder,
                    "target": target_type,
                    "fx_category": fx_cat if target_type == "fx" else "",
                    "fx_sub": fx_sub if target_type == "fx" else "",
                    "optimize_fx": bool(optimize_fx),
                    "playlist_name": playlist_name,
                    "browser": browser,
                    "mode": mode,
                    "status": "queued",
                    "percent": 0,
                    "track_percent": 0,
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

                download_pool.submit(execute_download_task, task_id, url, folder, browser, mode, playlist_name or None, base_dir, optimize_fx)
                self.send_json({"status": "started", "task_id": task_id})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/playlist_source":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                folder = _normalize_rel_folder(req.get('folder'))
                playlist_name = (req.get('playlist_name') or '').strip()
                url = (req.get('url') or '').strip()

                if folder.startswith("library/"):
                    folder = folder[8:]

                if not folder or '..' in folder.split('/') or not self._is_single_name(playlist_name):
                    self.send_json({"status": "error", "message": "Folder and playlist_name are required"}, 400)
                    return

                if url:
                    if url.startswith("-") or any(c in url for c in "\r\n\x00"):
                        self.send_json({"status": "error", "message": "Invalid URL"}, 400)
                        return
                    parsed = urllib.parse.urlparse(url)
                    scheme = parsed.scheme.lower()
                    if not scheme and "://" not in url:
                        url = "https://" + url
                        parsed = urllib.parse.urlparse(url)
                        scheme = "https"
                    if scheme == "spotify":
                        if not re.match(r'^spotify:(track|album|playlist|artist|episode):[A-Za-z0-9]+$', url, re.I):
                            self.send_json({"status": "error", "message": "Некорректный Spotify URI"}, 400)
                            return
                    elif scheme in ("http", "https"):
                        if not parsed.hostname:
                            self.send_json({"status": "error", "message": "Invalid URL"}, 400)
                            return
                    else:
                        self.send_json({"status": "error", "message": "Поддерживаются только ссылки http(s)://"}, 400)
                        return

                cat_dir = os.path.abspath(os.path.join(LIBRARY_DIR, folder))
                target_dir = os.path.abspath(os.path.join(cat_dir, playlist_name))
                actual_dir = find_existing_file_variant(target_dir) or target_dir
                if not is_safe_library_path(actual_dir, allow_base=False) or not os.path.isdir(actual_dir):
                    self.send_json({"status": "error", "message": "Плейлист не найден"}, 404)
                    return

                meta = load_playlist_meta(actual_dir)
                if url:
                    meta["url"] = url
                    meta["provider"] = detect_playlist_provider(url)
                else:
                    meta.pop("url", None)
                    meta.pop("provider", None)
                save_playlist_meta(actual_dir, meta)
                self.send_json({"status": "ok", "source_url": url})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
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

                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/clear_downloads":
            target_id = None
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length > 0:
                    body = self.rfile.read(content_length)
                    req = json.loads(body.decode('utf-8'))
                    target_id = req.get('task_id')
            except Exception:
                pass

            with tasks_lock:
                if target_id:
                    if target_id in DOWNLOAD_TASKS and DOWNLOAD_TASKS[target_id].get("status") in ("finished", "error", "cancelled"):
                        DOWNLOAD_TASKS.pop(target_id, None)
                else:
                    to_delete = [tid for tid, t in DOWNLOAD_TASKS.items() if t.get("status") in ("finished", "error", "cancelled")]
                    for tid in to_delete:
                        DOWNLOAD_TASKS.pop(tid, None)

            self.send_json({"status": "ok"})
            return

        if clean_path == "/api/delete_track":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                folder = _normalize_rel_folder(req.get('folder'))
                filename = req.get('file', req.get('filename', '')).strip()

                if not folder or '..' in folder.split('/') or not self._is_single_name(filename):
                    self.send_json({"status": "error", "message": "Folder and file are required"}, 400)
                    return

                target_file = os.path.abspath(os.path.join(LIBRARY_DIR, folder, filename))
                if not is_safe_library_path(target_file, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                actual_file = find_existing_file_variant(target_file)
                if actual_file and not is_safe_library_path(actual_file, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                if actual_file and os.path.isfile(actual_file):
                    remove_track_file_and_metadata(folder, os.path.basename(actual_file))

                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/move_track":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                src_folder = _normalize_rel_folder(req.get('source_folder'))
                dst_folder = _normalize_rel_folder(req.get('target_folder'))
                filename = req.get('file', '').strip()

                if src_folder.startswith("library/"):
                    src_folder = src_folder[8:]
                if dst_folder.startswith("library/"):
                    dst_folder = dst_folder[8:]

                if not src_folder or not dst_folder or '..' in src_folder.split('/') or '..' in dst_folder.split('/') or not self._is_single_name(filename):
                    self.send_json({"status": "error", "message": "Missing parameters"}, 400)
                    return

                if src_folder == dst_folder:
                    self.send_json({"status": "ok"})
                    return

                src_path = os.path.abspath(os.path.join(LIBRARY_DIR, src_folder, filename))
                dst_dir = os.path.abspath(os.path.join(LIBRARY_DIR, dst_folder))
                if not is_safe_library_path(src_path, allow_base=False) or not is_safe_library_path(dst_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                actual_src = resolve_library_subpath(os.path.join(src_folder, filename))
                if not actual_src or not os.path.exists(actual_src):
                    actual_src = find_existing_file_variant(src_path)
                if not actual_src or not os.path.isfile(actual_src):
                    self.send_json({"status": "error", "message": "Файл не найден"}, 404)
                    return
                src_path = actual_src
                filename = os.path.basename(actual_src)

                actual_dst_dir = resolve_library_subpath(dst_folder)
                if actual_dst_dir and os.path.isdir(actual_dst_dir):
                    dst_dir = actual_dst_dir

                dst_path = os.path.join(dst_dir, filename)

                if not is_safe_library_path(src_path, allow_base=False) or not is_safe_library_path(dst_dir, allow_base=False) or not is_safe_library_path(dst_path, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                os.makedirs(dst_dir, exist_ok=True)

                target_filename = filename
                dst_path = os.path.join(dst_dir, target_filename)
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
                    cov = find_existing_file_variant(base_src + ext)
                    if cov and os.path.exists(cov):
                        try:
                            shutil.move(cov, base_dst + ext)
                        except Exception:
                            pass

                with config_lock:
                    cfg = load_config()
                    durations = cfg.get("durations", {})
                    durations_mtime = cfg.get("durations_mtime", {})
                    old_key = f"/library/{src_folder}/{filename}"
                    old_key_norm = f"/library/{norm(src_folder)}/{norm(filename)}"
                    new_key = f"/library/{dst_folder}/{target_filename}"

                    found_dur = None
                    for k in (old_key, old_key_norm):
                        if k in durations:
                            found_dur = durations.pop(k)
                    if found_dur is not None:
                        durations[new_key] = found_dur

                    found_mtime = None
                    for k in (old_key, old_key_norm):
                        if k in durations_mtime:
                            found_mtime = durations_mtime.pop(k)
                    if found_mtime is not None:
                        durations_mtime[new_key] = found_mtime

                    old_target = norm_fav(f"{src_folder}/{filename}")
                    new_target = f"{dst_folder}/{target_filename}"
                    cfg["favorites"] = [new_target if norm_fav(f) == old_target else f for f in cfg.get("favorites", [])]

                    if "order" in cfg and isinstance(cfg["order"], dict):
                        for f_key in [src_folder, norm(src_folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                cfg["order"][f_key] = [x for x in cfg["order"][f_key] if x != filename and norm(x) != norm(filename)]
                        for f_key in [dst_folder, norm(dst_folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                if not any(x == target_filename or norm(x) == norm(target_filename) for x in cfg["order"][f_key]):
                                    cfg["order"][f_key].append(target_filename)

                    save_config(cfg)

                self.send_json({"status": "ok", "new_file": target_filename})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/copy_track":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                src_folder = _normalize_rel_folder(req.get('source_folder'))
                dst_folder = _normalize_rel_folder(req.get('target_folder'))
                filename = req.get('file', '').strip()

                if src_folder.startswith("library/"):
                    src_folder = src_folder[8:]
                if dst_folder.startswith("library/"):
                    dst_folder = dst_folder[8:]

                if not src_folder or not dst_folder or '..' in src_folder.split('/') or '..' in dst_folder.split('/') or not self._is_single_name(filename):
                    self.send_json({"status": "error", "message": "Missing parameters"}, 400)
                    return

                src_path = os.path.abspath(os.path.join(LIBRARY_DIR, src_folder, filename))
                dst_dir = os.path.abspath(os.path.join(LIBRARY_DIR, dst_folder))
                if not is_safe_library_path(src_path, allow_base=False) or not is_safe_library_path(dst_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                actual_src = resolve_library_subpath(os.path.join(src_folder, filename))
                if not actual_src or not os.path.exists(actual_src):
                    actual_src = find_existing_file_variant(src_path)
                if not actual_src or not os.path.isfile(actual_src):
                    self.send_json({"status": "error", "message": "Файл не найден"}, 404)
                    return
                src_path = actual_src
                filename = os.path.basename(actual_src)

                actual_dst_dir = resolve_library_subpath(dst_folder)
                if actual_dst_dir and os.path.isdir(actual_dst_dir):
                    dst_dir = actual_dst_dir

                dst_path = os.path.join(dst_dir, filename)

                if not is_safe_library_path(src_path, allow_base=False) or not is_safe_library_path(dst_dir, allow_base=False) or not is_safe_library_path(dst_path, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                os.makedirs(dst_dir, exist_ok=True)

                target_filename = filename
                dst_path = os.path.join(dst_dir, target_filename)
                if os.path.exists(dst_path) and os.path.abspath(src_path) != os.path.abspath(dst_path):
                    base_name, ext = os.path.splitext(filename)
                    counter = 1
                    while os.path.exists(dst_path):
                        target_filename = f"{base_name} ({counter}){ext}"
                        dst_path = os.path.join(dst_dir, target_filename)
                        counter += 1

                shutil.copy2(src_path, dst_path)

                base_src, _ = os.path.splitext(src_path)
                base_dst = os.path.join(dst_dir, os.path.splitext(target_filename)[0])
                for ext in ['.jpg', '.jpeg', '.png', '.webp']:
                    cov = find_existing_file_variant(base_src + ext)
                    if cov and os.path.exists(cov):
                        try:
                            shutil.copy2(cov, base_dst + ext)
                        except Exception:
                            pass

                with config_lock:
                    cfg = load_config()
                    durations = cfg.get("durations", {})
                    durations_mtime = cfg.get("durations_mtime", {})
                    old_key = f"/library/{src_folder}/{filename}"
                    old_key_norm = f"/library/{norm(src_folder)}/{norm(filename)}"
                    new_key = f"/library/{dst_folder}/{target_filename}"

                    found_dur = durations.get(old_key) or durations.get(old_key_norm)
                    if found_dur is not None:
                        durations[new_key] = found_dur

                    try:
                        cur_mtime = round(os.path.getmtime(dst_path))
                        durations_mtime[new_key] = cur_mtime
                    except Exception:
                        pass

                    if "order" in cfg and isinstance(cfg["order"], dict):
                        for f_key in [dst_folder, norm(dst_folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                if not any(x == target_filename or norm(x) == norm(target_filename) for x in cfg["order"][f_key]):
                                    cfg["order"][f_key].append(target_filename)

                    save_config(cfg)

                self.send_json({"status": "ok", "new_file": target_filename})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/move_playlist":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                src_folder = _normalize_rel_folder(req.get('source_folder'))
                dst_folder = _normalize_rel_folder(req.get('target_folder'))
                playlist_name = req.get('playlist_name', '').strip()

                if src_folder.startswith("library/"):
                    src_folder = src_folder[8:]
                if dst_folder.startswith("library/"):
                    dst_folder = dst_folder[8:]

                if not src_folder or not dst_folder or '..' in src_folder.split('/') or '..' in dst_folder.split('/') or not self._is_single_name(playlist_name):
                    self.send_json({"status": "error", "message": "Missing parameters"}, 400)
                    return

                if src_folder == dst_folder:
                    self.send_json({"status": "ok", "new_playlist_name": playlist_name})
                    return

                src_cat_dir = os.path.abspath(os.path.join(LIBRARY_DIR, src_folder))
                src_dir = os.path.abspath(os.path.join(src_cat_dir, playlist_name))
                dst_category_dir = os.path.abspath(os.path.join(LIBRARY_DIR, dst_folder))
                dst_dir = os.path.join(dst_category_dir, playlist_name)

                if (not is_safe_library_path(src_cat_dir, allow_base=False)
                        or not is_safe_library_path(src_dir, allow_base=False)
                        or not is_safe_library_path(dst_category_dir, allow_base=False)
                        or not is_safe_library_path(dst_dir, allow_base=False)
                        or Path(src_dir).resolve().parent != Path(src_cat_dir).resolve()):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                actual_src = find_existing_file_variant(src_dir)
                if not actual_src or not os.path.isdir(actual_src):
                    self.send_json({"status": "error", "message": "Плейлист не найден"}, 404)
                    return
                actual_src_cat = find_existing_file_variant(src_cat_dir) or src_cat_dir
                if not is_safe_library_path(actual_src, allow_base=False) or Path(actual_src).resolve().parent != Path(actual_src_cat).resolve():
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                src_dir = actual_src
                playlist_name = os.path.basename(actual_src)

                os.makedirs(dst_category_dir, exist_ok=True)

                target_playlist_name = playlist_name
                dst_dir = os.path.join(dst_category_dir, target_playlist_name)
                if os.path.exists(dst_dir) and os.path.abspath(src_dir) != os.path.abspath(dst_dir):
                    counter = 1
                    while os.path.exists(dst_dir):
                        target_playlist_name = f"{playlist_name} ({counter})"
                        dst_dir = os.path.join(dst_category_dir, target_playlist_name)
                        counter += 1

                shutil.move(src_dir, dst_dir)

                with config_lock:
                    cfg = load_config()
                    durations = cfg.get("durations", {})
                    durations_mtime = cfg.get("durations_mtime", {})

                    old_prefix = f"/library/{src_folder}/{playlist_name}/"
                    old_prefix_norm = f"/library/{norm(src_folder)}/{norm(playlist_name)}/"
                    new_prefix = f"/library/{dst_folder}/{target_playlist_name}/"

                    # Migrate durations
                    durations_updates = {}
                    for k in list(durations.keys()):
                        if k.startswith(old_prefix):
                            rest = k[len(old_prefix):]
                            durations_updates[new_prefix + rest] = durations.pop(k)
                        elif k.startswith(old_prefix_norm):
                            rest = k[len(old_prefix_norm):]
                            durations_updates[new_prefix + rest] = durations.pop(k)
                    durations.update(durations_updates)

                    # Migrate durations_mtime
                    mtime_updates = {}
                    for k in list(durations_mtime.keys()):
                        if k.startswith(old_prefix):
                            rest = k[len(old_prefix):]
                            mtime_updates[new_prefix + rest] = durations_mtime.pop(k)
                        elif k.startswith(old_prefix_norm):
                            rest = k[len(old_prefix_norm):]
                            mtime_updates[new_prefix + rest] = durations_mtime.pop(k)
                    durations_mtime.update(mtime_updates)

                    # Migrate favorites
                    old_pl_fav = norm_fav(f"{src_folder}/[PL]:{playlist_name}")
                    new_pl_fav = f"{dst_folder}/[PL]:{target_playlist_name}"
                    old_track_prefix_fav = norm_fav(f"{src_folder}/{playlist_name}/")

                    new_favs = []
                    for f in cfg.get("favorites", []):
                        nf = norm_fav(f)
                        if nf == old_pl_fav:
                            new_favs.append(new_pl_fav)
                        elif nf.startswith(old_track_prefix_fav):
                            rest = f[len(f"{src_folder}/{playlist_name}/"):]
                            new_favs.append(f"{dst_folder}/{target_playlist_name}/{rest}")
                        else:
                            new_favs.append(f)
                    cfg["favorites"] = new_favs

                    # Migrate order
                    if "order" in cfg and isinstance(cfg["order"], dict):
                        pl_tag = f"[PL]:{playlist_name}"
                        norm_pl_tag = norm(pl_tag)
                        for f_key in [src_folder, norm(src_folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                cfg["order"][f_key] = [x for x in cfg["order"][f_key] if x != pl_tag and norm(x) != norm_pl_tag]

                        target_tag = f"[PL]:{target_playlist_name}"
                        for f_key in [dst_folder, norm(dst_folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                if not any(x == target_tag or norm(x) == norm(target_tag) for x in cfg["order"][f_key]):
                                    cfg["order"][f_key].append(target_tag)

                    save_config(cfg)

                self.send_json({"status": "ok", "new_playlist_name": target_playlist_name})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/delete_playlist":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                folder = _normalize_rel_folder(req.get('folder'))
                playlist_name = req.get('playlist_name', '').strip()

                if folder.startswith("library/"):
                    folder = folder[8:]

                if not folder or '..' in folder.split('/') or not self._is_single_name(playlist_name):
                    self.send_json({"status": "error", "message": "Folder and playlist_name are required"}, 400)
                    return

                cat_dir = os.path.abspath(os.path.join(LIBRARY_DIR, folder))
                target_dir = os.path.abspath(os.path.join(cat_dir, playlist_name))
                if not is_safe_library_path(cat_dir, allow_base=False) or not is_safe_library_path(target_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                if target_dir == os.path.abspath(LIBRARY_DIR) or target_dir == cat_dir or Path(target_dir).resolve().parent != Path(cat_dir).resolve():
                    self.send_json({"status": "error", "message": "Cannot delete root library or category directory"}, 400)
                    return

                actual_dir = find_existing_file_variant(target_dir)
                if not actual_dir or not os.path.exists(actual_dir) or not os.path.isdir(actual_dir):
                    self.send_json({"status": "error", "message": "Плейлист не найден"}, 404)
                    return
                actual_cat = find_existing_file_variant(cat_dir) or cat_dir
                if not is_safe_library_path(actual_dir, allow_base=False) or Path(actual_dir).resolve().parent != Path(actual_cat).resolve():
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                playlist_name = os.path.basename(actual_dir)
                shutil.rmtree(actual_dir)

                with config_lock:
                    cfg = load_config()
                    durations = cfg.get("durations", {})
                    durations_mtime = cfg.get("durations_mtime", {})

                    prefix1 = f"/library/{folder}/{playlist_name}/"
                    prefix2 = f"/library/{norm(folder)}/{norm(playlist_name)}/"

                    for k in list(durations.keys()):
                        if k.startswith(prefix1) or k.startswith(prefix2):
                            durations.pop(k, None)

                    for k in list(durations_mtime.keys()):
                        if k.startswith(prefix1) or k.startswith(prefix2):
                            durations_mtime.pop(k, None)

                    old_pl_fav = norm_fav(f"{folder}/[PL]:{playlist_name}")
                    old_track_prefix_fav = norm_fav(f"{folder}/{playlist_name}/")

                    new_favs = []
                    for f in cfg.get("favorites", []):
                        nf = norm_fav(f)
                        if nf == old_pl_fav or nf.startswith(old_track_prefix_fav):
                            continue
                        new_favs.append(f)
                    cfg["favorites"] = new_favs

                    if "order" in cfg and isinstance(cfg["order"], dict):
                        pl_tag = f"[PL]:{playlist_name}"
                        norm_pl_tag = norm(pl_tag)
                        for f_key in [folder, norm(folder)]:
                            if f_key in cfg["order"] and isinstance(cfg["order"][f_key], list):
                                cfg["order"][f_key] = [x for x in cfg["order"][f_key] if x != pl_tag and norm(x) != norm_pl_tag]

                    save_config(cfg)

                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/create_folder":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                data = json.loads(body.decode('utf-8'))
                folder_name = _normalize_rel_folder(data.get('name'))
                if not folder_name or folder_name in ('.', '..') or '..' in folder_name.split('/'):
                    self.send_json({"status": "error", "message": "Invalid folder name"}, 400)
                    return
                if folder_name.startswith("Пресеты/") and os.path.exists(os.path.join(LIBRARY_DIR, "Основное", "Пресеты")):
                    folder_name = f"Основное/{folder_name}"
                target_p = os.path.abspath(os.path.join(LIBRARY_DIR, folder_name))
                if not is_safe_library_path(target_p, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                os.makedirs(target_p, exist_ok=True)
                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/delete_folder":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                data = json.loads(body.decode('utf-8'))
                folder_name = _normalize_rel_folder(data.get('folder'))
                if not folder_name or folder_name in ('.', '..') or '..' in folder_name.split('/'):
                    self.send_json({"status": "error", "message": "Invalid folder name"}, 400)
                    return
                target_p = os.path.abspath(os.path.join(LIBRARY_DIR, folder_name))
                if not is_safe_library_path(target_p, allow_base=False) or target_p == os.path.abspath(LIBRARY_DIR):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                actual_dir = find_existing_file_variant(target_p)
                if not actual_dir or not os.path.exists(actual_dir) or not os.path.isdir(actual_dir):
                    self.send_json({"status": "error", "message": "Папка не найдена"}, 404)
                    return
                if not is_safe_library_path(actual_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                shutil.rmtree(actual_dir)
                with config_lock:
                    cfg = load_config()
                    prefix = f"/library/{folder_name}/"
                    durations = cfg.get("durations", {})
                    for k in list(durations.keys()):
                        if k.startswith(prefix):
                            durations.pop(k, None)
                    durations_mtime = cfg.get("durations_mtime", {})
                    for k in list(durations_mtime.keys()):
                        if k.startswith(prefix):
                            durations_mtime.pop(k, None)
                    df = cfg.get("deck_folders", {})
                    for d in df:
                        df[d] = [x for x in df[d] if x != folder_name and not x.startswith(f"{folder_name}/")]
                    cfg["favorites"] = [f for f in cfg.get("favorites", []) if f != folder_name and not f.startswith(f"{folder_name}/")]
                    save_config(cfg)
                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/upload":
            try:
                query = urllib.parse.urlparse(self.path).query
                params = urllib.parse.parse_qs(query)
                folder = _normalize_rel_folder(params.get('folder', [''])[0])
                filename = params.get('filename', [''])[0].strip()
                filename = os.path.basename(filename.replace('\\', '/'))
                overwrite = params.get('overwrite', ['0'])[0] == '1'
                target_type = params.get('target', ['library'])[0].strip().lower()
                optimize_fx = params.get('optimize', ['1'])[0] == '1'
                base_dir = FX_LIBRARY_DIR if target_type == 'fx' else LIBRARY_DIR

                if not folder or not self._is_single_name(filename) or folder in ('.', '..') or '..' in folder.split('/'):
                    self.send_json({"status": "error", "message": "No folder or filename"}, 400)
                    return

                upload_ext = os.path.splitext(filename)[1].lower()
                if upload_ext not in AUDIO_EXTENSIONS and upload_ext not in IMAGE_EXTENSIONS:
                    self.send_json({"status": "error", "message": "Неподдерживаемый формат файла"}, 400)
                    return

                target_dir = os.path.abspath(os.path.join(base_dir, folder))
                target_file = os.path.abspath(os.path.join(target_dir, filename))
                if not is_safe_library_path(target_dir, base_dir=base_dir, allow_base=False) or not is_safe_library_path(target_file, base_dir=base_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return

                existing_variant = find_existing_file_variant(target_file)
                if existing_variant and not is_safe_library_path(existing_variant, base_dir=base_dir, allow_base=False):
                    self.send_json({"status": "error", "message": "Access denied"}, 403)
                    return
                if existing_variant and not overwrite:
                    self.send_json({"status": "conflict", "message": "Файл уже существует"}, 409)
                    return

                os.makedirs(target_dir, exist_ok=True)
                content_length = int(self.headers.get('Content-Length', 0))

                write_target = existing_variant if (existing_variant and overwrite) else target_file
                with open(write_target, 'wb') as f:
                    remaining = content_length
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 65536))
                        if not chunk:
                            break
                        f.write(chunk)
                        remaining -= len(chunk)

                with config_lock:
                    cfg = load_config()
                    if target_type == 'fx':
                        raw_key = f"/fx_library/{folder}/{filename}"
                        cfg.get("durations", {}).pop(raw_key, None)
                    else:
                        raw_key = f"/library/{folder}/{filename}"
                        norm_key = f"/library/{norm(folder)}/{norm(filename)}"
                        cfg.get("durations", {}).pop(raw_key, None)
                        cfg.get("durations", {}).pop(norm_key, None)
                        cfg.get("durations_mtime", {}).pop(raw_key, None)
                        cfg.get("durations_mtime", {}).pop(norm_key, None)
                    save_config(cfg)

                if target_type == 'fx' and optimize_fx and upload_ext in AUDIO_EXTENSIONS:
                    threading.Thread(target=run_fx_batch_optimization, daemon=True).start()
                elif target_type != 'fx':
                    threading.Thread(target=run_duration_scanner, daemon=True).start()
                self.send_json({"status": "ok", "optimizing": bool(target_type == 'fx' and optimize_fx and upload_ext in AUDIO_EXTENSIONS)})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/fx/optimize":
            pending = list_pending_fx_files()
            if not FX_OPT_STATE.get("running") and pending:
                threading.Thread(target=run_fx_batch_optimization, daemon=True).start()
            self.send_json({"status": "started" if pending else "idle", "pending_count": len(pending), "running": FX_OPT_STATE.get("running", False)})
            return

        if clean_path == "/api/open_folder":
            query = urllib.parse.urlparse(self.path).query
            target_type = urllib.parse.parse_qs(query).get('target', ['library'])[0]
            if target_type == "bin":
                open_folder_in_os(TOOLS_DIR)
            elif target_type == "fx":
                open_folder_in_os(FX_LIBRARY_DIR)
            else:
                open_folder_in_os(LIBRARY_DIR)
            self.send_json({"status": "ok"})
            return

        if clean_path == "/api/playback_state":
            global RUNTIME_PLAYBACK_STATE
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                data = json.loads(body.decode('utf-8'))
                if isinstance(data, dict):
                    req_boot_id = data.get("boot_id")
                    if not req_boot_id or req_boot_id == SERVER_BOOT_ID:
                        with playback_state_lock:
                            RUNTIME_PLAYBACK_STATE = data.get("state", {})
                self.send_json({"status": "ok"})
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        if clean_path == "/api/shutdown":
            with playback_state_lock:
                RUNTIME_PLAYBACK_STATE.clear()
            body = b'{"status":"shutting_down"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
            except Exception:
                pass
            def delayed_exit():
                try:
                    if os.path.exists(SERVER_PID_FILE):
                        os.remove(SERVER_PID_FILE)
                except Exception:
                    pass
                time.sleep(0.3)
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
                self.send_json({"status": "ok"})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/backup/import":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req_data = json.loads(body.decode('utf-8'))
                payload = req_data.get("backup") if ("backup" in req_data and isinstance(req_data["backup"], dict)) else req_data
                options = req_data.get("options") if isinstance(req_data, dict) else None
                counts, updated_cfg = restore_backup_data(payload, options)
                self.send_json({"status": "ok", "message": "Бэкап успешно восстановлен", "restored": counts, "config": updated_cfg})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/backup/create_snapshot":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                req = {}
                if content_length > 0:
                    body = self.rfile.read(content_length)
                    try:
                        req = json.loads(body.decode('utf-8'))
                    except Exception:
                        req = {}
                fname, manifest = create_backup_snapshot(req.get("label"))
                self.send_json({"status": "ok", "filename": fname, "summary": manifest.get("summary")})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        if clean_path == "/api/backup/restore_snapshot":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                req = json.loads(body.decode('utf-8'))
                filename = (req.get("filename") or "").strip()
                filepath = os.path.join(BACKUPS_DIR, filename) if self._is_single_name(filename) else ""
                if not filepath or not is_safe_library_path(filepath, base_dir=BACKUPS_DIR, allow_base=False) or not os.path.isfile(filepath):
                    self.send_json({"status": "error", "message": "Файл снимка не найден"}, 404)
                    return
                with open(filepath, "r", encoding="utf-8") as f:
                    snapshot_data = json.load(f)
                counts, updated_cfg = restore_backup_data(snapshot_data, req.get("options"))
                self.send_json({"status": "ok", "restored": counts, "config": updated_cfg})
                return
            except Exception as e:
                self.send_json({"status": "error", "message": str(e)}, 500)
                return

        self.send_error(404, f"API endpoint not found: {clean_path}")

ACTUAL_PORT = None

SERVER_PID_FILE = os.path.join(DATA_DIR, ".server.pid")

def _is_soundboard_pid(t_pid):
    """Verify that a PID belongs to a Dynamic Soundboard server process (never an arbitrary app)."""
    try:
        if sys.platform == "win32":
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {t_pid}", "/FO", "CSV", "/NH"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8", errors="replace", timeout=3, **SUBPROCESS_KWARGS
            )
            image = res.stdout.strip().split('","')[0].strip('"').lower() if res.stdout.strip().startswith('"') else ""
            return image == "dynamic soundboard.exe"
        res = subprocess.run(["ps", "-p", str(t_pid), "-o", "command="], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=3)
        cmd = res.stdout.strip()
        return bool(cmd) and ("Dynamic Soundboard" in cmd or "server.py" in cmd)
    except Exception:
        return False

def cleanup_previous_instances():
    """Terminate only a verified stale Dynamic Soundboard instance recorded in the user-space PID file.

    Never kills arbitrary listeners on ports 8000..8024 or system-wide helper binaries;
    the port pool fallback in run_server() handles foreign port owners.
    """
    my_pid = os.getpid()
    safe_pids = {my_pid}
    if hasattr(os, "getppid"):
        try:
            ppid = os.getppid()
            if ppid > 0:
                safe_pids.add(ppid)
        except Exception:
            pass

    try:
        with open(SERVER_PID_FILE, "r", encoding="utf-8") as f:
            old_pid = int(f.read().strip() or "0")
    except Exception:
        old_pid = 0

    if old_pid > 4 and old_pid not in safe_pids and _is_soundboard_pid(old_pid):
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(old_pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, **SUBPROCESS_KWARGS)
            else:
                os.kill(old_pid, signal.SIGTERM)
                for _ in range(20):
                    time.sleep(0.05)
                    try:
                        os.kill(old_pid, 0)
                    except OSError:
                        break
                else:
                    os.kill(old_pid, signal.SIGKILL)
            time.sleep(0.3)
        except Exception:
            pass

    try:
        with open(SERVER_PID_FILE, "w", encoding="utf-8") as f:
            f.write(str(my_pid))
    except Exception:
        pass

_MACOS_HOTKEY_REFS = []
_MACOS_HOTKEY_HANDLER_REF = None
_MACOS_HOTKEY_CALLBACK = None


def _macos_register_global_hotkeys():
    """Register native macOS Carbon global hotkeys for XPPen/remote control when running standalone (Chrome)."""
    global _MACOS_HOTKEY_HANDLER_REF, _MACOS_HOTKEY_CALLBACK
    if sys.platform != "darwin" or _MACOS_HOTKEY_HANDLER_REF is not None:
        return False
    try:
        import ctypes

        carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")

        class EventTypeSpec(ctypes.Structure):
            _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]

        class EventHotKeyID(ctypes.Structure):
            _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]

        HandlerProc = ctypes.CFUNCTYPE(
            ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        )

        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.GetApplicationEventTarget.argtypes = []

        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            HandlerProc,
            ctypes.c_uint32,
            ctypes.POINTER(EventTypeSpec),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]

        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            EventHotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]

        carbon.GetEventKind.restype = ctypes.c_uint32
        carbon.GetEventKind.argtypes = [ctypes.c_void_p]

        carbon.GetEventParameter.restype = ctypes.c_int32
        carbon.GetEventParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.c_void_p,
        ]

        kEventClassKeyboard = 0x6B657962  # 'keyb'
        kEventHotKeyPressed = 5
        kEventHotKeyReleased = 6
        kEventParamDirectObject = 0x2D2D2D2D  # '----'
        typeEventHotKeyID = 0x686B6964  # 'hkid'
        mods = 0x1000 | 0x0200  # controlKey | shiftKey
        signature = 0x44534244  # 'DSBD'

        bindings = [
            (1, 0x28, "dial_sound_up"),     # K
            (2, 0x26, "dial_sound_down"),   # J
            (3, 0x20, "master_mute"),       # U
            (4, 0x01, "fade_all"),          # S
            (5, 0x12, "deck_1"),            # 1
            (6, 0x13, "deck_2"),            # 2
            (7, 0x14, "deck_3"),            # 3
            (8, 0x15, "deck_4"),            # 4
            (9, 0x0C, "crossfade_1_2"),     # Q
            (10, 0x0D, "crossfade_1_3"),    # W
            (11, 0x0E, "crossfade_2_3"),    # E
            (12, 0x0F, "crossfade_3_4"),    # R
        ]
        action_by_id = {hk_id: act for hk_id, _, act in bindings}

        def _on_hotkey(_next_handler, event_ref, _user_data):
            if not event_ref:
                return -9874  # eventNotHandledErr
            hk_id = EventHotKeyID()
            err = carbon.GetEventParameter(
                event_ref,
                kEventParamDirectObject,
                typeEventHotKeyID,
                None,
                ctypes.sizeof(EventHotKeyID),
                None,
                ctypes.byref(hk_id),
            )
            if err != 0:
                return err
            base_action = action_by_id.get(hk_id.id)
            if not base_action:
                return 0
            is_release = carbon.GetEventKind(event_ref) == kEventHotKeyReleased
            is_deck = base_action.startswith("deck_")
            if is_release and not is_deck:
                return 0
            action = f"{base_action}_{'up' if is_release else 'down'}" if is_deck else base_action
            broadcast_remote_action({"action": action})
            return 0

        _MACOS_HOTKEY_CALLBACK = HandlerProc(_on_hotkey)
        specs = (EventTypeSpec * 2)(
            EventTypeSpec(kEventClassKeyboard, kEventHotKeyPressed),
            EventTypeSpec(kEventClassKeyboard, kEventHotKeyReleased),
        )
        handler_ref = ctypes.c_void_p()
        target = carbon.GetApplicationEventTarget()
        st = carbon.InstallEventHandler(
            target, _MACOS_HOTKEY_CALLBACK, 2, specs, None, ctypes.byref(handler_ref)
        )
        if st != 0:
            return False
        _MACOS_HOTKEY_HANDLER_REF = handler_ref

        for hk_id, key_code, _ in bindings:
            ref = ctypes.c_void_p()
            reg_err = carbon.RegisterEventHotKey(
                key_code,
                mods,
                EventHotKeyID(signature, hk_id),
                target,
                0,
                ctypes.byref(ref),
            )
            if reg_err == 0 and ref.value:
                _MACOS_HOTKEY_REFS.append(ref)
        return bool(_MACOS_HOTKEY_REFS)
    except Exception:
        return False


def _macos_run_event_loop():
    """Run macOS NSApplication event loop on the main thread so the Dock icon stops bouncing and responds to Quit."""
    if sys.platform != "darwin":
        return False
    try:
        import ctypes
        import ctypes.util
        objc_path = ctypes.util.find_library("objc")
        if not objc_path:
            return False
        objc = ctypes.cdll.LoadLibrary(objc_path)
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.objc_msgSend.restype = ctypes.c_void_p
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        ns_app_cls = objc.objc_getClass(b"NSApplication")
        app = objc.objc_msgSend(ns_app_cls, objc.sel_registerName(b"sharedApplication"))
        _macos_register_global_hotkeys()
        objc.objc_msgSend(app, objc.sel_registerName(b"run"))
        return True
    except Exception:
        return False


def run_server():
    global PORT, ACTUAL_PORT
    os.chdir(BASE_DIR)
    try:
        migrate_library_to_genres()
    except Exception as e:
        print(f"[DynamicSoundboard] Migration error on start: {e}")
    
    import socket
    class ReuseThreadingServer(ThreadingHTTPServer):
        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            super().server_bind()

    server = None
    _env_port = os.environ.get("DS_PORT", "").strip()
    if _env_port:
        try:
            _forced_port = int(_env_port)
        except ValueError:
            raise RuntimeError(f"Некорректный DS_PORT: {_env_port}")
        if not (1 <= _forced_port <= 65535):
            raise RuntimeError(f"DS_PORT вне диапазона 1..65535: {_forced_port}")
        port_candidates = (_forced_port,)
    else:
        port_candidates = range(8000, 8025)

    for p in port_candidates:
        try:
            server = ReuseThreadingServer(("127.0.0.1", p), MultiDeckServer)
            PORT = p
            ACTUAL_PORT = p
            break
        except OSError:
            continue

    if not server:
        raise RuntimeError("Не удалось занять свободный порт")

    print(f"Dynamic Soundboard v{APP_VERSION} запущен: http://127.0.0.1:{PORT}", flush=True)
    threading.Thread(target=run_duration_scanner, daemon=True).start()
    skip_hotkeys = os.environ.get("DS_SKIP_HOTKEYS", "").strip().lower() in ("1", "true", "yes", "on")
    if sys.platform == "darwin" and not skip_hotkeys:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        if not _macos_run_event_loop():
            server.serve_forever()
    else:
        server.serve_forever()

def should_open_browser():
    """Проверяет, нужно ли открывать браузер при запуске сервера."""
    if any(arg in sys.argv for arg in ("--no-browser", "--headless", "-n")):
        return False
    if os.environ.get("DS_NO_BROWSER", "").strip().lower() in ("1", "true", "yes", "on") or \
       os.environ.get("NO_BROWSER", "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    try:
        cfg = load_config()
        if cfg.get("auto_open_browser") is False:
            return False
    except Exception:
        pass
    return True

def open_browser():
    if not should_open_browser():
        return
    for _ in range(60):
        time.sleep(0.1)
        if ACTUAL_PORT:
            break
    port = ACTUAL_PORT or 8000
    time.sleep(0.25)
    webbrowser.open(f"http://127.0.0.1:{port}")

if __name__ == "__main__":
    if any(arg in sys.argv for arg in ("-h", "--help")):
        print(f"Dynamic Soundboard v{APP_VERSION}")
        print("Использование: python3 server.py [ПАРАМЕТРЫ]")
        print("Параметры:")
        print("  --no-browser, --headless, -n   Запустить сервер без автоматического открытия браузера")
        print("  -h, --help                     Показать эту справку")
        sys.exit(0)
    try:
        skip_cleanup = os.environ.get("DS_NO_PID_CLEANUP", "").strip().lower() in ("1", "true", "yes", "on")
        if not skip_cleanup:
            cleanup_orphaned_version_procs()
            cleanup_previous_instances()
        if should_open_browser():
            threading.Thread(target=open_browser, daemon=True).start()
        run_server()
    except Exception as e:
        log_dir = DATA_DIR
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "crash.log"), "w", encoding="utf-8") as f:
            import traceback
            traceback.print_exc(file=f)
        sys.exit(1)