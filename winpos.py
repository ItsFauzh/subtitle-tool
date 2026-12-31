"""記住視窗的大小、位置和是不是放到最大，下次打開就一樣。"""
import ctypes
import json
import os
from ctypes import wintypes

from paths import DATA_DIR

FILE = DATA_DIR / "window.json"
TITLE = 30  # 標題列大約多高
GRAB = 200  # 標題列至少要露出這麼寬，才拖得回來

_hwnd = None
_last = None  # 縮到工作列以前的樣子


class _Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT),
                ("min_pos", wintypes.POINT), ("max_pos", wintypes.POINT), ("normal", wintypes.RECT)]


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


_u32 = ctypes.WinDLL("user32")
_u32.IsIconic.argtypes = _u32.IsZoomed.argtypes = [wintypes.HWND]
_u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_u32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(_Placement)]
_u32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
_u32.MonitorFromRect.restype = wintypes.HMONITOR
_u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_Monitor)]


def _box(r):
    return [r.left, r.top, r.right, r.bottom]


def _screen(box):
    """這個範圍在哪個螢幕上（都不在就找最近的）：(整個螢幕, 扣掉工作列的範圍)。"""
    m = _Monitor(size=ctypes.sizeof(_Monitor))
    _u32.GetMonitorInfoW(_u32.MonitorFromRect(wintypes.RECT(*box), 2), m)
    return _box(m.full), _box(m.work)


def _read():
    """視窗現在的樣子。縮到工作列時是 None。"""
    if not _hwnd or _u32.IsIconic(_hwnd):
        return None
    r = wintypes.RECT()
    if not _u32.GetWindowRect(_hwnd, r):
        return None
    box, maximized = _box(r), bool(_u32.IsZoomed(_hwnd))
    if maximized:  # 要記的是按「還原」會回到的大小
        here = _screen(box)
        p = _Placement(length=ctypes.sizeof(_Placement))
        if not _u32.GetWindowPlacement(_hwnd, p):
            return None
        box = _box(p.normal)
        full, work = _screen(box)
        dx, dy = work[0] - full[0], work[1] - full[1]  # 這裡的座標是從工作列旁邊開始算的
        if full != here[0]:  # 放到最大以後才換到別的螢幕
            dx, dy = here[1][0] - full[0], here[1][1] - full[1]
        box = [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy]
    return {"box": box, "maximized": maximized, "screen": _screen(box)[0]}


def _note(*_):
    global _last
    _last = _read() or _last


def _load():
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        box, screen = [int(v) for v in d["box"]], [int(v) for v in d["screen"]]
        if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1] or max(map(abs, box)) > 100000:
            return None
        return {"box": box, "maximized": bool(d["maximized"]), "screen": screen}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def _fit(box, screen):
    """螢幕和上次一樣、標題列也看得到，就完全照原本的；不然移進最近的螢幕裡。"""
    full, _ = _screen(box)
    x, y, right, bottom = box
    _, work = _screen([x, y, right, y + TITLE])
    seen = min(right, work[2]) - max(x, work[0])
    if full == screen and seen >= GRAB and work[1] - TITLE // 2 <= y <= work[3] - TITLE:
        return box
    _, work = _screen(box)
    w, h = min(right - x, work[2] - work[0]), min(bottom - y, work[3] - work[1])
    x, y = min(max(x, work[0]), work[2] - w), min(max(y, work[1]), work[3] - h)
    return [x, y, x + w, y + h]


def restore(form):
    """視窗顯示之前呼叫：擺成上次的樣子，並開始記錄。沒有紀錄（第一次打開）就放到最大。"""
    global _hwnd
    from System.Drawing import Rectangle
    from System.Windows.Forms import FormStartPosition, FormWindowState
    d = _load()
    form.WindowState = FormWindowState.Normal
    if d:
        x, y, right, bottom = _fit(d["box"], d["screen"])
        form.StartPosition = FormStartPosition.Manual
        form.Bounds = Rectangle(x, y, right - x, bottom - y)
    if not d or d["maximized"]:
        form.WindowState = FormWindowState.Maximized
    _hwnd = form.Handle.ToInt64()
    form.Resize += _note
    form.LocationChanged += _note


def save():
    """關掉之前呼叫。"""
    _note()
    if _last:
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_last), encoding="utf-8")
        os.replace(tmp, FILE)
