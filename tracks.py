"""多人分軌：讀出每個人的聲軌，讓它們各自辨識。

聲軌可以是影片裡內建的其中一條，也可以是另外的音訊檔。
"""

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np

RATE = 16000      # 辨識模型用的取樣率
MAX_TRACKS = 8
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def audio_info(ffprobe, path):
    """列出檔案裡的聲軌和總長度：{"duration": 秒, "streams": [{"index", "channels", "title"}]}"""
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=channels:stream_tags=title,handler_name:format=duration",
         "-of", "json", path],
        capture_output=True, creationflags=NO_WINDOW)
    info = json.loads(proc.stdout or b"{}")
    streams = []
    for i, s in enumerate(info.get("streams") or []):
        tags = s.get("tags") or {}
        title = tags.get("title") or tags.get("handler_name") or ""
        if re.search(r"handler|mainconcept|gpac|core media", title, re.I):  # 剪輯軟體自動填的，沒有意義
            title = ""
        streams.append({"index": i, "channels": int(s.get("channels") or 0), "title": title.strip()[:40]})
    try:
        duration = float((info.get("format") or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    return {"duration": duration, "streams": streams}


def mix_args(n):
    """影片有好幾條聲軌時，把全部混在一起的 ffmpeg 參數（ffmpeg 預設只會讀其中一條）。"""
    if n < 2:
        return []
    return ["-filter_complex", "".join(f"[0:a:{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0[mix]",
            "-map", "[mix]"]


def analyze(ffmpeg, path, count):
    """
    聽過每條聲軌，回傳 [{"kind": ...}]：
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
        heard = list(ex.map(listen, range(count)))
    kinds = [k for k, _ in heard]
    if count >= 3 and kinds[0] == "speech":  # 第一條的音量幾乎等於其他條加起來 → 它是混音
        n = min(e.size for _, e in heard)
        rest = np.sqrt(sum(e[:n] ** 2 for _, e in heard[1:]))
        first = heard[0][1][:n]
        if n > 10 and rest.std() > 0 and first.std() > 0 and np.corrcoef(first, rest)[0, 1] > 0.9:
            kinds[0] = "mix"
    return [{"kind": k} for k in kinds]


def decode(ffmpeg, path, stream=None, offset=0.0, mix=0):
    """
    把一條聲軌解成 16 kHz 單聲道。stream：第幾條聲軌（None = 預設那條）。
    mix：影片有幾條聲軌要混在一起（一般模式用）。
    offset：這條聲軌比影片晚幾秒開始（負的 = 早開始）；回傳的時間已經對齊影片。
    """
    cmd = [ffmpeg, "-v", "error", "-i", path, "-vn"] + mix_args(mix)
    if stream is not None:
        cmd += ["-map", f"0:a:{int(stream)}"]
    # first_pts=0：聲軌不是從 0 秒開始的話，前面補靜音，時間才會對
    if mix < 2:
        cmd += ["-af", f"aresample={RATE}:async=1:first_pts=0"]
    cmd += ["-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"]
    proc = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
    raw = np.frombuffer(proc.stdout[:len(proc.stdout) // 2 * 2], dtype=np.int16)
    if raw.size == 0:
        raise RuntimeError("讀不到聲音：" + proc.stderr.decode(errors="ignore").strip()[-200:])
    audio = raw.astype(np.float32) / 32768.0
    n = int(round(offset * RATE))
    if n > 0:
        audio = np.concatenate([np.zeros(n, dtype=np.float32), audio])
    elif n < 0:
        audio = audio[-n:]
        if audio.size == 0:
            raise RuntimeError("時間調整超過了聲軌的長度")
    return audio
