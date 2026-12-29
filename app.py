"""
字幕產生器（編輯器版）

介面在 web/index.html，用 pywebview 開成桌面視窗。
這支程式在本機（127.0.0.1）開一個小伺服器給介面使用：
  - 播放影片（支援拖曳進度）
  - 產生波形
  - 執行語音辨識（make_srt.py）
  - 讀取／儲存 SRT
"""

import glob
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import webview

import projects
import render
import tracks
import updater
from srt_io import parse_srt, write_srt

from paths import APP_DIR, DATA_DIR  # noqa: E402

WEB_DIR = APP_DIR / "web"
LOG_FILE = DATA_DIR / "error.log"
PORT = 47821  # 固定的連接埠：介面設定（字幕樣式等）存在瀏覽器裡，連接埠變了就會讀不到
TOKEN = secrets.token_urlsafe(24)  # 只有這個視窗知道，避免其他網頁呼叫本機伺服器
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 執行 ffmpeg 時不跳出黑色視窗
PEAK_RATE = 100  # 波形：每秒 100 個點
MODELS = {"breeze", "large-v3", "medium", "small"}  # 介面可以選的辨識模式

mimetypes.add_type("video/mp4", ".mov")
mimetypes.add_type("video/mp4", ".m4v")
mimetypes.add_type("video/webm", ".mkv")
mimetypes.add_type("audio/mp4", ".m4a")

WINDOW = None


def log_error():
    LOG_FILE.write_text(traceback.format_exc(), encoding="utf-8")


# ---------------- 工具 ----------------
def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if path:
        return path
    bundled = APP_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"  # 安裝程式下載的
    if bundled.is_file():
        return str(bundled)
    pattern = os.path.expandvars(
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\*\bin\ffmpeg.exe")
    hits = glob.glob(pattern)
    if hits:
        return hits[0]
    raise RuntimeError("找不到 ffmpeg，無法讀取音訊")


def stream_count(path):
    """影片裡有幾條聲軌（讀不到就當作 1 條）。"""
    try:
        return len(tracks.audio_info(render.find_ffprobe(find_ffmpeg()), path)["streams"])
    except (OSError, ValueError):
        return 1


_peaks_cache = {}
_kinds_cache = {}  # 每條聲軌是不是有人講話


def compute_peaks(path):
    """用 ffmpeg 把音訊解成單聲道，算出每 10 毫秒的音量，給介面畫波形。"""
    if path in _peaks_cache:
        return _peaks_cache[path]
    streams = stream_count(path)
    cached = projects.load_peaks(path, streams)  # 之前算過就直接用（大影片要算很久）
    if cached:
        _peaks_cache[path] = cached
        return cached
    proc = subprocess.run(
        [find_ffmpeg(), "-v", "error", "-i", path, "-vn", *tracks.mix_args(streams), "-ac", "1", "-ar", "8000",
         "-f", "s16le", "-"],
        capture_output=True, creationflags=NO_WINDOW)
    raw = np.frombuffer(proc.stdout, dtype=np.int16)
    if raw.size == 0:
        raise RuntimeError("讀不到音訊：" + proc.stderr.decode(errors="ignore")[-300:])
    step = 8000 // PEAK_RATE
    n = raw.size // step
    peaks = np.abs(raw[: n * step].astype(np.int32)).reshape(n, step).max(axis=1)
    ref = float(np.percentile(peaks, 99.5)) or 1.0
    result = {
        "rate": PEAK_RATE,
        "duration": raw.size / 8000,
        "peaks": np.clip(peaks / ref * 100, 0, 100).astype(np.uint8).tolist(),
    }
    _peaks_cache[path] = result
    try:
        projects.save_peaks(path, result, streams)
    except OSError:
        log_error()
    return result


# ---------------- 語音辨識工作 ----------------
class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.models = {}
        self.engine = None
        self.thread = None
        self.reset()

    def reset(self):
        self.status = "idle"  # idle / loading / running / done / stopped / error
        self.message = ""
        self.progress = 0.0
        self.lines = []
        self.who = ""  # 多人分軌：正在辨識誰
        self.device = ""
        self.stop = threading.Event()

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, path, model_name, taiwan, max_chars, vocab, speakers=None):
        self.reset()
        self.status = "loading"
        self.message = "正在啟動辨識引擎…"
        self.thread = threading.Thread(
            target=self._run, args=(path, model_name, taiwan, max_chars, vocab, speakers or []), daemon=True)
        self.thread.start()

    def _run_tracks(self, path, model, taiwan, max_chars, vocab, speakers):
        """多人分軌：每條聲軌各自辨識，再依時間合在一起。每句的 spk 是第幾個人。"""
        out, n = Path(path).with_suffix(".srt"), len(speakers)

        def save():
            # 不能直接改 self.lines 的順序：介面是照「收到第幾句」來拿的，順序一變就會重複或漏掉
            lines = sorted(self.lines, key=lambda x: x["start"])
            write_srt(out, lines)
            projects.save_speakers(path, speakers, lines)

        for i, sp in enumerate(speakers):
            self.who = f"{sp['name']}（{i + 1}/{n}）"
            self.status, self.message = "loading", f"正在讀取 {sp['name']} 的聲軌…"
            try:
                audio = tracks.decode(find_ffmpeg(), sp["path"] or path, sp["stream"], sp["offset"])
            except RuntimeError as e:
                raise RuntimeError(f"{sp['name']}：{e}") from e
            if self.stop.is_set():
                break
            duration, gen = self.engine.transcribe_lines(model, audio, taiwan, max_chars, vocab)
            self.status = "running"
            for line in gen:
                if self.stop.is_set():
                    break
                with self.lock:
                    self.lines.append({**line, "spk": i})
                self.progress = (i + min(line["end"] / duration, 1.0)) / n if duration else 0
            del audio
            self.progress = (i + 1) / n
            if self.stop.is_set():
                break
        with self.lock:
            save()

    def _run(self, path, model_name, taiwan, max_chars, vocab, speakers):
        try:
            if self.engine is None:
                import make_srt
                self.engine = make_srt
            if model_name not in self.models:
                self.message = f"正在載入模型 {model_name}（第一次使用要先下載，請稍候）…"
                self.models[model_name] = self.engine.load_model(model_name)
            model, self.device = self.models[model_name]
            if speakers:
                self._run_tracks(path, model, taiwan, max_chars, vocab, speakers)
                self.status, self.progress = ("stopped", self.progress) if self.stop.is_set() else ("done", 1.0)
                return
            self.message = "正在分析音訊…"
            n = stream_count(path)  # 有好幾條聲軌就全部混在一起，不然只會辨識到第一條
            src = tracks.decode(find_ffmpeg(), path, mix=n) if n > 1 else path
            duration, gen = self.engine.transcribe_lines(model, src, taiwan, max_chars, vocab)
            self.status = "running"
            self.message = f"辨識中（{self.device}）"
            out = Path(path).with_suffix(".srt")
            for line in gen:
                if self.stop.is_set():
                    break
                with self.lock:
                    self.lines.append(line)
                    if len(self.lines) % 20 == 0:
                        write_srt(out, self.lines)
                if duration:
                    self.progress = min(line["end"] / duration, 1.0)
            with self.lock:
                write_srt(out, self.lines)
                projects.save_speakers(path, [], self.lines)
            if self.stop.is_set():
                self.status = "stopped"
            else:
                self.status, self.progress = "done", 1.0
        except Exception as e:  # noqa: BLE001
            log_error()
            self.status = "error"
            self.message = f"{e}（詳細內容在 {LOG_FILE}）"


JOB = Job()
RENDER = render.Render(DATA_DIR / ".cache")  # 輸出有樣式的字幕影片
UPDATER = updater.Updater()  # 安裝版的自動更新


def clean_speakers(items):
    """檢查介面傳來的說話者資料，只留需要的欄位。"""
    out = []
    for i, s in enumerate((items or [])[:tracks.MAX_TRACKS]):
        color = str(s.get("color", ""))
        stream = s.get("stream")
        out.append({
            "name": str(s.get("name", "")).strip()[:30] or f"說話者 {i + 1}",
            "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#2b7de9",
            "path": str(s.get("path") or ""),  # 空的 = 影片本身
            "stream": None if stream is None else max(0, int(stream)),
            "offset": max(-36000.0, min(36000.0, float(s.get("offset") or 0))),
        })
    return out


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .") or "_"


# ---------------- 本機伺服器 ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, msg, code=400):
        self._json({"error": msg}, code)

    def _authed(self, query):
        return (self.headers.get("X-Token") == TOKEN
                or query.get("t", [""])[0] == TOKEN)

    def do_GET(self):
        try:
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            if url.path == "/":
                body = (WEB_DIR / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if not self._authed(q):
                return self._error("forbidden", 403)
            path = q.get("path", [""])[0]
            if url.path == "/media":
                return self._send_file(path)
            if url.path == "/api/peaks":
                return self._json(compute_peaks(path))
            if url.path == "/api/srt":
                srt = Path(path).with_suffix(".srt")
                if srt.exists():
                    data = srt.read_bytes()
                    try:
                        text = data.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        text = data.decode("cp950", errors="replace")
                    lines = parse_srt(text)
                    return self._json({"speakers": projects.load_speakers(path, lines),
                                       "lines": lines, "file": str(srt)})
                return self._json({"lines": [], "speakers": [], "file": None})
            if url.path == "/api/track_kinds":
                if path not in _kinds_cache:
                    _kinds_cache[path] = tracks.analyze(find_ffmpeg(), path, min(stream_count(path), 16))
                return self._json({"kinds": _kinds_cache[path]})
            if url.path == "/api/audio_info":
                return self._json(tracks.audio_info(render.find_ffprobe(find_ffmpeg()), path))
            if url.path == "/api/projects":
                return self._json({"projects": projects.list_projects()})
            if url.path == "/api/thumb":
                p = projects.get(q.get("id", [""])[0])
                thumb = projects.make_thumb(p, find_ffmpeg()) if p and Path(p["video"]).is_file() else None
                if not thumb:
                    return self._error("沒有縮圖", 404)
                body = thumb.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(body)
                return
            if url.path == "/api/lexicon":
                import lexicon
                lex = lexicon.load()
                return self._json({
                    "lexicon": lex,
                    "presets": {p: lexicon.preset_words(p) for p in lexicon.preset_names()},
                    "hotwords": lexicon.hotwords(lexicon.all_words(lex)),
                })
            if url.path == "/api/job":
                since = int(q.get("since", ["0"])[0])
                with JOB.lock:
                    return self._json({
                        "status": JOB.status, "message": JOB.message,
                        "progress": JOB.progress, "device": JOB.device, "who": JOB.who,
                        "total": len(JOB.lines), "lines": JOB.lines[since:],
                    })
            if url.path == "/api/render/status":
                return self._json(RENDER.state())
            if url.path == "/api/fonts":
                return self._json({"fonts": render.installed_fonts()})
            if url.path == "/api/update/check":
                try:
                    return self._json(updater.check())
                except Exception as e:  # noqa: BLE001  沒網路之類的，不算錯誤
                    return self._json({"installed": True, "error": str(e)})
            if url.path == "/api/update/status":
                return self._json({"status": UPDATER.status, "message": UPDATER.message})
            self._error("not found", 404)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except Exception as e:  # noqa: BLE001
            log_error()
            self._error(str(e), 500)

    def do_POST(self):
        try:
            url = urllib.parse.urlparse(self.path)
            if self.headers.get("X-Token") != TOKEN:
                return self._error("forbidden", 403)
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            if url.path == "/api/transcribe":
                if JOB.running():
                    return self._error("已經在辨識中了", 409)
                path = data["path"]
                if not Path(path).is_file():
                    return self._error("找不到影片檔")
                model = data.get("model", "breeze")
                if model not in MODELS:
                    return self._error("不認識的辨識模式")
                speakers = clean_speakers(data.get("speakers"))
                for s in speakers:
                    if s["path"] and not Path(s["path"]).is_file():
                        return self._error(f"找不到 {s['name']} 的音訊檔")
                JOB.start(path, model, bool(data.get("taiwan")),
                          max(6, min(40, int(data.get("max_chars", 16)))),
                          str(data.get("vocab", ""))[:2000], speakers)
                return self._json({"ok": True})
            if url.path == "/api/lexicon":
                import lexicon
                lex = lexicon.save(data)
                return self._json({"ok": True, "lexicon": lex,
                                   "hotwords": lexicon.hotwords(lexicon.all_words(lex))})
            if url.path == "/api/projects/open":
                if not Path(data["path"]).is_file():
                    return self._error("找不到影片檔")
                return self._json({"project": projects.open_project(data["path"])})
            if url.path == "/api/projects/update":
                return self._json({"project": projects.update(data["id"], data)})
            if url.path == "/api/projects/remove":
                projects.remove(data["id"])
                return self._json({"ok": True})
            if url.path == "/api/projects/relocate":
                if not Path(data["path"]).is_file():
                    return self._error("找不到影片檔")
                return self._json({"project": projects.relocate(data["id"], data["path"])})
            if url.path == "/api/open_folder":
                p = Path(data["path"])
                if p.exists():
                    subprocess.Popen(["explorer", "/select,", str(p)], creationflags=NO_WINDOW)
                return self._json({"ok": True})
            if url.path == "/api/suggest_fix":
                import lexicon
                return self._json({"fix": lexicon.suggest_fix(str(data["old"]), str(data["new"]))})
            if url.path == "/api/stop":
                JOB.stop.set()
                return self._json({"ok": True})
            if url.path == "/api/render/begin":
                return self._json(RENDER.begin(find_ffmpeg(), data["path"], data["mode"], data["out"]))
            if url.path == "/api/render/frames":
                RENDER.add_frames(data["id"], data["frames"])
                return self._json({"ok": True})
            if url.path == "/api/render/start":
                RENDER.start(data["id"], data["lines"])
                return self._json({"ok": True})
            if url.path == "/api/render/stop":
                RENDER.cancel()
                return self._json({"ok": True})
            if url.path == "/api/update/apply":
                if JOB.running() or RENDER.running():
                    return self._error("正在辨識或輸出字幕影片，完成後才能更新", 409)
                if not updater.info():
                    return self._error("只有安裝版可以自動更新")
                sha = str(data.get("sha", ""))
                if not re.fullmatch(r"[0-9a-f]{40}", sha):
                    return self._error("版本號碼不對")
                UPDATER.start(sha)
                return self._json({"ok": True})
            if url.path == "/api/update/restart":
                if UPDATER.status != "done":
                    return self._error("還沒更新完成")
                updater.restart()
                threading.Timer(0.5, lambda: os._exit(0)).start()
                return self._json({"ok": True})
            if url.path == "/api/save":
                path = data["path"]
                if not path.lower().endswith(".srt"):
                    return self._error("只能存成 .srt 檔")
                write_srt(path, data["lines"])
                if data.get("video"):  # 專案本身的字幕（不是另外匯出的）：也記下每句是誰講的
                    projects.save_speakers(data["video"], clean_speakers(data.get("speakers")), data["lines"])
                return self._json({"ok": True, "file": path})
            if url.path == "/api/export_each":
                # 每個人各存一個 SRT；已經有同名的檔案就先問，不直接蓋掉
                folder, used, files = Path(data["dir"]), set(), []
                if not folder.is_dir():
                    return self._error("找不到資料夾")
                for i, s in enumerate(clean_speakers(data["speakers"])):
                    lines = [x for x in data["lines"] if int(x.get("spk") or 0) == i]
                    if not lines:
                        continue
                    name = safe_name(f"{data['stem']}_{s['name']}")
                    if name.lower() in used:
                        name += f"_{i + 1}"
                    used.add(name.lower())
                    files.append((folder / f"{name}.srt", lines))
                exists = [f.name for f, _ in files if f.exists()]
                if exists and not data.get("overwrite"):
                    return self._json({"exists": exists})
                for f, lines in files:
                    write_srt(f, lines)
                return self._json({"ok": True, "files": [str(f) for f, _ in files]})
            self._error("not found", 404)
        except Exception as e:  # noqa: BLE001
            log_error()
            self._error(str(e), 500)

    def _send_file(self, path):
        """傳送影片，支援 Range（讓影片可以拖曳進度）。"""
        if not os.path.isfile(path):
            return self._error("找不到檔案", 404)
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m:
            s, e = m.groups()
            if s:
                start = int(s)
                if e:
                    end = min(int(e), size - 1)
            elif e:
                start = max(0, size - int(e))
            code = 206
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(code)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(1 << 20, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


# ---------------- 給介面呼叫的視窗功能 ----------------
MEDIA_FILTER = ("影片或音訊 (*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.flv;"
                "*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg)", "所有檔案 (*.*)")


class Api:
    def open_file(self):
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, file_types=MEDIA_FILTER)
        return result[0] if result else None

    def open_audio(self):
        """選一個或多個音訊檔（多人分軌用）。"""
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=MEDIA_FILTER)
        return list(result) if result else []

    def choose_folder(self, directory=""):
        result = WINDOW.create_file_dialog(webview.FileDialog.FOLDER, directory=directory or "")
        if not result:
            return None
        return result if isinstance(result, str) else result[0]

    SAVE_TYPES = {"srt": ("SRT 字幕 (*.srt)", ".srt"),
                  "mov": ("透明背景字幕影片 (*.mov)", ".mov"),
                  "mp4": ("MP4 影片 (*.mp4)", ".mp4")}

    def save_file(self, directory, filename, kind="srt"):
        label, ext = self.SAVE_TYPES.get(kind, self.SAVE_TYPES["srt"])
        result = WINDOW.create_file_dialog(
            webview.FileDialog.SAVE, directory=directory or "", save_filename=filename,
            file_types=(label,))
        if not result:
            return None
        path = result if isinstance(result, str) else result[0]
        return path if path.lower().endswith(ext) else path + ext


def bind_drop():
    """讓使用者可以把檔案拖進視窗。"""
    try:
        from webview.dom import DOMEventHandler

        def on_drop(e):
            for f in e.get("dataTransfer", {}).get("files", []):
                path = f.get("pywebviewFullPath")
                if path:
                    WINDOW.evaluate_js(f"window.app && app.openPath({json.dumps(path)})")
                    break

        WINDOW.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        WINDOW.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception:  # noqa: BLE001
        log_error()


def preload():
    """先在背景載入斷詞字典，第一次改字時就不用等。"""
    try:
        import lexicon
        import segmenter
        segmenter.jieba.initialize()
        segmenter.add_words(lexicon.all_words(lexicon.load()))
    except Exception:  # noqa: BLE001
        log_error()


def start_server(port=0):
    """port=0 是隨便挑一個（測試用）；正式執行用固定的 PORT，被占用了才隨便挑。"""
    threading.Thread(target=preload, daemon=True).start()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def wait_for_exit(pid, timeout=15):
    """更新後重新開啟時，先等舊的視窗完全關掉（才拿得到同一個連接埠）。"""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
        if h:
            k32.WaitForSingleObject(h, int(timeout * 1000))
            k32.CloseHandle(h)
    except Exception:  # noqa: BLE001
        time.sleep(2)


def main():
    global WINDOW
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--after-update":
        wait_for_exit(args[1])
        args = args[2:]
    port = start_server(PORT)
    url = f"http://127.0.0.1:{port}/?t={TOKEN}"
    if args and Path(args[0]).is_file():  # 把影片拖到捷徑上開啟
        url += "&open=" + urllib.parse.quote(str(Path(args[0]).resolve()))
    if updater.just_updated():
        url += "&updated=1"
    WINDOW = webview.create_window(
        "字幕產生器", url, js_api=Api(),
        width=1440, height=900, min_size=(1000, 680), background_color="#11161c",
        maximized=True, text_select=True)
    WINDOW.events.loaded += bind_drop
    try:  # 讓工作列顯示自己的圖示，而不是 Python 的
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SubtitleTool.App")
    except Exception:
        pass
    icon = APP_DIR / "icon.ico"
    webview.start(private_mode=False, storage_path=str(DATA_DIR / ".webdata"),
                  icon=str(icon) if icon.is_file() else None)
    RENDER.cancel()  # 關掉視窗時，也停掉還在輸出的 ffmpeg
    time.sleep(0.3)
    os._exit(0)  # 關掉視窗就結束（包含還在跑的辨識）


if __name__ == "__main__":
    main()
