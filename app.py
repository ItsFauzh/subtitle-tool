"""
你說啥？（自動字幕產生器）

介面在 web/index.html，用 pywebview 開成桌面視窗。
這支程式在本機（127.0.0.1）開一個小伺服器給介面使用：
  - 播放影片（支援拖曳進度）
  - 產生波形
  - 執行語音辨識（make_srt.py）
  - 讀取／儲存 SRT
"""

if __name__ == "__main__":  # 工作管理員要顯示「你說啥？」：在載入其他東西之前，先換成有名字的執行檔
    import appname
    appname.relaunch()

import functools
import hashlib
import glob
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import webview
from webview.dom import _dnd_state

import capfonts
import cleanup
import cutter
import download
import pcfonts
import prstyle
import premiere
import projects
import render
import tracks
import updater
import winpos
import zh
from srt_io import import_srt, parse_srt, read_text, save_problem, write_srt

from paths import APP_DIR, DATA_DIR, MODEL_DIR  # noqa: E402

WEB_DIR = APP_DIR / "web"
MAX_SCRIPT = 200000  # 逐字稿最多幾個字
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
    try:
        LOG_FILE.write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:  # 硬碟滿了也寫不進去：不能因為這樣，後面的錯誤處理就沒做
        pass


# ---------------- 工具 ----------------
@functools.cache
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


def compute_peaks(path, stream=0):
    """一條聲軌每 10 毫秒的音量，給介面畫波形。"""
    cached = projects.load_peaks(path, stream)  # 之前算過就直接用（大影片要算很久）；影片重新輸出過的話會重算
    if cached:
        return cached
    audio = np.abs(tracks.decode(find_ffmpeg(), path, stream, rate=8000))
    step = 8000 // PEAK_RATE
    n = audio.size // step
    peaks = audio[: n * step].reshape(n, step).max(axis=1)
    # 以這條聲軌講話的音量為準；下限 0.02 讓幾乎沒聲音的聲軌看起來就是平的，不會把雜訊放大
    ref = max(float(np.percentile(peaks, 99.5)) if n else 0.0, 0.02)
    result = {
        "rate": PEAK_RATE,
        "duration": audio.size / 8000,
        "peaks": np.clip(peaks / ref * 100, 0, 100).astype(np.uint8).tolist(),
    }
    try:
        projects.save_peaks(path, result, stream)
    except OSError:
        log_error()
    return result


TRACK_COLORS = ["#2b7de9", "#f47b20", "#26a547", "#ff5c9d", "#8b5cf6", "#f2b705", "#12a9a0", "#e5383b"]


def track_key(t):
    return (t.get("path") or "", int(t.get("stream") or 0))


def probe_audio(path):
    return tracks.audio_info(render.find_ffprobe(find_ffmpeg()), path)


def project_tracks(video):
    """時間軸上的音軌：影片裡的每條聲軌，加上之前拖進來的聲音檔（帶著上次的名稱、顏色和位置）。"""
    info = probe_audio(video)
    saved = {track_key(t): t for t in projects.load_tracks(video)}
    speakers = {track_key(s): s for s in projects.load_speakers(video, [])}  # 舊版本做過的多人分軌
    out = []
    for s in info["streams"][:tracks.MAX_TRACKS]:
        t = {"name": s["title"] or (f"音軌 {s['index'] + 1}" if len(info["streams"]) > 1 else "影片聲音"),
             "color": TRACK_COLORS[s["index"] % len(TRACK_COLORS)]}
        for old in (speakers.get(("", s["index"])), saved.get(("", s["index"]))):
            if old:
                t.update({k: old[k] for k in ("name", "color", "rec", "mute", "hide", "kind") if k in old})
        # native：影片播放時瀏覽器本來就會播第一條，不用另外處理
        t.update(path="", stream=s["index"], offset=0.0, duration=info["duration"], exists=True,
                 native=s["index"] == 0 and s["codec"] in tracks.VIDEO_AUDIO)
        out.append(t)
    for (path, _), t in saved.items():
        if path:
            ok = Path(path).is_file()
            if ok and Path(path).suffix.lower() in tracks.NO_INDEX:  # 1.3.14 以前存的長度是猜的
                t = {**t, "duration": probe_audio(path)["duration"] or t.get("duration", 0.0)}
            out.append({**t, "exists": ok, "native": False})
    if not saved:  # 1.2 版的多人分軌用過另外的音訊檔：也放上時間軸
        for (path, stream), s in speakers.items():
            if path:
                ok = Path(path).is_file()
                out.append({**s, "stream": stream, "exists": ok, "native": False,
                            "duration": probe_audio(path)["duration"] if ok else 0.0})
    order = {k: i for i, k in enumerate(saved)}  # 使用者排的順序；沒排過的放後面
    out.sort(key=lambda t: order.get(track_key(t), len(order)))
    return {"tracks": out, "duration": info["duration"]}


def clean_tracks(items):
    out = []
    for i, (t, raw) in enumerate(zip(clean_speakers(items), items or [])):
        kind = raw.get("kind")
        out.append({**t, "stream": t["stream"] or 0, "mute": bool(raw.get("mute")), "hide": bool(raw.get("hide")),
                    "duration": float(raw.get("duration") or 0),
                    **({"rec": bool(raw["rec"])} if raw.get("rec") is not None else {}),
                    **({"kind": kind} if kind in ("speech", "quiet", "other", "mix") else {})})
    return out


# ---------------- 語音辨識工作 ----------------
MODEL, SOUND, LISTEN, SPLIT, ALIGN = range(5)  # 做到哪一步：準備模型、讀取聲音、辨識聲音、智慧斷句、對齊剪接點（進度視窗只列前四個）


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.models = {}
        self.getting = threading.Lock()  # 正在下載或載入模型
        self.engine = None
        self.thread = None
        self.reset()

    def reset(self):
        self.status = "idle"  # idle / loading / running / done / stopped / error
        self.message = ""  # 失敗的原因
        self.progress = 0.0  # 全部做了多少
        self.spent = [0.0] * 4  # 準備模型、讀取聲音、辨識聲音、智慧斷句各花了幾秒（下載模型不算），完成時告訴使用者
        self._step, self._since = MODEL, time.monotonic()  # 正在做哪個步驟、時間算到哪裡了
        self.part = None  # 這個步驟做了多少（0～1），不知道就是 None
        self.heard = 0.0  # 聽到第幾秒
        self.split, self.rest = [], ""  # 智慧斷句：已經切好的每一句、接下來還沒切的字（進度視窗的動畫）
        self.lines = []
        self.rev = 0  # 字幕整批換掉（智慧斷句）就加一，介面要從頭重新拿
        self.note = ""  # 完成後要告訴使用者的事
        self.spare = False  # 影片旁邊存不進去，字幕存在備用位置
        self.who = ""  # 多人分軌：正在辨識誰
        self.turn = 0  # 多人分軌：這次要辨識的人裡，正在辨識第幾個（從 0 開始）
        self.device = ""
        self.looks = {}  # 字幕的樣子：語助詞要不要自己一句、英文要不要大寫
        self.once = False  # 重複的話（這裡 這裡 這裡）要不要合成一條
        self.simple = False  # 字幕要不要寫成簡體字
        self.download = None  # 正在下載模型的話，是它的進度（download.Meter）
        self.cuts = None  # 影片的剪接點（premiere.find 的結果），辨識的同時在背景找
        self.stop = threading.Event()

    @property
    def step(self):
        return self._step

    @step.setter
    def step(self, step):
        self._count()
        self._step = step

    def _count(self):
        """把到現在為止的時間，記在正在做的步驟上。等剪接點的時間算在智慧斷句裡，和進度視窗一樣。"""
        now = time.monotonic()
        self.spent[min(self._step, SPLIT)] += now - self._since
        self._since = now

    def _done(self):
        self._count()
        self.status, self.progress = "done", 1.0

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, path, model_name, taiwan, max_chars, vocab, speakers=None, only=None, keep=None, looks=None, cuts=True, once=False,
              simple=False):
        self.reset()
        self.looks, self.once, self.simple = looks or {}, once, simple
        if cuts:
            self._find_cuts(path)
        self.status = "loading"
        only = list(range(len(speakers or []))) if only is None else only  # 沒指定就全部辨識
        self.thread = threading.Thread(
            target=self._run, args=(path, model_name, taiwan, max_chars, vocab, speakers or [], only, keep or []), daemon=True)
        self.thread.start()

    def _wait(self, work, *args):
        """
        在背景做一件中途停不下來的事（例如載入模型），做好了回傳結果。
        按了停止就不等它，馬上丟出 InterruptedError；它會自己在背景收尾，不影響下一次。
        """
        result = queue.Queue()

        def run():
            try:
                result.put((work(*args), None))
            except BaseException as e:  # noqa: BLE001  交給等的那一邊處理
                result.put((None, e))

        threading.Thread(target=run, daemon=True).start()
        while True:
            try:
                value, error = result.get(timeout=0.1)
            except queue.Empty:
                if self.stop.is_set():
                    raise InterruptedError from None
                continue
            if error:
                raise error
            return value

    def _find_cuts(self, path):
        found, stop = {}, self.stop

        def work():
            try:
                found.update(premiere.find(find_ffmpeg(), path, stop.is_set))
            except Exception:  # noqa: BLE001  找不到剪接點，字幕還是要做完
                log_error()

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.cuts = thread, found

    def shown(self, lines):
        """字幕最後的樣子。self.lines 一直是繁體：詞庫、重複的話都要用繁體比對，要存檔或顯示的時候才換成簡體。"""
        return zh.simple_lines(lines) if self.simple else lines

    def _merge_repeats(self):
        """使用者選了「合成一條」的話，重複的話只留一次。要在對齊剪接點之前做。"""
        if not self.once:
            return
        import repeats
        with self.lock:
            lines = repeats.merge(self.lines)
            if lines != self.lines:
                self.lines = lines
                self.rev += 1

    def _align_cuts(self):
        """字幕都好了：把頭尾對齊影片的剪接點。不是 Premiere 匯出、也沒選過剪輯專案的影片就什麼都不做。"""
        if self.cuts is None or self.stop.is_set():
            return
        thread, found = self.cuts
        if thread.is_alive():
            self.step, self.part = ALIGN, None
            thread.join()
        if self.stop.is_set():
            return
        if found.get("status") == "mismatch":
            self._add_note("影片裡的剪接紀錄和畫面對不起來，所以沒有對齊剪接點")
        elif found.get("cuts"):
            with self.lock:
                before = [(x["start"], x["end"]) for x in self.lines]
                lines = premiere.align(self.lines, found["cuts"])
                if [(x["start"], x["end"]) for x in lines] != before:
                    self.lines = lines
                    self.rev += 1
                    self._add_note("已對齊影片的剪接點")

    def _add_note(self, text):
        self.note = f"{self.note}。{text}" if self.note else text

    def _lines_from(self, model, audio, taiwan, max_chars, vocab, spk=None, part=0, parts=1, on_line=None):
        """辨識一條聲音，字幕放進 self.lines；spk 是第幾個說話者。part、parts：進度條用。"""
        tag, stop = {} if spk is None else {"spk": spk}, self.stop

        def report(stage, f, share):
            if stage == "讀取聲音":
                self.part = max(self.part or 0.0, share)
                return
            self.step, self.part, self.progress = SPLIT if stage == "智慧斷句中" else LISTEN, share, (part + f) / parts
            if self.step == LISTEN:
                self.heard = share * seconds

        def on_cut(lines, rest):
            with self.lock:
                self.split, self.rest = self.split + lines, rest

        whole = not hasattr(audio, "dtype")  # 分軌的話，聲音已經先讀好了
        self.step, self.part, self.heard, self.split, self.rest = SOUND, 0.0 if whole else self.engine.READ, 0.0, [], ""
        try:
            seconds, gen = self._wait(lambda: self.engine.transcribe_lines(
                model, audio, taiwan, max_chars, vocab, report=report, should_stop=stop.is_set, on_cut=on_cut, **self.looks))
        except InterruptedError:
            return
        self.status, self.step, self.part = "running", LISTEN, 0.0
        for line in gen:
            if self.stop.is_set():
                gen.close()
                break
            with self.lock:
                if "problem" in line:
                    LOG_FILE.write_text("智慧斷句：" + line["problem"], encoding="utf-8")
                    self.note = "智慧斷句沒有成功，這次用原本的斷句方式"
                elif "replace" in line:  # 只換掉這個人的
                    self.lines = ([x for x in self.lines if spk is not None and x.get("spk") != spk]
                                  + [{**x, **tag} for x in line["replace"]])
                    self.rev += 1
                else:
                    self.lines.append({**line, **tag})
                    if on_line:
                        on_line()
        self.progress = (part + 1) / parts if not self.stop.is_set() else self.progress

    def _save_srt(self, path, lines):
        try:
            self.spare = projects.save_srt(path, lines)
        except OSError as e:
            raise RuntimeError("字幕存不起來：" + save_problem(e)) from e

    def _save_part(self, path):
        """辨識到一半先存一次，當掉才不會全部不見。存不進去沒關係，做完會再存。"""
        try:
            projects.save_srt(path, self.shown(self.lines), retry=False)
        except OSError:
            log_error()

    def _run_tracks(self, path, model, taiwan, max_chars, vocab, speakers, only, keep):
        """
        每條音軌各自辨識，再依時間合在一起。每句的 spk 是 speakers 裡的第幾個。
        only：這次要辨識哪幾個；keep：其他人原本的字幕，要保留。
        """
        n = len(only)

        def save():
            # 不能直接改 self.lines 的順序：介面是照「收到第幾句」來拿的，順序一變就會重複或漏掉
            lines = sorted(keep + self.shown(self.lines), key=lambda x: x["start"])
            self._save_srt(path, lines)
            projects.save_speakers(path, speakers, lines)
            projects.save_fixed(path, lines)
            projects.save_styles(path, lines)

        # 後面的人先在背景讀好、找出哪裡有人講話（只用 CPU），輪到的時候就不用等
        files = [speakers[k]["path"] or path for k in only]
        lengths = [probe_audio(f)["duration"] for f in files]
        ahead = tracks.at_once(max(lengths, default=0), n)
        seen, ready, stop = [0.0] * n, {}, self.stop

        def read(i):
            if stop.is_set():
                raise InterruptedError
            sp = speakers[only[i]]
            audio = tracks.decode(find_ffmpeg(), files[i], sp["stream"], sp["offset"], seconds=lengths[i],
                                  report=lambda f: seen.__setitem__(i, f), stop=stop.is_set)
            if not stop.is_set():
                self.engine.listen(audio)
            return audio

        pool = ThreadPoolExecutor(ahead)
        try:
            self._each_track(path, model, taiwan, max_chars, vocab, speakers, only, lambda i: (
                [ready.setdefault(j, pool.submit(read, j)) for j in range(i, min(n, i + ahead)) if j not in ready],
                ready.pop(i))[1], seen)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            ready.clear()
        self._merge_repeats()
        self._align_cuts()
        if self._worth_saving():
            with self.lock:
                save()

    def _each_track(self, path, model, taiwan, max_chars, vocab, speakers, only, fetch, seen):
        """一個人一個人辨識。fetch(第幾個)：這個人的聲音（Future）。seen：每個人讀到哪裡（0～1）。"""
        n = len(only)
        for i, k in enumerate(only):
            sp = speakers[k]
            self.who, self.turn = sp["name"], i
            self.status, self.step, self.part, self.heard = "loading", SOUND, 0.0, 0.0

            try:
                sound = fetch(i)
                while not sound.done():
                    if self.stop.wait(0.1):
                        raise InterruptedError
                    self.part = max(self.part or 0.0, seen[i] * self.engine.READ)
                audio = sound.result()
                del sound
            except InterruptedError:
                break
            except RuntimeError as e:
                raise RuntimeError(f"{sp['name']}：{e}") from e
            self._lines_from(model, audio, taiwan, max_chars, vocab, k, i, n)
            del audio
            if self.stop.is_set():
                break

    def _worth_saving(self):
        """還沒辨識出任何字幕就按了停止的話，不能存：原本的字幕會被清空。"""
        return bool(self.lines) or not self.stop.is_set()

    def _load_engine(self):
        import make_srt
        self.engine = make_srt

    def _get_models(self, name, stop):
        """準備好辨識和斷句的模型，第一次使用會先下載。回傳辨識模型。stop：這一次的停止按鈕。"""
        with self.getting:  # 上次按了停止的話，可能還在背景載入：等它好了直接用，不要同時載入兩份
            return self._prepare(name, stop)

    def _prepare(self, name, stop):
        def check():
            if stop.is_set():
                raise InterruptedError

        check()
        need = name not in self.models and not self.engine.model_folder(name)
        left = self.engine.smart_break_left()
        both = bool(need and left)
        if need:
            self._download(0, lambda bar: self.engine.download_model(name, bar, stop.is_set), stop, 1, 1 + both)
            check()
        if name not in self.models:
            self.models[name] = self.engine.load_model(name)
            check()
        elif not self.models[name][0].model.model_is_loaded:  # 上次智慧斷句時，把顯示卡的記憶體讓出來了
            self.models[name][0].model.load_model()
            check()
        if left:
            self._download(left, self.engine.download_smart_break, stop, 1 + both, 1 + both)
            check()
        return self.models[name]

    def _download(self, total, work, stop, nth, of):
        began = time.monotonic()
        self.download = download.Meter(total, nth, of, should_stop=stop.is_set)
        try:
            with download.stoppable(stop):
                work(self.download.bar())
        finally:
            self.download = None
            if not stop.is_set():  # 第一次才要下載，不算在辨識的時間裡
                self.spent[MODEL] -= time.monotonic() - began

    def _run(self, path, model_name, taiwan, max_chars, vocab, speakers, only, keep):
        try:
            if self.engine is None:
                self._wait(self._load_engine)
            model, self.device = self._wait(self._get_models, model_name, self.stop)
            if speakers:
                self._run_tracks(path, model, taiwan, max_chars, vocab, speakers, only, keep)
                if self.stop.is_set():
                    self.status = "stopped"
                else:
                    self._done()
                return
            self._lines_from(model, path, taiwan, max_chars, vocab,
                             on_line=lambda: len(self.lines) % 20 or self._save_part(path))
            self._merge_repeats()
            self._align_cuts()
            if self._worth_saving():
                with self.lock:
                    lines = self.shown(self.lines)
                    self._save_srt(path, lines)
                    projects.save_speakers(path, [], lines)
                    projects.save_fixed(path, lines)
                    projects.save_styles(path, lines)
            if self.stop.is_set():
                self.status = "stopped"
            else:
                self._done()
        except InterruptedError:  # 還在準備模型就按了停止
            self.status = "stopped"
        except Exception as e:  # noqa: BLE001
            log_error()
            self.status = "error"
            self.message = str(e) or type(e).__name__


JOB = Job()
RENDER = render.Render(DATA_DIR / ".cache")  # 輸出有樣式的字幕影片
CUTTER = cutter.Cutter()  # 分割字幕時，聽聲音決定切在哪裡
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


def split_spots(d):
    """一句字幕可以切的地方：{"spots": [[第幾個字, 前一個詞講完的時間, 下一個詞開始的時間], ...]}。"""
    path, stream, offset = str(d.get("audio") or d["path"]), int(d.get("stream") or 0), float(d.get("offset") or 0)

    def load(a, b):
        return tracks.decode_part(find_ffmpeg(), path, stream, a - offset, b - offset)

    def side(x):
        return x and (str(x["text"]), float(x["start"]), float(x["end"]))

    return {"spots": CUTTER.spots((path, os.path.getmtime(path), stream, offset), load, float(d["start"]), float(d["end"]),
                                  str(d["text"]), side(d.get("before")), side(d.get("after")), MODEL_DIR)}


def align_cuts(d):
    """把字幕對齊影片的剪接點：{"status", "lines", "changed" 挪了幾句}。只算好交給介面，不會存檔。"""
    lines = [{**x, "start": float(x["start"]), "end": float(x["end"]), "text": str(x["text"])} for x in d["lines"]]
    got = premiere.find(find_ffmpeg(), d["path"])
    out = premiere.align(lines, got["cuts"])
    times = {(x["start"], x["end"], x["text"]) for x in lines}
    return {**got, "lines": out, "changed": sum((x["start"], x["end"], x["text"]) not in times for x in out)}


def merge_repeats(d):
    """重複的話合成一條：{"lines", "changed" 動到幾條, "example" [原本的, 變成的]}。只算好交給介面，不會存檔。"""
    import repeats
    lines = [{**x, "start": float(x["start"]), "end": float(x["end"]), "text": str(x["text"])} for x in d["lines"]]
    out = repeats.merge(lines)
    new = {(x.get("spk"), x["start"]): x["text"] for x in out}
    was = [(x["text"], new.get((x.get("spk"), x["start"]))) for x in lines]  # None：併進前一條了
    example = next(([a, b] for a, b in was if b is not None and a != b), None)
    return {"lines": out, "changed": sum(a != b for a, b in was), "example": example}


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
                if q.get("play"):  # 專案的主檔
                    path = tracks.player_file(find_ffmpeg(), render.find_ffprobe(find_ffmpeg()), path, projects.CACHE_DIR)
                return self._send_file(path)
            if url.path == "/api/peaks":
                return self._json(compute_peaks(path, int(q.get("stream", ["0"])[0])))
            if url.path == "/api/tracks":
                return self._json(project_tracks(path))
            if url.path == "/api/fps":  # 每秒幾格：一格一格看的時候用。只有聲音的檔案就當成 30
                try:
                    return self._json({"fps": render.probe(render.find_ffprobe(find_ffmpeg()), path)["fps_value"]})
                except (RuntimeError, ValueError, KeyError):
                    return self._json({"fps": 30})
            if url.path == "/api/track_audio":
                return self._json({"file": tracks.playable(
                    find_ffmpeg(), render.find_ffprobe(find_ffmpeg()), path, int(q.get("stream", ["0"])[0]),
                    projects.CACHE_DIR, force=bool(q.get("force")))})
            if url.path == "/api/srt":
                srt, spare = projects.find_srt(path)
                if srt:
                    lines = parse_srt(read_text(srt))
                    projects.load_fixed(path, lines)
                    projects.load_styles(path, lines)
                    return self._json({"speakers": projects.load_speakers(path, lines),
                                       "lines": lines, "file": str(srt), "spare": spare})
                return self._json({"lines": [], "speakers": [], "file": None})
            if url.path == "/api/read_srt":  # 匯入別的字幕檔（只讀，不會改到那個檔案）
                if not path.lower().endswith(".srt"):
                    return self._error("只能匯入 .srt 檔")
                if not Path(path).is_file():
                    return self._error("找不到檔案", 404)
                return self._json({"lines": import_srt(path)})
            if url.path == "/api/track_kinds":
                n = min(len(probe_audio(path)["streams"]), tracks.MAX_TRACKS)
                return self._json({"kinds": tracks.analyze(find_ffmpeg(), path, range(n))})
            if url.path == "/api/cuts":  # 影片的剪接點，畫在時間軸上（第一次要看畫面，最多大約 20 秒）
                return self._json(premiere.find(find_ffmpeg(), path))
            if url.path == "/api/audio_info":
                return self._json(probe_audio(path))
            if url.path == "/api/script":
                return self._json({"text": projects.load_script(path)})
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
                import mcwords
                lex = lexicon.load()
                return self._json({
                    "lexicon": lex, "simple": [[zh.simple(w) for w in p] for p in lex["fixes"]],
                    "presets": {p: lexicon.preset_words(p) for p in lexicon.preset_names()},
                    "minecraft": mcwords.names(),
                    "hotwords": lexicon.hotwords(lexicon.all_words(lex)),
                })
            if url.path == "/api/job":
                since, getting = int(q.get("since", ["0"])[0]), JOB.download
                with JOB.lock:
                    say = (lambda texts: [zh.simple(t) for t in texts]) if JOB.simple else list
                    if int(q.get("rev", ["0"])[0]) != JOB.rev:  # 字幕整批換過了，全部重新給
                        since = 0
                    return self._json({
                        "rev": JOB.rev, "note": JOB.note, "spare": JOB.spare, "spent": JOB.spent,
                        "status": JOB.status, "message": JOB.message, "log": str(LOG_FILE),
                        "step": JOB.step, "part": JOB.part, "heard": JOB.heard,
                        "download": getting.state() if getting else None,  # 正在下載模型的話，下載了多少
                        "progress": JOB.progress, "device": JOB.device, "who": JOB.who, "turn": JOB.turn,
                        "split": say(JOB.split[int(q.get("cut", ["0"])[0]):]) if JOB.step == SPLIT else [], "rest": say([JOB.rest])[0],
                        "total": len(JOB.lines), "lines": JOB.shown(JOB.lines[since:]),
                    })
            if url.path == "/api/render/status":
                return self._json(RENDER.state())
            if url.path == "/api/prstyle":  # Premiere 匯出的文字樣式（只讀）
                try:
                    return self._json({"styles": prstyle.read(path)})
                except ValueError as e:
                    return self._error(str(e))
            if url.path == "/api/fonts":
                return self._json({"fonts": render.installed_fonts(), "pc": pcfonts.scan(),
                                   "also": pcfonts.find(q.get("also", [""])[0].split("|")), **capfonts.state(),
                                   "names": json.loads((WEB_DIR / "fontnames.json").read_text(encoding="utf-8"))})
            if url.path == "/api/font":
                p = capfonts.path(q.get("id", [""])[0])
                return self._send_file(p) if p else self._error("找不到字型", 404)
            if url.path == "/api/font/status":
                return self._json(capfonts.state())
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
                only = [int(i) for i in data.get("only") or range(len(speakers))]
                if any(not 0 <= i < len(speakers) for i in only):
                    return self._error("音軌設定不對")
                keep = [{"start": float(x["start"]), "end": float(x["end"]), "text": str(x["text"]),
                         "spk": int(x.get("spk") or 0), "fixed": projects.clean_fixed(x.get("fixed")),
                         "st": projects.clean_style(x.get("st"))}
                        for x in data.get("keep") or []]
                for s in (speakers[i] for i in only):
                    if s["path"] and not Path(s["path"]).is_file():
                        return self._error(f"找不到 {s['name']} 的音訊檔")
                JOB.start(path, model, bool(data.get("taiwan")),
                          max(6, min(40, int(data.get("max_chars", 16)))),
                          str(data.get("vocab", ""))[:2000], speakers, only, keep,
                          {"split": "solo" if data.get("split") == "solo" else "flow", "upper": data.get("upper") if data.get("upper") in ("all", "first", "none") else "all",
                           "script": str(data.get("script") or "")[:MAX_SCRIPT]},
                          bool(data.get("cuts", True)), data.get("repeat") == "once", bool(data.get("simple")))
                return self._json({"ok": True})
            if url.path == "/api/split/warm":  # 打開有字幕的影片時先準備，第一次分割就不用等
                threading.Thread(target=CUTTER.warm, args=(MODEL_DIR,), daemon=True).start()
                return self._json({"ok": True})
            if url.path == "/api/cuts/pick":  # 使用者自己選這支影片的剪輯專案
                if not Path(data["project"]).is_file():
                    return self._error("找不到專案檔")
                return self._json(premiere.pick(find_ffmpeg(), data["path"], str(data["project"]),
                                                data.get("sequence"), data.get("file")))
            if url.path == "/api/align":
                return self._json(align_cuts(data))
            if url.path == "/api/split":
                return self._json(split_spots(data))
            if url.path == "/api/font/download":
                capfonts.download(str(data.get("id", "")))
                return self._json({"ok": True})
            if url.path == "/api/tracks":
                projects.save_tracks(data["path"], clean_tracks(data["tracks"]))
                return self._json({"ok": True})
            if url.path == "/api/script":
                projects.save_script(data["path"], str(data["text"])[:MAX_SCRIPT])
                return self._json({"ok": True})
            if url.path == "/api/lexicon":
                import lexicon
                if data.get("learned"):  # 從簡體字幕裡記下來的：詞庫裡一律放繁體，辨識時才對得上
                    data["fixes"] = [*data.get("fixes", []), [zh.traditional(str(w)) for w in data.pop("learned")]]
                lex = lexicon.save(data)
                return self._json({"ok": True, "lexicon": lex, "simple": [[zh.simple(w) for w in p] for p in lex["fixes"]],
                                   "hotwords": lexicon.hotwords(lexicon.all_words(lex))})
            if url.path == "/api/projects/open":
                if not Path(data["path"]).is_file():
                    return self._error("找不到影片檔")
                return self._json({"project": projects.open_project(data["path"])})
            if url.path == "/api/projects/update":
                return self._json({"project": projects.update(data["id"], data)})
            if url.path == "/api/projects/remove":
                return self._json({"ok": True, "left": cleanup.remove(data["id"])})
            if url.path == "/api/projects/relocate":
                if not Path(data["path"]).is_file():
                    return self._error("找不到影片檔")
                return self._json({"project": projects.relocate(data["id"], data["path"])})
            if url.path == "/api/open_folder":
                p = Path(data["path"])
                if p.exists():
                    subprocess.Popen(f'explorer /select,"{p}"', creationflags=NO_WINDOW)  # 檔名有逗號也要有引號才不會開錯
                return self._json({"ok": True})
            if url.path == "/api/repeats":
                return self._json(merge_repeats(data))
            if url.path == "/api/suggest_fix":
                import lexicon
                return self._json({"fix": lexicon.suggest_fix(str(data["old"]), str(data["new"]))})
            if url.path == "/api/show":
                show_window(data.get("open"))
                return self._json({"ok": True})
            if url.path == "/api/closing":  # 介面正在存檔；ask：要先問使用者，不要關；ok：都好了，可以關
                CLOSING.alive.set()
                if data.get("ask"):
                    CLOSING.answer.set()
                if data.get("ok"):
                    threading.Thread(target=CLOSING.close, daemon=True).start()
                return self._json({"ok": True})
            if url.path == "/api/stop":
                JOB.stop.set()
                return self._json({"ok": True})
            if url.path == "/api/render/begin":
                return self._json(RENDER.begin(find_ffmpeg(), data["path"], data["mode"], data["out"],
                                               data.get("audio")))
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
                save_window()  # 這樣結束不會經過關視窗的步驟
                updater.restart()
                threading.Timer(0.5, lambda: os._exit(0)).start()
                return self._json({"ok": True})
            if url.path == "/api/save":
                path = data["path"]
                if not path.lower().endswith(".srt"):
                    return self._error("只能存成 .srt 檔")
                spare = False
                try:
                    if data.get("video"):  # 專案本身的字幕（不是另外匯出的）
                        spare = projects.save_srt(data["video"], data["lines"], bool(data.get("retry")))
                    else:
                        write_srt(path, data["lines"])
                except OSError as e:
                    log_error()
                    return self._error(save_problem(e), 500)
                if data.get("video"):  # 也記下每句是誰講的
                    projects.save_speakers(data["video"], clean_speakers(data.get("speakers")), data["lines"])
                    projects.save_fixed(data["video"], data["lines"])
                    projects.save_styles(data["video"], data["lines"])
                return self._json({"ok": True, "file": path, "spare": spare})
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
                try:
                    for f, lines in files:
                        write_srt(f, lines)
                except OSError as e:
                    log_error()
                    return self._error(save_problem(e), 500)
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

# 括號前面的說明只能用文字和空格，有標點符號的話 pywebview 會出錯，視窗打不開
AUDIO_FILTER = ("聲音檔 (*.wav;*.mp3;*.m4a;*.aac;*.flac;*.ogg;*.opus;*.wma;*.aif;*.aiff)",
                "影片裡的聲音 (*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.flv)", "所有檔案 (*.*)")


class Api:
    def open_file(self):
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, file_types=MEDIA_FILTER)
        return result[0] if result else None

    def open_srt(self, directory=""):
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, directory=directory or "",
                                           file_types=("SRT 字幕 (*.srt)",))
        return result[0] if result else None

    def open_project(self, directory=""):
        """選這支影片的剪輯專案（Premiere 或威力導演）。"""
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, directory=directory or "",
                                           file_types=("剪輯專案 (*.prproj;*.pds)",))
        return result[0] if result else None

    def open_prstyle(self):
        """選一個或多個 Premiere 匯出的文字樣式。"""
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                           file_types=("Premiere 文字樣式 (*.prtextstyle)",))
        return list(result) if result else []

    def open_audio(self):
        """選一個或多個聲音檔，加到時間軸變成新的音軌。"""
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=AUDIO_FILTER)
        return list(result) if result else []

    def open_script(self):
        """選一個逐字稿（文字檔或 SRT 字幕檔），回傳裡面的文字。"""
        result = WINDOW.create_file_dialog(webview.FileDialog.OPEN, file_types=("逐字稿 (*.txt;*.srt)",))
        return self.read_script(result[0]) if result else None

    def read_script(self, path):
        p, kind = Path(path), Path(path).suffix.lower()
        if kind not in (".txt", ".srt") or not p.is_file() or p.stat().st_size >= 4e6:
            return None
        text = read_text(p)
        return text if kind == ".srt" else text[:MAX_SCRIPT]  # SRT 的編號和時間由網頁拿掉，剩下的字才算長度

    def open_discord(self):
        """用瀏覽器打開領身分組的頁面：在 Discord 按授權，就會加入群組並拿到「軟體使用者」。"""
        return webbrowser.open("https://round-truth-44whatusay.fauzh.workers.dev/")

    def dropped(self, names):
        """拖進視窗的檔案在電腦的哪裡。網頁只知道檔名，完整的位置在 pywebview 收到的清單裡。"""
        paths, _dnd_state["paths"] = _dnd_state["paths"], []
        return [path for name, path in paths if name in names]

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


def block_key_menu():
    """
    按到 Alt 時，Windows 會進入看不見的「選單模式」等你選左上角的系統選單（還原、最小化、關閉）：
    這段時間整個畫面會卡住，按空白還會跳出那個選單。這個軟體用不到，所以一進去就馬上取消。
    """
    try:
        import ctypes
        from System.Windows.Forms import Cursor
        form, user32 = WINDOW.native, ctypes.windll.user32
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]

        def on_menu(sender, e):
            mouse, alt = Cursor.Position, user32.GetAsyncKeyState(0x12) & 0x8000
            # 用滑鼠在標題列上點出來的選單，照樣可以用
            if alt or not form.Bounds.Contains(mouse) or form.PointToClient(mouse).Y >= 0:
                user32.PostMessageW(form.Handle.ToInt64(), 0x001F, 0, 0)  # WM_CANCELMODE

        form.MenuStart += on_menu
    except Exception:  # noqa: BLE001
        log_error()


def restore_window():
    """擺成上次關掉時的大小和位置。"""
    try:
        winpos.restore(WINDOW.native)
    except Exception:  # noqa: BLE001
        log_error()


def save_window():
    try:
        winpos.save()
    except Exception:  # noqa: BLE001  記不起來也要能關掉
        log_error()


def preload():
    """先在背景載入斷詞字典，第一次改字時就不用等。"""
    try:
        import lexicon
        import mcwords
        import segmenter
        segmenter.jieba.initialize()
        lex = lexicon.load()
        segmenter.add_words(lexicon.all_words(lex))
        if "minecraft" in lex["presets"]:
            segmenter.add_words(mcwords.long_names())
    except Exception:  # noqa: BLE001
        log_error()


class Server(ThreadingHTTPServer):
    # 預設在 Windows 上兩個程式可以占用同一個連接埠，第二個視窗會連到第一個的伺服器，什麼都做不了
    allow_reuse_address = False


def start_server(port=0):
    """port=0 是隨便挑一個（測試用）；正式執行用固定的 PORT，被占用了才隨便挑。"""
    threading.Thread(target=preload, daemon=True).start()
    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError:
        server = Server(("127.0.0.1", 0), Handler)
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


# ---------------- 只開一個視窗 ----------------
OPENED = DATA_DIR / "opened.json"  # 開著的視窗：{"pid", "port", "token"}，關掉時刪掉


def first_window():
    """是不是只有這個程式開著。用 Windows 的具名鎖：程式一啟動就有，結束或當掉都會自動放開。"""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype, k32.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    name = "SubtitleTool-" + hashlib.md5(str(DATA_DIR).lower().encode("utf-8")).hexdigest()
    h = k32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return True
    k32.CloseHandle(h)
    return False


def call_opened(file=None):
    """已經開著的話，把那個視窗叫到前面（file：順便開這支影片），回傳 True。"""
    import ctypes
    end = time.monotonic() + 10
    while not first_window() and time.monotonic() < end:  # 第一個可能還在啟動（連點了兩下捷徑），或是剛好正在關
        if _call_opened(file, ctypes.windll.user32):
            return True
        time.sleep(0.2)
    return False


def _call_opened(file, user32):
    try:
        d = json.loads(OPENED.read_text(encoding="utf-8"))
        user32.AllowSetForegroundWindow(int(d["pid"]))
        req = urllib.request.Request(f"http://127.0.0.1:{int(d['port'])}/api/show", json.dumps({"open": file}).encode("utf-8"),
                                     {"X-Token": str(d["token"]), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status == 200
    except (OSError, ValueError, KeyError, TypeError):
        return False


def show_window(file=None):
    """另外又開了一次軟體：把這個視窗叫到前面。"""
    import ctypes
    while WINDOW is None:
        time.sleep(0.05)
    WINDOW.events.shown.wait(6)
    user32, hwnd = ctypes.windll.user32, ctypes.c_void_p(WINDOW.native.Handle.ToInt64())
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    if file:
        def open_it():
            WINDOW.events.loaded.wait(10)
            WINDOW.evaluate_js(f"app.openPath({json.dumps(str(file))})")
        threading.Thread(target=open_it, daemon=True).start()


# ---------------- 關視窗 ----------------
class Closing:
    """
    按了關閉：先讓介面把改到一半的字、還沒存的字幕存好（正在辨識或輸出的話會先問），再真的關掉。
    介面當掉沒有回應的話，等幾秒就直接關。
    """
    def __init__(self):
        self.alive, self.answer, self.ready = threading.Event(), threading.Event(), False

    def __call__(self):  # 在視窗的執行緒上，不能等
        import ctypes
        save_window()
        shutdown = ctypes.windll.user32.GetSystemMetrics(0x2000)  # 電腦正在關機：不要擋
        if self.ready or shutdown or not WINDOW.events.loaded.is_set():  # 畫面還沒出來：沒有東西要存
            return True
        self.alive.clear()
        self.answer.clear()
        threading.Thread(target=self._ask, daemon=True).start()
        threading.Thread(target=self._wait, daemon=True).start()
        return False

    def _ask(self):
        try:
            if not WINDOW.evaluate_js("!!(window.app && app.leave && (app.leave(), true))"):
                self.close()
        except Exception:  # noqa: BLE001
            self.close()

    def _wait(self):
        if not self.alive.wait(4) or not self.answer.wait(20):  # 沒有回應，或存不完（例如網路磁碟斷線）
            self.close()

    def close(self):
        self.answer.set()
        self.ready = True
        WINDOW.destroy()


CLOSING = Closing()


def main():
    global WINDOW
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--after-update":
        wait_for_exit(args[1])
        args = args[2:]
    elif call_opened(str(Path(args[0]).resolve()) if args and Path(args[0]).is_file() else None):
        return
    port = start_server(PORT)
    try:
        OPENED.write_text(json.dumps({"pid": os.getpid(), "port": port, "token": TOKEN}), encoding="utf-8")
    except OSError:
        log_error()
    threading.Thread(target=cleanup.sweep, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?t={TOKEN}"
    if args and Path(args[0]).is_file():  # 把影片拖到捷徑上開啟
        url += "&open=" + urllib.parse.quote(str(Path(args[0]).resolve()))
    updater.use_new_name()
    if updater.just_updated():
        url += "&updated=1"
        updater.refresh_icon()
    WINDOW = webview.create_window(
        "你說啥？", url, js_api=Api(),
        width=1440, height=900, min_size=(1000, 680), background_color="#131416",
        maximized=True, text_select=True)  # 第一次打開放到最大；之後照上次的（restore_window）
    # 不用 pywebview 的拖曳事件：檔案每拖過一下，它就把整個畫面複製一份傳過來，字幕多的時候會卡死。
    # 改由網頁在放開時才把檔案傳過來（index.html 的 drop），這裡只告訴 pywebview 要收
    _dnd_state["num_listeners"] += 1
    WINDOW.events.before_show += block_key_menu
    WINDOW.events.before_show += restore_window
    WINDOW.events.closing += CLOSING
    try:  # 讓工作列顯示自己的圖示，而不是 Python 的
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SubtitleTool.App")
    except Exception:
        pass
    icon = APP_DIR / "icon.ico"
    webview.start(private_mode=False, storage_path=str(DATA_DIR / ".webdata"),
                  icon=str(icon) if icon.is_file() else None)
    try:
        OPENED.unlink(missing_ok=True)
    except OSError:
        pass
    RENDER.cancel()  # 關掉視窗時，也停掉還在輸出的 ffmpeg，等它把做到一半的檔案刪掉
    if RENDER.running():
        RENDER.thread.join(3)
    os._exit(0)  # 關掉視窗就結束（包含還在跑的辨識）


if __name__ == "__main__":
    main()
