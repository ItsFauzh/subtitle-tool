"""多人分軌：讀出每個人的聲軌，讓它們各自辨識。

聲軌可以是影片裡內建的其中一條，也可以是另外的音訊檔。
"""

import json
import os
import re
import subprocess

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


def decode(ffmpeg, path, stream=None, offset=0.0):
    """
    把一條聲軌解成 16 kHz 單聲道。stream：第幾條聲軌（None = 預設那條）。
    offset：這條聲軌比影片晚幾秒開始（負的 = 早開始）；回傳的時間已經對齊影片。
    """
    cmd = [ffmpeg, "-v", "error", "-i", path, "-vn"]
    if stream is not None:
        cmd += ["-map", f"0:a:{int(stream)}"]
    # first_pts=0：聲軌不是從 0 秒開始的話，前面補靜音，時間才會對
    cmd += ["-af", f"aresample={RATE}:async=1:first_pts=0", "-ac", "1", "-f", "s16le", "-"]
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
