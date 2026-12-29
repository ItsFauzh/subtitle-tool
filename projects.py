"""
我的專案：記住做過哪些影片、上次的進度，並把波形和縮圖存起來，下次開啟不用重新計算。

  projects.json        專案清單
  .cache/peaks/*.json  波形（依影片路徑、大小、修改時間決定，影片換了就會重算）
  .cache/thumbs/*.jpg  專案縮圖
"""

import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJ_FILE = APP_DIR / "projects.json"
CACHE_DIR = APP_DIR / ".cache"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
STATE_FIELDS = {"name": str, "pos": float, "pps": float, "view": float,
                "duration": float, "lines": int, "sel": int}

_lock = threading.Lock()


def project_id(path):
    norm = os.path.normcase(os.path.abspath(path))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _load():
    try:
        items = json.loads(PROJ_FILE.read_text(encoding="utf-8"))
        return [p for p in items if isinstance(p, dict) and p.get("id") and p.get("video")]
    except (OSError, ValueError):
        return []


def _save(items):
    tmp = PROJ_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, PROJ_FILE)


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
    """從清單移除（不會刪除影片或字幕檔）。"""
    with _lock:
        items = [p for p in _load() if p["id"] != pid]
        _save(items)
    thumb = thumb_file(pid)
    if thumb.exists():
        thumb.unlink()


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
        p.update({"id": new_id, "video": new_path, "opened": time.time()})
        items.append(p)
        _save(items)
    old_thumb = thumb_file(pid)
    if old_thumb.exists():
        old_thumb.unlink()
    return p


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
def peaks_cache_file(path):
    st = os.stat(path)
    key = f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}"
    return CACHE_DIR / "peaks" / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")


def load_peaks(path):
    try:
        return json.loads(peaks_cache_file(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_peaks(path, data):
    f = peaks_cache_file(path)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)
