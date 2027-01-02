"""
刪除專案：把軟體替這支影片存的東西都清掉，重新打開影片就像第一次開。

  remove()  刪除一個專案。說話的人、音軌設定、暫存直接刪掉；字幕檔放進資源回收筒；影片和加進來的聲音檔不會動
  sweep()   清掉不屬於任何專案的設定和暫存（以前的版本移除專案時會留下來）
"""

import ctypes
import json
import os
import shutil
import time
from ctypes import wintypes
from pathlib import Path

import premiere
import projects
import tracks

STREAMS = 32  # 一個檔案最多看幾條聲軌
HOUR, DAY = 3600, 86400


# ---------------- 資源回收筒 ----------------
class _FileOp(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def recycle(path):
    """放進資源回收筒，回傳有沒有成功。隨身碟和網路磁碟沒有資源回收筒，會變成真的刪掉，所以不做。"""
    path = os.path.abspath(path)
    if os.name != "nt" or ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(path)[0] + "\\") != 3:  # 3：硬碟
        return False
    names = ctypes.create_unicode_buffer(path + "\0")  # 結尾要有兩個 \0
    # 3：刪除。0x40 放進回收筒、0x10 不再確認、0x4 不顯示進度、0x400 失敗不跳視窗
    op = _FileOp(None, 3, ctypes.addressof(names), None, 0x40 | 0x10 | 0x4 | 0x400, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.fAnyOperationsAborted and not os.path.exists(path)


# ---------------- 一個專案用到哪些檔案 ----------------
def _sources(video):
    """影片和加進來的聲音檔。"""
    return {str(video), *(str(t["path"]) for t in projects.load_tracks(video) if t.get("path"))}


def _caches(sources):
    """這些檔案的暫存。回傳 (暫存檔, 是不是每個檔案都找得到)；找不到的（例如硬碟沒接）算不出暫存的檔名。"""
    out, complete = set(), True
    for f in sources:
        try:
            out.add(premiere._cache_file(f))
            for n in range(STREAMS):
                out.add(projects.peaks_cache_file(f, n))
                out.add(tracks.cache_file(f, n, projects.CACHE_DIR))
        except OSError:
            complete = False
    return out, complete


def _delete(f):
    try:
        f.unlink(missing_ok=True)
    except OSError:  # 正在使用：下次再清
        pass


# ---------------- 刪除、清理 ----------------
def remove(pid):
    """刪除專案。字幕檔沒辦法放進資源回收筒的話會留在原地，回傳它的檔名；都清乾淨了是 None。"""
    p = projects.get(pid)
    if p is None:
        return None
    video = p["video"]
    own, _ = _caches(_sources(video))
    projects.remove(pid)
    others = [x["video"] for x in projects.list_projects()]
    left = None
    side = projects.srt_file(video)
    shared = any(os.path.normcase(projects.srt_file(v)) == os.path.normcase(side) for v in others)  # a.mp4 和 a.mkv 用同一個 a.srt
    for srt in ([] if shared else [side]) + [projects.spare_srt(video)]:
        if srt.is_file() and not recycle(srt):
            left = srt.name if srt == side else left
    for f in projects.setting_files(video):
        _delete(f)
    used, _ = _caches(set().union(*map(_sources, others)))
    for f in own - used:  # 別的專案也在用的聲音檔，暫存要留著
        _delete(f)
    sweep()
    return left


def sweep():
    """清掉不屬於任何專案的設定和暫存。先看有哪些檔案，再看有哪些專案，才不會刪到剛剛才開的。"""
    settings = [*projects.SPEAKER_DIR.glob("*.json"), *projects.SPEAKER_DIR.glob("*.script.txt")]
    caches = [f for k in ("audio", "cuts", "peaks") for f in (projects.CACHE_DIR / k).glob("*") if f.is_file()]
    thumbs = list((projects.CACHE_DIR / "thumbs").glob("*.jpg"))
    try:
        items = json.loads(projects.PROJ_FILE.read_text(encoding="utf-8"))
        ids, videos = {p["id"] for p in items}, [p["video"] for p in items]
    except (OSError, ValueError, KeyError, TypeError):
        return  # 讀不到專案清單：不知道哪些還要用，什麼都不能刪
    if projects.BROKEN_FILE.exists():  # 清單壞掉過，可能少了幾個專案：設定都留著
        settings = []
    for f in settings + thumbs:
        if f.name.split(".")[0] not in ids:
            _delete(f)
    used, complete = _caches(set().union(*map(_sources, videos)))
    old = time.time() - (HOUR if complete else 30 * DAY)  # 剛做好的可能正要用；有影片暫時找不到的話，留久一點
    for f in caches:
        try:
            if f not in used and f.stat().st_mtime < old:
                _delete(f)
        except OSError:
            pass
    for d in (projects.CACHE_DIR / "render").glob("*"):  # 輸出字幕影片失敗或當掉時留下來的圖片
        try:
            if d.stat().st_mtime < time.time() - DAY:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
