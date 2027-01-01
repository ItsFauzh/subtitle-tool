"""音軌：影片裡內建的每條聲軌，加上使用者拖進來的聲音檔。

負責列出音軌、讓介面播得出來、判斷哪條有人講話，以及解成辨識用的聲音。
一條音軌由 path（空字串 = 影片本身）和 stream（檔案裡的第幾條聲軌）決定，offset 是它比影片晚幾秒開始。
"""

import ctypes
import functools
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

RATE = 16000      # 辨識模型用的取樣率
MAX_TRACKS = 16
AUDIO_CACHE_LIMIT = 3 * 1024 ** 3  # 播放用的暫存音訊最多留 3 GB，超過就刪最舊的
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
# 瀏覽器可以直接播、而且拖曳進度很準的格式；其他的要先轉檔
DIRECT = {".wav", ".flac", ".m4a", ".ogg", ".opus"}
# 檔案裡沒有時間表的格式：長度只能用猜的，播放時跳到後面也會偏掉（一小時的 mp3 差過 5 秒），所以一定要先轉檔再播
NO_INDEX = {".mp3", ".aac"}
VIDEO_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac"}  # 影片裡瀏覽器播得出來的聲音格式

_extract_locks = {}
_lock = threading.Lock()


def audio_info(ffprobe, path):
    """列出檔案裡的聲軌和總長度。"""
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_name,channels,start_time:stream_tags=title,handler_name:format=duration",
         "-of", "json", path],
        capture_output=True, creationflags=NO_WINDOW)
    info = json.loads(proc.stdout or b"{}")

    def num(v):
        try:
            return float(v or 0)
        except ValueError:
            return 0.0

    streams = []
    for i, s in enumerate(info.get("streams") or []):
        tags = s.get("tags") or {}
        title = tags.get("title") or tags.get("handler_name") or ""
        if re.search(r"handler|mainconcept|gpac|core media", title, re.I):  # 剪輯軟體自動填的，沒有意義
            title = ""
        streams.append({"index": i, "channels": int(s.get("channels") or 0), "title": title.strip()[:30],
                        "codec": s.get("codec_name") or "", "start": num(s.get("start_time"))})
    duration = num((info.get("format") or {}).get("duration"))
    if streams and Path(path).suffix.lower() in NO_INDEX:
        duration = count_length(Path(ffprobe).with_name(Path(ffprobe).name.replace("ffprobe", "ffmpeg")), path) or duration
    return {"duration": duration, "streams": streams}


def count_length(ffmpeg, path):
    """從頭數到尾才知道真正多長（不用解碼，很快）。數不出來是 0。"""
    try:
        st = os.stat(path)
    except OSError:
        return 0
    return _count_length(str(ffmpeg), str(path), st.st_size, st.st_mtime_ns)


@functools.lru_cache(64)
def _count_length(ffmpeg, path, size, mtime):  # size、mtime：檔案換過就重新數
    out = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-c", "copy", "-f", "null", "-progress", "-", "-"],
                         capture_output=True, creationflags=NO_WINDOW).stdout
    return max((int(x) for x in re.findall(rb"out_time_us=(\d+)", out)), default=0) / 1e6


def player_file(ffmpeg, ffprobe, path, cache_dir):
    """專案的主檔要給播放器哪個檔案：影片用原檔；跳到後面會偏掉的聲音檔，用轉好的。"""
    return playable(ffmpeg, ffprobe, path, 0, cache_dir) if Path(path).suffix.lower() in NO_INDEX else path


def cache_file(path, stream, cache_dir):
    st = os.stat(path)
    key = f"{os.path.normcase(str(Path(path).resolve()))}|{st.st_size}|{st.st_mtime_ns}|{stream}"
    return Path(cache_dir) / "audio" / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".m4a")


def playable(ffmpeg, ffprobe, path, stream, cache_dir, force=False):
    """回傳瀏覽器可以播放的檔案：能直接播就用原檔，不行就把那條聲軌取出來放進暫存。"""
    src = Path(path)
    if src.suffix.lower() in DIRECT and stream == 0 and not force:
        return str(src)
    out = cache_file(src, stream, cache_dir)
    with _lock:
        lock = _extract_locks.setdefault(out.name, threading.Lock())
    with lock:
        if out.is_file():
            os.utime(out)  # 記下最近用過，清理時才不會先刪它
            return str(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        info = audio_info(ffprobe, path)["streams"]
        if stream >= len(info):
            raise RuntimeError("找不到這條聲軌")
        s = info[stream]
        convert = ["-af", "aresample=48000:async=1:first_pts=0", "-ac", "2", "-c:a", "aac", "-b:a", "192k"]
        # 已經是 AAC 或 MP3 就直接取出來，換成有時間表的 mp4（很快）；不是從 0 秒開始的要重新對齊，所以得轉檔
        copy = s["codec"] in ("aac", "mp3") and abs(s["start"]) < 0.03 and src.suffix.lower() != ".aac"
        tmp = out.with_suffix(".tmp.m4a")
        for args in ([["-c:a", "copy"]] if copy else []) + [convert]:
            proc = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-vn", "-sn", "-dn",
                                   "-map", f"0:a:{stream}", *args, "-f", "mp4", "-movflags", "+faststart", str(tmp)],
                                  capture_output=True, creationflags=NO_WINDOW)
            if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                os.replace(tmp, out)
                _prune(out.parent, out)
                return str(out)
        tmp.unlink(missing_ok=True)
        raise RuntimeError("讀不到聲音：" + proc.stderr.decode(errors="ignore").strip()[-200:])


def _prune(folder, keep):
    files = sorted((f for f in folder.glob("*.m4a") if not f.name.endswith(".tmp.m4a")),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    total = 0
    for f in files:
        total += f.stat().st_size
        if total > AUDIO_CACHE_LIMIT and f != keep:
            try:
                f.unlink()
            except OSError:  # 正在播放
                pass


def analyze(ffmpeg, path, streams):
    """
    聽過指定的聲軌，判斷每條是什麼：
    speech = 有人講話、quiet = 完全沒聲音、other = 有聲音但沒人講話（遊戲聲、音樂）、mix = 其他聲軌混在一起的
    """
    from faster_whisper.vad import get_speech_timestamps

    def listen(i):
        audio = decode(ffmpeg, path, i)
        step = RATE // 10
        n = audio.size // step
        env = np.sqrt((audio[:n * step].reshape(n, step) ** 2).mean(axis=1)) if n else np.zeros(1)
        if float(np.abs(audio).max()) < 0.002:
            return "quiet", env
        voiced = sum(s["end"] - s["start"] for s in get_speech_timestamps(audio))
        return ("speech" if voiced > max(audio.size * 0.01, RATE) else "other"), env

    with ThreadPoolExecutor(2) as ex:
        heard = list(ex.map(listen, streams))
    kinds = [k for k, _ in heard]
    if len(kinds) >= 3 and kinds[0] == "speech":  # 第一條的音量幾乎等於其他條加起來 → 它是混音
        n = min(e.size for _, e in heard)
        rest = np.sqrt(sum(e[:n] ** 2 for _, e in heard[1:]))
        first = heard[0][1][:n]
        if n > 10 and rest.std() > 0 and first.std() > 0 and np.corrcoef(first, rest)[0, 1] > 0.9:
            kinds[0] = "mix"
    return kinds


def free_memory():
    """電腦還剩多少記憶體（GB）。"""
    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    *((n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e"))]
    s = Status(size=ctypes.sizeof(Status))
    return s.free / 1024 ** 3 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else 0.0


def at_once(seconds, count):
    """幾條聲音可以同時讀：一小時的聲音約用 0.8 GB，另外留 3 GB 給辨識和其他程式。最多四條。"""
    try:
        room = int((free_memory() - 3) / max(0.1, 0.8 * seconds / 3600))
    except (AttributeError, OSError):
        room = 1
    return max(1, min(4, count, (os.cpu_count() or 2) // 2, room))


def decode_part(ffmpeg, path, stream, start, end, rate=RATE):
    """只讀一小段聲音（start～end 秒，從檔案開頭算起），長影片也很快。超出檔案的地方是靜音。"""
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{end - max(0.0, start):.3f}", "-i", path,
         "-vn", "-map", f"0:a:{int(stream or 0)}", "-af", f"aresample={rate}:async=1:first_pts=0",
         "-ac", "1", "-f", "s16le", "-"],
        capture_output=True, creationflags=NO_WINDOW)
    raw = np.frombuffer(proc.stdout[:len(proc.stdout) // 2 * 2], dtype=np.int16)
    if raw.size == 0:
        raise RuntimeError("讀不到聲音：" + proc.stderr.decode(errors="ignore").strip()[-200:])
    audio = np.concatenate([np.zeros(int(max(0.0, -start) * rate), np.float32), raw.astype(np.float32) / 32768.0])
    n = int(round((end - start) * rate))
    return np.pad(audio, (0, max(0, n - audio.size)))[:n]


def decode(ffmpeg, path, stream=0, offset=0.0, rate=RATE, seconds=0, report=None, stop=lambda: False):
    """
    把一條聲軌解成單聲道的聲音（-1～1），時間已經依 offset 對齊影片。
    seconds：檔案大約多長，知道的話會用 report(0～1) 回報讀到哪裡。stop()：使用者按了停止，會丟出 InterruptedError。
    """
    # first_pts=0：聲軌不是從 0 秒開始的話，前面補靜音，時間才會對
    out = bytearray()
    with tempfile.TemporaryFile() as err:  # 錯誤訊息另外放，兩邊一起等才不會卡住
        with subprocess.Popen(
                [ffmpeg, "-v", "error", "-i", path, "-vn", "-map", f"0:a:{int(stream or 0)}",
                 "-af", f"aresample={rate}:async=1:first_pts=0", "-ac", "1", "-f", "s16le", "-"],
                stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW) as proc:
            while chunk := proc.stdout.read(1 << 20):
                out += chunk
                if stop():
                    proc.kill()
                    raise InterruptedError
                if report and seconds > 0:
                    report(min(1.0, len(out) / 2 / rate / seconds))
        err.seek(0)
        problem = err.read().decode(errors="ignore").strip()[-200:]
    raw = np.frombuffer(out, dtype=np.int16, count=len(out) // 2)
    if raw.size == 0:
        raise RuntimeError("讀不到聲音：" + problem)
    audio = raw.astype(np.float32)
    audio /= 32768.0
    del raw, out  # 長影片的話有好幾百 MB，接下來用不到了
    n = int(round(offset * rate))
    if n > 0:
        audio = np.concatenate([np.zeros(n, dtype=np.float32), audio])
    elif n < 0:
        audio = audio[-n:]
        if audio.size == 0:
            raise RuntimeError("音軌被移到影片開始之前了，沒有聲音可以辨識")
    return audio
