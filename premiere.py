"""
讓字幕對齊剪接點：畫面換掉的那一格，字幕也一起換。

Premiere 匯出的影片裡會帶著一份剪接紀錄（XMP）：每個片段放在時間軸的哪裡、用了素材的哪一段。
這份紀錄是匯出當下的，所以專案檔後來改過、搬走或刪掉都沒關係。
  find()   找出影片裡每個換畫面的時間
  pick()   影片裡沒有紀錄（後來又壓縮過，或是用別的軟體剪的）：改用使用者選的專案檔
           （Premiere 是 prproj.py，威力導演是 pdproj.py）
  align()  把離剪接點很近的字幕頭尾挪到剪接點上

紀錄裡沒寫一個片段是畫面還是聲音。前後的片段完全不同，一定是換畫面；
只換掉一部分的（疊了好幾層、只剪了聲音），就直接看那一格的畫面有沒有變。
"""

import functools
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

import pdproj
import projects
import prproj
import render
import tracks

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
CACHE_VERSION = 2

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
        # 專案和影片每秒的格數可能不一樣，剪接點會落在兩格中間：畫面是下一格才換
        t = math.ceil(round(t * fps, 2)) / fps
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
    選過專案檔的話，還會有 "project"（專案的名稱），剪接點就是那個專案的。
    每支影片只需要看一次，結果會存起來。
    """
    chosen = projects.load_cuts(path)
    if chosen and chosen["video"] == _stamp(path):
        return {"status": "ok", "cuts": chosen["cuts"], "project": chosen["name"]}
    result = _find_cached(ffmpeg, path, should_stop)
    if chosen and not result["cuts"] and result["status"] != "stopped" and os.path.isfile(chosen["project"]):
        again = pick(ffmpeg, path, chosen["project"])  # 影片重新匯出過：用同一個專案再對一次
        if again["status"] == "ok":
            return {k: again[k] for k in ("status", "cuts", "project")}
    return result


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _find_cached(ffmpeg, path, should_stop):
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
    if len(sure) >= 3 and _agree(ffmpeg, path, sure, fps, SAMPLE, should_stop) < 1 / 3:
        return {"status": "mismatch", "cuts": []}
    return {"status": "ok", "cuts": _settle(ffmpeg, path, sure, maybe, fps, should_stop)}


def _agree(ffmpeg, path, sure, fps, count, should_stop=lambda: False):
    """抽查幾個剪接點，確認真的是這支影片的：畫面有在那一格換掉的占多少（0～1）。"""
    some = [sure[round(i)] for i in np.linspace(0, len(sure) - 1, min(count, len(sure)))]
    return sum(times >= JUMP for times, _ in look(ffmpeg, path, some, fps, should_stop)) / len(some)


def _settle(ffmpeg, path, sure, maybe, fps, should_stop=lambda: False):
    seen = look(ffmpeg, path, maybe, fps, should_stop)
    cuts = sure + [t for t, (times, area) in zip(maybe, seen) if times >= JUMP and area >= AREA]
    # SRT 只記到毫秒：進位到剪接那一格裡面，放進 Premiere 才不會早一格
    return sorted({math.ceil(round(t * 1000, 3)) / 1000 for t in cuts})


# ---------------- 用使用者選的專案檔 ----------------
LENGTH = 0.12   # 序列和影片的長度差幾秒以內，才可能是同一支
LOOSE = 1.0     # 威力導演匯出的長度不一定剛好，專案裡也只有一條時間軸：差這麼多秒以內都看看
CHECK, ENOUGH = 24, 0.7  # 抽查幾個剪接點、至少要有多少真的有換畫面


def _video_info(ffmpeg, path):
    """回傳 (長度, 每秒幾格)；只有聲音的檔案，每秒幾格是 None。"""
    ffprobe, ext = render.find_ffprobe(ffmpeg), os.path.splitext(path)[1].lower()
    if ext not in AUDIO:  # 聲音檔裡的封面圖不是畫面
        try:
            info = render.probe(ffprobe, path)
            return info["duration"], info["fps_value"]
        except RuntimeError:
            pass
    length = tracks.audio_info(ffprobe, path)["duration"]
    return (_count_length(ffmpeg, path) or length) if ext in (".mp3", ".aac") else length, None


def _still(ffmpeg, path, length, fps):
    """整支影片幾乎都是同一個畫面（全黑，或只放一張圖），看不出哪裡有剪。"""
    def one(t):
        try:
            return _frames(ffmpeg, path, t, fps)[:1]
        except (OSError, subprocess.SubprocessError):
            return []
    with ThreadPoolExecutor(4) as pool:
        got = [f[0] for f in pool.map(one, np.linspace(.04, .96, 12) * length) if len(f)]
    if len(got) < 6:
        return False
    got = np.array(got, np.float32)
    moved = (np.abs(got - np.median(got, 0)).max(3) > 10).mean((1, 2))  # 每一張有多大一部分和平常的畫面不一樣
    return float(np.mean(moved < .2)) >= .75  # 只有片頭、片尾或字幕在動的也算


def _count_length(ffmpeg, path):
    """mp3 和 aac 常常沒寫多長，ffprobe 用猜的會差幾十秒：從頭數到尾（不用解碼，很快）。數不出來是 0。"""
    out = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-c", "copy", "-f", "null", "-progress", "-", "-"],
                         capture_output=True, creationflags=NO_WINDOW).stdout
    return max((int(x) for x in re.findall(rb"out_time_us=(\d+)", out)), default=0) / 1e6


def _is_pds(project):
    return os.path.splitext(project)[1].lower() == ".pds"


def _old_versions(project):
    return [] if _is_pds(project) else prproj.old_versions(project)


def _candidates(ffmpeg, path, project, length, fps, still):
    """專案裡和這支影片對得起來的序列。內容一樣的只留一個。still()：這支影片是不是沒有畫面可以比對。"""
    out = []
    other = _is_pds(project)
    for seq in (pdproj if other else prproj).read(project):
        if abs(seq["length"] - length) > (LOOSE if other else LENGTH) or not seq["clips"]:
            continue
        sure, maybe = edit_points(seq["clips"])
        if any(x["points"] == (sure, maybe) for x in out):
            continue
        if fps and len(sure) >= 3 and _agree(ffmpeg, path, sure, fps, CHECK) < ENOUGH and not still():
            continue
        out.append({**seq, "points": (sure, maybe)})
    return out


def pick(ffmpeg, path, project, sequence=None, file=None):
    """
    用選的專案檔找剪接點，找到就記住，下次不用再選。回傳 {"status": ...}：
      ok        "cuts"、"project" 名稱；用的是自動儲存的話，"saved" 是什麼時候存的
      choose    好幾個序列都符合，"sequences" 讓使用者選，再帶著 sequence 和 file 呼叫一次
      mismatch  沒有對得起來的序列；威力導演的專案長度不一樣的話，"lengths" 是 [影片, 專案] 各幾秒
      bad       不是 Premiere 或威力導演的專案檔
    """
    length, fps = _video_info(ffmpeg, path)
    still = functools.cache(lambda: _still(ffmpeg, path, length, fps))
    versions = [(project, None)] if not file or file == project else [x for x in _old_versions(project) if str(x[0]) == file]
    try:
        found = _candidates(ffmpeg, path, versions[0][0], length, fps, still) if versions else []
    except (prproj.NotAProject, OSError):
        return {"status": "bad"}
    file, when = versions[0] if versions else (project, None)
    if not found and not sequence:  # 專案後來改過：找長度一樣的自動儲存
        for file, when in _old_versions(project):
            try:
                found = _candidates(ffmpeg, path, file, length, fps, still)
            except (prproj.NotAProject, OSError):
                continue
            if found:
                break
    if sequence:
        found = [x for x in found if x["id"] == sequence]
    if not found:
        ends = [x["length"] for x in pdproj.read(project)] if _is_pds(project) else []
        return {"status": "mismatch", **({"lengths": [length, ends[0]]} if len(ends) == 1 and abs(ends[0] - length) > LOOSE else {})}
    if len(found) > 1:
        return {"status": "choose", "file": str(file),
                "sequences": [{"id": x["id"], "name": x["name"], "cuts": len(x["points"][0])} for x in found]}
    sure, maybe = found[0]["points"]
    if _is_pds(project) and fps:  # 專案和影片每秒的格數常常不一樣（29.97 和 60）：畫面是下一格才換
        sure, maybe = ([math.ceil(round(t * fps, 2)) / fps for t in x] for x in (sure, maybe))
    cuts = _settle(ffmpeg, path, sure, maybe, fps or 60.0)
    name = os.path.splitext(os.path.basename(project))[0]
    projects.save_cuts(path, {"video": _stamp(path), "project": str(project), "name": name, "file": str(file),
                              "sequence": found[0]["name"], "cuts": cuts})
    return {"status": "ok", "cuts": cuts, "project": name, "saved": when and when.strftime("%m/%d %H:%M").lstrip("0")}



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
