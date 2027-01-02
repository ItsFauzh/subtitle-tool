"""
我的專案：記住做過哪些影片、上次的進度，並把波形和縮圖存起來，下次開啟不用重新計算。

  projects.json        專案清單
  .cache/peaks/*.json  波形（依影片路徑、大小、修改時間決定，影片換了就會重算）
  .cache/thumbs/*.jpg  專案縮圖
  speakers/*.srt       影片旁邊存不進去時，字幕的備用位置
  speakers/*.json      多人分軌：有哪些人、每句是誰講的（SRT 檔本身記不了這個）
  speakers/*.fixed.json   哪幾句自動換過麥塊名詞、原本是什麼字
  speakers/*.style.json   哪幾句單獨改過字幕樣式、改了什麼
  speakers/*.tracks.json  時間軸上的音軌：名稱、顏色、拖進來的聲音檔和位置
  speakers/*.premiere.json  這支影片選了哪個 Premiere 專案，和專案裡的剪接點
"""

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from paths import DATA_DIR
from srt_io import long_path, write_srt

PROJ_FILE = DATA_DIR / "projects.json"
BACKUP_FILE = DATA_DIR / "projects.bak.json"  # 清單壞掉時用這份
BROKEN_FILE = DATA_DIR / "projects.broken.json"
CACHE_DIR = DATA_DIR / ".cache"
SPEAKER_DIR = DATA_DIR / "speakers"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
STATE_FIELDS = {"name": str, "pos": float, "pps": float, "view": float,
                "duration": float, "lines": int, "sel": int}

_lock = threading.Lock()


def project_id(path):
    norm = os.path.normcase(os.path.abspath(path))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _read(path):
    """讀清單檔。沒有這個檔案是 None，內容壞掉是 ValueError，被別的程式鎖住是 RuntimeError。"""
    for wait in (.1, .3, .6, None):
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return None
        except OSError as e:  # 常常是防毒軟體正在看，等一下就好
            if wait is None:
                raise RuntimeError("專案清單暫時讀不到，請稍等一下再試") from e
            time.sleep(wait)
    if not isinstance(items, list):
        raise ValueError("專案清單的內容不對")
    return [p for p in items if isinstance(p, dict) and p.get("id") and p.get("video")]


def _load():
    """讀不到的時候不能當成沒有專案：存回去清單就只剩一個，其他專案的設定會被當成沒人要的清掉。"""
    try:
        items = _read(PROJ_FILE)
        if items is not None:
            return items
    except ValueError:
        shutil.copy2(PROJ_FILE, BROKEN_FILE)  # 壞掉的留著，cleanup.sweep 看到就不刪設定
    try:
        return _read(BACKUP_FILE) or []
    except ValueError:
        return []


def _save(items):
    tmp = PROJ_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, PROJ_FILE)
    try:
        shutil.copy2(PROJ_FILE, BACKUP_FILE)
    except OSError:  # 備份沒存到沒關係，下次再存
        pass


def list_projects():
    with _lock:
        items = _load()
    for p in items:
        p["exists"] = Path(p["video"]).is_file()
    items.sort(key=lambda p: p.get("opened", 0), reverse=True)
    return items


def get(pid):
    with _lock:
        return next((p for p in _load() if p["id"] == pid), None)


def open_project(path):
    """開啟影片時呼叫：沒有專案就新建，有就更新開啟時間。回傳專案（包含上次的進度）。"""
    path = str(Path(path).resolve())
    pid = project_id(path)
    now = time.time()
    with _lock:
        items = _load()
        p = next((x for x in items if x["id"] == pid), None)
        if p is None:
            p = {"id": pid, "name": Path(path).stem, "video": path, "created": now}
            items.append(p)
        p["opened"] = now
        p["video"] = path
        _save(items)
    return p


def update(pid, fields):
    with _lock:
        items = _load()
        p = next((x for x in items if x["id"] == pid), None)
        if p is None:
            return None
        for k, typ in STATE_FIELDS.items():
            if k in fields and fields[k] is not None:
                try:
                    p[k] = typ(fields[k])
                except (TypeError, ValueError):
                    pass
        if fields.get("edited"):
            p["edited"] = time.time()
        if "name" in fields:
            p["name"] = str(fields["name"]).strip()[:100] or Path(p["video"]).stem
        _save(items)
        return p


def remove(pid):
    """從清單拿掉。其他東西由 cleanup.py 清。"""
    with _lock:
        items = [p for p in _load() if p["id"] != pid]
        _save(items)
    try:
        thumb_file(pid).unlink(missing_ok=True)
    except OSError:  # 正在使用：cleanup.sweep 之後會清
        pass


def relocate(pid, new_path):
    """影片搬家了：把專案指到新的位置，保留名稱和進度。"""
    new_path = str(Path(new_path).resolve())
    new_id = project_id(new_path)
    with _lock:
        items = _load()
        p = next((x for x in items if x["id"] == pid), None)
        if p is None:
            return None
        items = [x for x in items if x["id"] not in (pid, new_id)]
        p_old_video = p["video"]
        p.update({"id": new_id, "video": new_path, "opened": time.time()})
        items.append(p)
        _save(items)
    # 修改時間也要一樣，才知道哪份字幕比較新
    for old, new in zip([*setting_files(p_old_video), spare_srt(p_old_video)], [*setting_files(new_path), spare_srt(new_path)]):
        if old.exists() and old != new:
            shutil.copy2(old, new)
    if find_srt(new_path)[0] is None:  # 只搬了影片，字幕還留在原本的資料夾
        old = long_path(srt_file(p_old_video))
        try:
            if old.is_file():
                shutil.copy2(old, long_path(srt_file(new_path)))
        except OSError:  # 新的資料夾不讓軟體存檔：放在備用位置
            spare_srt(new_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, spare_srt(new_path))
    old_thumb = thumb_file(pid)
    if old_thumb.exists():
        old_thumb.unlink()
    return p


# ---------------- 字幕檔：平常放在影片旁邊，存不進去才放在備用位置 ----------------
# 有些電腦的防毒軟體（例如 Windows 的「受控資料夾存取權」）不准軟體在「影片」「文件」這些資料夾新增檔案，
# 錯誤訊息會是 No such file or directory
_srt_lock = threading.Lock()
_wait = {}  # 剛剛存不進去的字幕檔 → 什麼時候再試。一直試的話，Windows 每次都會跳出「已封鎖」的通知


def srt_file(video):
    return Path(video).with_suffix(".srt")


def spare_srt(video):
    return SPEAKER_DIR / f"{project_id(video)}.srt"


def _save_beside(side, lines):
    for left in (2, 1, 0):
        try:
            write_srt(side, lines)
            _wait.pop(str(side), None)
            return True
        except PermissionError:  # 可能剛好被別的程式打開（例如 OneDrive 正在上傳），等一下再試
            if left:
                time.sleep(0.15)
            else:
                _wait[str(side)] = time.monotonic() + 60
        except OSError:
            _wait[str(side)] = time.monotonic() + 600
            break
    return False


def save_srt(video, lines, retry=True):
    """
    存這支影片的字幕：先存在影片旁邊，不行才存在備用位置。回傳是不是存在備用位置，兩邊都不行會丟出 OSError。
    retry=False：剛剛才存不進去的話，先不要再試影片旁邊（自動存檔用）。
    """
    side, spare = srt_file(video), spare_srt(video)
    with _srt_lock:
        if (retry or time.monotonic() >= _wait.get(str(side), 0)) and _save_beside(side, lines):
            try:
                spare.unlink(missing_ok=True)  # 影片旁邊的是最新的了
            except OSError:
                pass
            return False
        spare.parent.mkdir(parents=True, exist_ok=True)
        write_srt(spare, lines)
        return True


def find_srt(video):
    """這支影片的字幕檔：影片旁邊和備用位置都有的話，用比較新的。回傳 (檔案, 是不是備用位置)，沒有是 (None, False)。"""
    found = []
    for f, is_spare in ((long_path(srt_file(video)), False), (spare_srt(video), True)):
        try:
            found.append((f.stat().st_mtime, is_spare, f))
        except OSError:
            pass
    if not found:
        return None, False
    _, is_spare, f = max(found)
    return f, is_spare


# ---------------- 多人分軌：每句是誰講的 ----------------
def speaker_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.json"


def tracks_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.tracks.json"


def fixed_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.fixed.json"


def style_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.style.json"


def cuts_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.premiere.json"


def script_file(video):
    return SPEAKER_DIR / f"{project_id(video)}.script.txt"


def setting_files(video):
    """軟體替這支影片記的設定（不包含字幕）。"""
    return [which(video) for which in (speaker_file, tracks_file, fixed_file, style_file, cuts_file, script_file)]


def load_script(video):
    """這支影片的逐字稿；沒有是空的。"""
    try:
        return script_file(video).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def save_script(video, text):
    f = script_file(video)
    if not text.strip():
        return f.unlink(missing_ok=True)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, f)


def load_cuts(video):
    """使用者替這支影片選的 Premiere 專案；沒選過是 None。"""
    try:
        d = json.loads(cuts_file(video).read_text(encoding="utf-8"))
        return {"video": list(d["video"]), "project": str(d["project"]), "name": str(d["name"]),
                "cuts": [float(t) for t in d["cuts"]]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_cuts(video, data):
    f = cuts_file(video)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)


def load_tracks(video):
    try:
        items = json.loads(tracks_file(video).read_text(encoding="utf-8"))
        return [t for t in items if isinstance(t, dict)]
    except (OSError, ValueError, TypeError):
        return []


def save_tracks(video, items):
    f = tracks_file(video)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _key(line):
    return (round(float(line["start"]) * 1000), round(float(line["end"]) * 1000), str(line.get("text", "")).strip())


def save_speakers(video, speakers, lines):
    f = speaker_file(video)
    if not speakers and not f.exists():
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    data = {"speakers": speakers, "lines": [[*_key(x), int(x.get("spk") or 0)] for x in lines] if speakers else []}
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)


def load_speakers(video, lines):
    """讀出說話者，並把每句是誰講的（spk）填回從 SRT 讀到的 lines。"""
    try:
        data = json.loads(speaker_file(video).read_text(encoding="utf-8"))
        speakers, saved = data["speakers"], data["lines"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if not speakers:
        return []
    exact = {(s, e, t): k for s, e, t, k in saved}
    by_start = {s: k for s, e, t, k in saved}  # 在別的軟體改過文字的話，用開始時間對
    for x in lines:
        s, e, t = _key(x)
        k = exact.get((s, e, t), by_start.get(s, 0))
        x["spk"] = k if 0 <= k < len(speakers) else 0
    return speakers


# ---------------- 自動換過的詞 ----------------
def clean_fixed(items):
    """只留 [[現在的字, 原本的字], ...]。"""
    return [[str(p[0]), str(p[1])] for p in items or [] if isinstance(p, (list, tuple)) and len(p) == 2][:20]


def save_fixed(video, lines):
    _save_rows(fixed_file(video), [[*_key(x), clean_fixed(x["fixed"])] for x in lines if x.get("fixed")])


def _save_rows(f, data):
    if not data and not f.exists():
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)


def load_fixed(video, lines):
    """把每句自動換過哪些詞，填回從 SRT 讀到的 lines。"""
    try:
        saved = {(s, t): fixed for s, e, t, fixed in json.loads(fixed_file(video).read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return
    for x in lines:
        s, _, t = _key(x)
        if (s, t) in saved:
            x["fixed"] = clean_fixed(saved[s, t])


# ---------------- 單獨改過樣式的字幕 ----------------
def clean_style(st):
    """只留看得懂的：{look: {外觀和顏色}, font, size, pos, x, anim}。沒有東西就是 None。"""
    def plain(v):
        return v is None or isinstance(v, (int, float)) or isinstance(v, str) and len(v) < 200
    if not isinstance(st, dict):
        return None
    out = {k: st[k] for k in ("font", "size", "pos", "x", "anim") if st.get(k) is not None and plain(st[k])}
    if isinstance(st.get("look"), dict):
        out["look"] = {str(k): v for k, v in list(st["look"].items())[:40] if plain(v)}
    return out or None


def save_styles(video, lines):
    _save_rows(style_file(video), [[*_key(x), st] for x in lines if (st := clean_style(x.get("st")))])


def load_styles(video, lines):
    """把單獨改過的樣式填回從 SRT 讀到的 lines。在別的軟體改過文字的話，用開始時間對。"""
    try:
        rows = [(s, t, clean_style(st)) for s, e, t, st in json.loads(style_file(video).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return
    exact, by_start = {(s, t): st for s, t, st in rows}, {s: st for s, t, st in rows}
    for x in lines:
        s, _, t = _key(x)
        st = exact.get((s, t)) or by_start.get(s)
        if st:
            x["st"] = st


# ---------------- 縮圖 ----------------
def thumb_file(pid):
    return CACHE_DIR / "thumbs" / f"{pid}.jpg"


def make_thumb(p, ffmpeg):
    out = thumb_file(p["id"])
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    dur = float(p.get("duration") or 0)
    for t in ([min(max(dur * 0.1, 1.0), 60.0)] if dur else [30.0]) + [0.0]:
        subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", p["video"], "-frames:v", "1",
             "-vf", "scale=480:-2", "-q:v", "4", str(out)],
            capture_output=True, creationflags=NO_WINDOW, timeout=60)
        if out.exists() and out.stat().st_size > 0:
            return out
    return None


# ---------------- 波形快取 ----------------
def peaks_cache_file(path, stream=0):
    st = os.stat(path)
    key = f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}"
    key += f"|track{stream}"
    return CACHE_DIR / "peaks" / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")


def load_peaks(path, stream=0):
    try:
        return json.loads(peaks_cache_file(path, stream).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_peaks(path, data, stream=0):
    f = peaks_cache_file(path, stream)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)
