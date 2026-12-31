"""
讓字幕對齊剪接點：畫面換掉的那一格，字幕也一起換。

Premiere 匯出的影片裡會帶著一份剪接紀錄（XMP）：每個片段放在時間軸的哪裡、用了素材的哪一段。
這份紀錄是匯出當下的，所以專案檔後來改過、搬走或刪掉都沒關係。
  find()   找出影片裡每個換畫面的時間
  align()  把離剪接點很近的字幕頭尾挪到剪接點上

紀錄裡沒寫一個片段是畫面還是聲音。前後的片段完全不同，一定是換畫面；
只換掉一部分的（疊了好幾層、只剪了聲音），就直接看那一格的畫面有沒有變。
"""

import hashlib
import json
import math
import os
import re
import struct
import subprocess
import threading
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import projects

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
MM = "{http://ns.adobe.com/xap/1.0/mm/}"
REF = "{http://ns.adobe.com/xap/1.0/sType/ResourceRef#}"
DM = "{http://ns.adobe.com/xmp/1.0/DynamicMedia/}"
AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}
SAME = 0.02      # 素材的位置差不到這麼多秒：是同一段接著播，畫面沒有跳
MAX_XMP = 64 << 20
SIDE = 4         # 看畫面時，剪接點前後各看幾格
SAMPLE = 12      # 抽查幾個剪接點，確認紀錄和影片對得起來
CACHE_VERSION = 1

NEAR = 0.3       # 離剪接點幾秒以內才挪
LEAD = 0.07      # 字幕會比聲音早 0.06 秒出現；往後挪超過這個，就會蓋到已經開口的字
MIN_LEN = 0.2    # 挪完至少要剩幾秒，不然就不挪

_locks, _guard = defaultdict(threading.Lock), threading.Lock()


# ---------------- 讀剪接紀錄 ----------------
def _boxes(f, a, b):
    """MP4／MOV 是一格一格的區塊。只讀每一塊的標頭，所以幾十 GB 的影片也很快。"""
    while a + 8 <= b:
        f.seek(a)
        head = f.read(16)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head[:8])
        skip = 8
        if size == 1 and len(head) == 16:
            size, skip = struct.unpack(">Q", head[8:])[0], 16
        elif size == 0:
            size = b - a
        if size < skip:
            return
        yield kind, a + skip, min(a + size, b)
        a += size


def _read_xmp(path):
    def packet(f, a, b):
        if b - a > MAX_XMP:
            return None
        f.seek(a)
        m = re.search(rb"<x:xmpmeta.*</x:xmpmeta>", f.read(b - a), re.S)
        return m and m[0]

    with open(path, "rb") as f:
        for kind, a, b in _boxes(f, 0, os.path.getsize(path)):
            if kind == b"uuid":  # MP4
                got = packet(f, a, b)
                if got:
                    return got
            elif kind == b"moov":  # MOV
                for k2, a2, b2 in _boxes(f, a, b):
                    if k2 == b"udta":
                        for k3, a3, b3 in _boxes(f, a2, b2):
                            got = packet(f, a3, b3) if k3 == b"XMP_" else None
                            if got:
                                return got
    return None


def _part(text):
    """time:開始f單位d長度f單位（開始是 0 的時候不寫單位）→ (開始, 長度)，都是秒。"""
    m = re.fullmatch(r"time:(-?\d+)(?:f(\d+))?d(-?\d+)f(\d+)", text or "")
    if not m:
        return None
    start, unit, length, unit2 = m.groups()
    return int(start) / int(unit or unit2), int(length) / int(unit2)


def read_clips(path):
    """回傳 (每秒幾格, [(開始, 結束, 素材的開始, 播放速度, 檔名), ...])；沒有剪接紀錄就回傳 None。"""
    xmp = _read_xmp(path)
    if not xmp:
        return None
    tops = ET.fromstring(xmp).findall(f"{RDF}RDF/{RDF}Description")

    def field(e, name):
        return e.get(name) or e.findtext(name)

    clips = []
    for li in (x for top in tops for x in top.iterfind(f"{MM}Ingredients/{RDF}Bag/{RDF}li")):
        d = li.find(f"{RDF}Description")
        e = li if d is None else d
        name, to = field(e, REF + "filePath") or "", _part(field(e, REF + "toPart"))
        if not to or to[1] <= 0 or os.path.splitext(name)[1].lower() in AUDIO:
            continue
        src = _part(field(e, REF + "fromPart")) or (0.0, 0.0)  # 圖片沒有「素材的哪一段」
        clips.append((to[0], to[0] + to[1], src[0], src[1] / to[1], name))
    try:
        fps = float(next(filter(None, (field(top, DM + "videoFrameRate") for top in tops))))
    except (StopIteration, ValueError):
        return None
    return (fps, clips) if clips and 1 <= fps <= 1000 else None


def edit_points(clips):
    """回傳 (一定有換畫面的時間, 要看畫面才知道的時間)。"""
    sure, maybe = [], []
    eps = 0.002
    first, last = min(c[0] for c in clips), max(c[1] for c in clips)
    times = sorted({round(t, 6) for c in clips for t in c[:2]})
    clips, active, k = sorted(clips), [], 0
    for t in times:
        while k < len(clips) and clips[k][0] <= t + eps:
            active.append(clips[k])
            k += 1
        active = [c for c in active if c[1] >= t - eps]
        if t <= first + eps or t >= last - eps:
            continue
        # 剪接點前一刻和後一刻，各自在播哪些素材的哪個位置
        before = [(c[4], c[2] + (t - c[0]) * c[3]) for c in active if c[0] < t - eps]
        after = [(c[4], c[2] + (t - c[0]) * c[3]) for c in active if c[1] > t + eps]
        n = len(before)
        left = after[:]
        for name, pos in before:
            hit = next((x for x in left if x[0] == name and abs(x[1] - pos) < SAME), None)
            if hit:
                left.remove(hit)
                n -= 1
        if not n and not left:
            continue  # 前後都一樣，只是切開沒有剪掉
        same = any(a[0] == b[0] and abs(a[1] - b[1]) < SAME for a in before for b in after)
        (maybe if same else sure).append(t)
    return sure, maybe


# ---------------- 看畫面 ----------------
W, H, BLOCK = 96, 54, 6


def _frames(ffmpeg, path, t, fps):
    """剪接點前後各 SIDE 格的小圖。"""
    start = max(0.0, t - (SIDE + .5) / fps)
    r = subprocess.run(
        [ffmpeg, "-v", "error", "-ss", f"{start:.4f}", "-copyts", "-threads", "2", "-i", path, "-an", "-sn", "-dn",
         "-frames:v", str(SIDE * 2 + 1), "-vf", f"scale={W}:{H}:flags=area,format=rgb24",
         "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, creationflags=NO_WINDOW, timeout=60).stdout
    n = len(r) // (W * H * 3)
    return np.frombuffer(r[:n * W * H * 3], np.uint8).reshape(n, H, W, 3).astype(np.float32)


def measure(frames):
    """回傳 (那一格比平常多變了幾倍, 畫面有多大一部分突然變了)。"""
    d = np.abs(np.diff(frames, axis=0)).mean(3)
    d = d.reshape(len(d), H // BLOCK, BLOCK, W // BLOCK, BLOCK).mean((2, 4))
    now, rest = d[SIDE - 1], np.delete(d, SIDE - 1, 0)
    usual = np.median(rest, 0)
    return float(now.mean() / (np.median(rest.mean((1, 2))) + .3)), float((now > usual * 2 + 1.5).mean())


def look(ffmpeg, path, times, fps, should_stop=lambda: False):
    """每個時間：(那一格比平常多變了幾倍, 畫面有多大一部分突然變了)。讀不到畫面的是 (0, 0)。"""
    def one(t):
        if should_stop():
            return 0.0, 0.0
        try:
            f = _frames(ffmpeg, path, t, fps)
        except (OSError, subprocess.SubprocessError):
            return 0.0, 0.0
        return measure(f) if len(f) == SIDE * 2 + 1 else (0.0, 0.0)

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, times))


# 用兩支真的影片量過：換畫面的地方大多超過 3 倍；沒剪的 120 個地方，最多只有 1.5 倍
JUMP, AREA = 1.6, 0.35


# ---------------- 找出剪接點 ----------------
def _cache_file(path):
    st = os.stat(path)
    key = f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}|v{CACHE_VERSION}"
    return projects.CACHE_DIR / "cuts" / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")


def find(ffmpeg, path, should_stop=lambda: False):
    """
    回傳 {"status": ..., "cuts": [秒, ...]}。status：
      ok        找到了（沒有剪過的話 cuts 是空的）
      none      影片裡沒有剪接紀錄（不是 Premiere 直接匯出的）
      mismatch  有紀錄，但和畫面對不起來（匯出之後又剪過）
      stopped   中途停止
    每支影片只需要看一次，結果會存起來。
    """
    f = _cache_file(path)
    with _guard:
        lock = _locks[f.name]
    with lock:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        result = _find(ffmpeg, path, should_stop)
        if should_stop():
            return {"status": "stopped", "cuts": []}
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(result), encoding="utf-8")
        os.replace(tmp, f)
        return result


def _find(ffmpeg, path, should_stop):
    try:
        got = read_clips(path)
    except (ET.ParseError, struct.error, ValueError, ZeroDivisionError):
        got = None
    if not got:
        return {"status": "none", "cuts": []}
    fps, clips = got
    sure, maybe = edit_points(clips)
    if len(sure) >= 3:  # 先抽查幾個，確認這份紀錄真的是這支影片的
        some = [sure[round(i)] for i in np.linspace(0, len(sure) - 1, min(SAMPLE, len(sure)))]
        if sum(times >= JUMP for times, _ in look(ffmpeg, path, some, fps, should_stop)) < len(some) / 3:
            return {"status": "mismatch", "cuts": []}
    seen = look(ffmpeg, path, maybe, fps, should_stop)
    cuts = sure + [t for t, (times, area) in zip(maybe, seen) if times >= JUMP and area >= AREA]
    # SRT 只記到毫秒：進位到剪接那一格裡面，放進 Premiere 才不會早一格
    return {"status": "ok", "cuts": sorted({math.ceil(round(t * 1000, 3)) / 1000 for t in cuts})}


# ---------------- 字幕對齊剪接點 ----------------
def align(lines, cuts):
    """
    回傳對齊後的字幕（新的 list，原本的不會改）。離剪接點 NEAR 秒以內的頭尾才會挪；
    本來就跨過剪接點的句子（講到一半換畫面）不動，話比畫面先開口的也不會往後挪。
    """
    groups = defaultdict(list)  # 不同人的字幕可以重疊，各自對齊
    for x in lines:
        groups[x.get("spk") or 0].append(dict(x))
    out = [x for g in groups.values() for x in (_align(g, sorted(cuts)) if cuts else g)]
    out.sort(key=lambda x: x["start"])
    return out


def _align(lines, cuts):
    cuts = np.array(cuts)

    def near(t):
        c = float(cuts[np.abs(cuts - t).argmin()])
        return c if abs(c - t) <= NEAR else t

    lines.sort(key=lambda x: x["start"])
    out = []
    for x in lines:
        s, e = x["start"], x["end"]
        a, b, least = near(s), near(e), min(MIN_LEN, e - s) - 1e-9
        prev = out[-1] if out else None
        if a - s > LEAD:
            a = s
        if b - a < least:  # 太短的句子，頭尾會擠到同一個剪接點
            if e - s < NEAR and len(x["text"].strip()) == 1 and prev and s - prev["end"] < NEAR:
                prev["text"] += x["text"].strip()  # 落單的一個字（例如「了」）接回上一句
                prev["end"], prev["was"] = max(prev["end"], b), max(prev["was"], e)
                if x.get("fixed"):
                    prev["fixed"] = (prev.get("fixed") or []) + x["fixed"]
                continue
            if abs(a - s) <= abs(b - e):
                b = e
            else:
                a = s
            if b - a < least:
                a, b = s, e
        if prev and prev["end"] > a and s >= prev["was"]:  # 本來沒有重疊的，挪完也不能重疊
            if a - prev["start"] < prev["least"]:  # 上一句會變太短：這句從原本的地方開始
                a = s
                if b - a < least:
                    b = e
            prev["end"] = min(prev["end"], a)
        out.append({**x, "start": a, "end": b, "was": e, "least": least})
    for x in out:
        del x["was"], x["least"]
    return out
