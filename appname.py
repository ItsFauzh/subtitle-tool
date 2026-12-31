# -*- coding: utf-8 -*-
"""
讓工作管理員顯示「你說啥？」和它的圖示，而不是 pythonw.exe。
做法：把安裝版自己的 pythonw.exe 複製一份，換上名稱和圖示，再用那一份開啟程式。
原本的 Python 不會被改到；任何一步失敗都照原本的方式開啟。
"""
import ctypes
import hashlib
import os
import struct
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

NAME = "你說啥？"          # 顯示的名稱
FILE_NAME = "你說啥"       # 檔案和捷徑的名稱（不放問號）
OLD_NAME = "字幕產生器"    # 1.3.1 和更早的名稱
APP_DIR = Path(__file__).resolve().parent
RT_ICON, RT_GROUP_ICON, RT_VERSION = 3, 14, 16
MAKER = b"1"  # 下面做法有改的話就換一個，會重新做一份


def _version_info(version):
    """組出 Windows 的「檔案內容 → 詳細資料」（格式：VS_VERSIONINFO）。"""
    def block(key, value=b"", kids=b"", text=False):
        head = key.encode("utf-16-le") + b"\0\0"
        head += b"\0" * (-(6 + len(head)) % 4)
        body = value + (b"\0" * (-len(value) % 4) if kids else b"") + kids
        size = len(value) // 2 if text else len(value)
        return struct.pack("<HHH", 6 + len(head) + len(body), size, int(text)) + head + body

    def join(blocks):
        return b"".join(b + b"\0" * (-len(b) % 4) for b in blocks)

    nums = ([int(x) for x in version.split(".") if x.isdigit()] + [0] * 4)[:4]
    hi, lo = nums[0] << 16 | nums[1], nums[2] << 16 | nums[3]
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, hi, lo, hi, lo, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    texts = {"FileDescription": NAME, "ProductName": NAME, "FileVersion": version, "ProductVersion": version,
             "InternalName": FILE_NAME, "OriginalFilename": FILE_NAME + ".exe"}
    table = block("040404B0", kids=join(block(k, (v + "\0").encode("utf-16-le"), text=True) for k, v in texts.items()), text=True)
    return block("VS_VERSION_INFO", fixed, join([
        block("StringFileInfo", kids=table, text=True),
        block("VarFileInfo", kids=block("Translation", struct.pack("<HH", 0x0404, 0x04B0)), text=True)]))


def _icon(ico):
    """把 .ico 拆成執行檔裡的格式：(圖示目錄, [每個大小的圖])。"""
    count = struct.unpack_from("<HHH", ico)[2]
    group, images = struct.pack("<HHH", 0, 1, count), []
    for k in range(count):
        *head, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + 16 * k)
        group += struct.pack("<BBBBHHIH", *head, size, k + 1)
        images.append(ico[offset:offset + size])
    return group, images


def _write_resources(exe, version, ico):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    H, P = wintypes.HANDLE, ctypes.c_void_p
    k32.LoadLibraryExW.argtypes, k32.LoadLibraryExW.restype = [wintypes.LPCWSTR, H, wintypes.DWORD], H
    k32.FreeLibrary.argtypes = [H]
    k32.BeginUpdateResourceW.argtypes, k32.BeginUpdateResourceW.restype = [wintypes.LPCWSTR, wintypes.BOOL], H
    k32.UpdateResourceW.argtypes = [H, P, P, wintypes.WORD, ctypes.c_char_p, wintypes.DWORD]
    k32.EndUpdateResourceW.argtypes = [H, wintypes.BOOL]
    each_name = ctypes.WINFUNCTYPE(wintypes.BOOL, H, P, P, P)
    each_lang = ctypes.WINFUNCTYPE(wintypes.BOOL, H, P, P, wintypes.WORD, P)
    k32.EnumResourceNamesW.argtypes = [H, P, each_name, P]
    k32.EnumResourceLanguagesW.argtypes = [H, P, P, each_lang, P]

    # 先找出原本的圖示和版本資料，等一下要拿掉
    old = []
    lib = k32.LoadLibraryExW(str(exe), None, 0x2)  # 只當成資料讀，不執行
    if not lib:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for kind in (RT_ICON, RT_GROUP_ICON, RT_VERSION):
            names = []
            k32.EnumResourceNamesW(lib, kind, each_name(lambda h, t, n, _: names.append(n) or True), None)
            for n in names:
                if (n or 0) >> 16:
                    raise OSError("沒看過的資源名稱")
                k32.EnumResourceLanguagesW(
                    lib, kind, n, each_lang(lambda h, t, nn, lang, _, kind=kind, n=n: old.append((kind, n, lang)) or True), None)
    finally:
        k32.FreeLibrary(lib)

    group, images = _icon(ico)
    new = [(RT_ICON, k + 1, 0, data) for k, data in enumerate(images)]
    new += [(RT_GROUP_ICON, 1, 0, group), (RT_VERSION, 1, 0, _version_info(version))]
    job = k32.BeginUpdateResourceW(str(exe), False)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    done = False
    try:
        for kind, name, lang in old:
            if not k32.UpdateResourceW(job, kind, name, lang, None, 0):
                raise ctypes.WinError(ctypes.get_last_error())
        for kind, name, lang, data in new:
            if not k32.UpdateResourceW(job, kind, name, lang, data, len(data)):
                raise ctypes.WinError(ctypes.get_last_error())
        done = True
    finally:
        if not k32.EndUpdateResourceW(job, not done) and done:
            raise ctypes.WinError(ctypes.get_last_error())


def make(base):
    """在 base（安裝版的 pythonw.exe）旁邊準備好「你說啥.exe」，回傳它的位置。已經做過就直接用。"""
    exe, mark = base.with_name(FILE_NAME + ".exe"), base.with_name(FILE_NAME + ".txt")
    ico = (APP_DIR / "icon.ico").read_bytes()
    version = (APP_DIR / "VERSION").read_text(encoding="utf-8").strip()
    source = base.read_bytes()
    key = hashlib.sha1(b"|".join([MAKER, version.encode(), ico, source])).hexdigest()
    if exe.is_file() and mark.is_file() and mark.read_text(encoding="utf-8").strip() == key:
        return exe
    tmp = base.with_name(f"{FILE_NAME}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(source)
        _write_resources(tmp, version, ico)
        os.replace(tmp, exe)
        mark.write_text(key, encoding="utf-8")
    except PermissionError:
        if not exe.is_file():  # 舊的正在使用中就先用舊的，下次再換
            raise
    finally:
        tmp.unlink(missing_ok=True)
    return exe


def _remove_old(base):
    """刪掉改名以前做的那一份。剛更新完可能還在使用中，刪不掉就下次再刪。"""
    for suffix in (".exe", ".txt"):
        try:
            base.with_name(OLD_NAME + suffix).unlink(missing_ok=True)
        except OSError:
            pass


def relaunch():
    """
    目前是用 pythonw.exe 開的，就改用「你說啥.exe」重新開啟同一個程式，然後結束自己。
    不是安裝版、或是做不到的話，直接返回，由目前這個繼續執行。
    """
    os.environ.pop("__PYVENV_LAUNCHER__", None)  # 已經用完了，不要傳給之後開的程式
    try:
        base = Path(sys._base_executable).resolve()
        # 只處理安裝資料夾裡自己的 Python，不碰使用者電腦上其他的
        if base.name.lower() != "pythonw.exe" or not base.is_relative_to(APP_DIR):
            return
        exe = make(base)
        _remove_old(base)
        env = {**os.environ, "__PYVENV_LAUNCHER__": sys.executable}  # 讓它知道要用哪一套元件
        child = subprocess.Popen([str(exe), *sys.argv], env=env, cwd=os.getcwd())
        try:
            failed = child.wait(timeout=2) != 0  # 一開就壞掉（例如被防毒軟體擋住）的話，還是自己來
        except subprocess.TimeoutExpired:
            failed = False
    except Exception:  # noqa: BLE001  只是名稱，失敗也不能影響開啟
        return
    if not failed:
        os._exit(0)
