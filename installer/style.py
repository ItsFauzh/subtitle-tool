"""做安裝程式的配色檔：把 Inno Setup 內建的深色樣式，換成和字幕產生器一樣的顏色。

用法：python installer/style.py <Inno Setup 的資料夾> <輸出的 .vsf>（build.ps1 會自動執行）
樣式是 Inno Setup 附的，所以產生的檔案不放進 git。樣式檔 = 標頭 + zlib 壓縮的內容（圖集、元件清單、顏色表）。
這裡只在原本的位置改顏色，不增減任何東西；格式和預期的不一樣就會停下來，不會做出壞掉的安裝程式。
"""
import ctypes
import re
import struct
import sys
import zlib
from pathlib import Path

HEAD = b"VCL_STYLE 2.0"
BG, PANEL, FIELD, HOVER, GROOVE = (19, 20, 22), (26, 27, 30), (36, 38, 41), (45, 47, 51), (58, 60, 65)
TEXT, DIM, SOLID, KNOB, ONSOLID, LINE = (237, 237, 240), (139, 141, 148), (233, 234, 237), (201, 203, 209), (23, 24, 26), (42, 43, 46)


def builtin_style(folder):
    """取出內建的深色樣式（在 SetupCustomStyle.e32 的資源裡）"""
    k = ctypes.WinDLL("kernel32")
    for name, args in (("LoadLibraryExW", "wpi"), ("FindResourceW", "pww"), ("LoadResource", "pp"), ("LockResource", "p"), ("SizeofResource", "pp")):
        f = getattr(k, name)
        f.argtypes = [{"w": ctypes.c_wchar_p, "p": ctypes.c_void_p, "i": ctypes.c_uint32}[c] for c in args]
        f.restype = ctypes.c_uint32 if name == "SizeofResource" else ctypes.c_void_p
    exe = k.LoadLibraryExW(str(Path(folder) / "SetupCustomStyle.e32"), None, 2)   # 2 = 只當成資料讀，不執行
    res = exe and k.FindResourceW(exe, "WINDOWSMODERNDARK", "VCLSTYLE")
    assert res, "找不到 Inno Setup 內建的深色樣式，請更新到 6.7 以上"
    return ctypes.string_at(k.LockResource(k.LoadResource(exe, res)), k.SizeofResource(exe, res))


class Reader:
    def __init__(self, data, pos):
        self.d, self.o = data, pos

    def num(self, f):
        v = struct.unpack_from("<" + f, self.d, self.o)[0]
        self.o += struct.calcsize(f)
        return v

    def wide(self):
        n = self.num("I")
        self.o += 2 * n
        return bytes(self.d[self.o - 2 * n:self.o]).decode("utf-16le")

    def short(self):
        n = self.num("B")
        self.o += n
        return bytes(self.d[self.o - n:self.o]).decode("latin1")

    def value(self):   # Delphi 元件的屬性值
        t = self.num("B")
        if t in (2, 3, 4):
            return self.num("bhi"[t - 2])
        if t in (6, 7):
            return self.short()
        if t in (8, 9):
            return t == 9
        if t == 10:
            n = self.num("I")
            self.o += n
            return self.o - n
        if t == 11:
            while self.short():
                pass
            return None
        raise ValueError(f"看不懂的屬性類型 {t}")

    def objects(self, path=""):
        """元件清單：一個一個傳回（名稱, 屬性）"""
        for _ in range(self.num("I") & 0xFFFF):
            self.wide()
            size, start = self.num("I"), self.o + 4
            assert self.d[self.o:self.o + 4] == b"TPF0"
            self.o += 4
            self.short()
            name, props = path + self.short(), {}
            while self.d[self.o]:
                key = self.short()
                props[key] = self.value()
            self.o += 2
            end = self.o
            assert end - start + 4 == size
            yield name, props
            yield from Reader(self.d, props["Objects"]).objects(name + "/")
            self.o = end


def neutral(v):
    """原本的灰階 → 新設計的灰階（中間的用比例算）"""
    steps = [(0, (0, 0, 0)), (0x1D, BG), (0x1F, PANEL), (0x27, BG), (0x2B, BG), (0x37, FIELD), (0x3A, LINE), (0x43, HOVER),
             (0x4A, GROOVE), (0x85, (92, 94, 100)), (0x9A, DIM), (0xFF, TEXT)]
    for (a, x), (b, y) in zip(steps, steps[1:]):
        if v <= b:
            return tuple(round(p + (q - p) * (v - a) / (b - a)) for p, q in zip(x, y))


def recolor(r, g, b):
    if max(r, g, b) - min(r, g, b) < 12:
        return neutral((r + g + b) // 3)
    if r > b:          # 關閉按鈕的紅色不變
        return r, g, b
    if b - r > 190 and g < 140:   # 選取的深藍
        return GROOVE
    t = min(1, (b - 29) / 220)    # 勾選框的淺藍；勾的邊緣是深色和淺藍混在一起的，照比例混
    return tuple(round(p + (q - p) * t) for p, q in zip(ONSOLID, KNOB))


def main(folder, out):
    src = builtin_style(folder)
    assert src.startswith(HEAD), "Inno Setup 的樣式檔格式不一樣了"
    d = bytearray(zlib.decompress(src[len(HEAD):]))
    r = Reader(d, d.index(b"MasterStyle\r\n") + 13)
    pics, done = {}, {}
    for _ in range(r.num("I")):
        name, w, h = r.wide(), r.num("I"), r.num("I")
        pics[name] = (w, h, r.o)
        r.o += w * h * 4 + 2
    # 1. 整張圖集換色（像素是 BGRA，顏色已經先乘過透明度）
    for w, h, o in pics.values():
        for i in range(o, o + w * h * 4, 4):
            px = bytes(d[i:i + 4])
            if px[3]:
                if px not in done:
                    a = px[3]
                    c = recolor(*(min(255, round(v * 255 / a)) for v in (px[2], px[1], px[0])))
                    done[px] = bytes(round(v * a / 255) for v in (c[2], c[1], c[0])) + px[3:]
                d[i:i + 4] = done[px]
    parts = dict(r.objects())

    # 2. 重畫按鈕、進度條
    def paint(part, key, color, radius=0, alpha=1.0, inset=0):
        p = parts[part]
        w, h, o = pics[p[key + ".Name"]]
        x0, y0, x1, y1 = (p[f"{key}.{side}"] for side in ("Left", "Top", "Right", "Bottom"))
        x0, y0, x1, y1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
        for y in range(y0, y1):
            for x in range(x0, x1):
                hit = 0
                for sy in range(8):       # 圓角的邊緣要平滑
                    for sx in range(8):
                        px, py = x + (sx + .5) / 8, y + (sy + .5) / 8
                        cx, cy = min(max(px, x0 + radius), x1 - radius), min(max(py, y0 + radius), y1 - radius)
                        hit += (px - cx) ** 2 + (py - cy) ** 2 <= radius * radius
                a = alpha * hit / 64
                i = o + ((h - 1 - y) * w + x) * 4
                d[i:i + 4] = bytes(round(v * a) for v in (color[2], color[1], color[0], 255))
    for key, color, alpha in (("Bitmap", FIELD, 1), ("BitmapHot", (255, 255, 255), 1), ("BitmapFocused", SOLID, 1),
                              ("BitmapPressed", KNOB, 1), ("BitmapDisabled", FIELD, .5)):
        paint("Button/Face", key, color, 7, alpha)
    paint("ProgressBar/Frame", "Bitmap", BG)      # 底和前景一樣高：前景會往內縮 1 點，底也跟著縮
    paint("ProgressBar/Frame", "Bitmap", GROOVE, inset=1)
    paint("ProgressBar/BarHorz", "Bitmap", SOLID)

    # 3. 顏色表：名稱 : 值，用一樣的長度蓋過去
    tail = r.o

    def put(name, value):
        w = lambda t: struct.pack("<I", len(t)) + t.encode("utf-16le")
        i = d.index(w(name) + w(":"), tail) + len(w(name) + w(":"))
        old = bytes(d[i + 4:i + 4 + 2 * struct.unpack_from("<I", d, i)[0]]).decode("utf-16le")
        new = value(old)
        assert len(new) == len(old), (name, old, new)
        d[i + 4:i + 4 + 2 * len(new)] = new.encode("utf-16le")
    def table(name, c):
        put(name, lambda old: f"$00{c[2]:02X}{c[1]:02X}{c[0]:02X}")
    def font(name, c):
        put(name, lambda old: re.sub(r"\d{1,3},\d{1,3},\d{1,3}$", ",".join(f"{v:03}" for v in c), old))
    for color, names in ((BG, "CategoryButtons CategoryPanelGroup GenericBackground Panel PanelDisabled Window Splitter clBtnFace clMenu clScrollBar clActiveCaption "
                              "clInactiveCaption cl3DDkShadow cl3DLight GenericGradientBase GenericGradientEnd ToolBarGradientBase ToolBarGradientEnd"),
                         (PANEL, "ComboBox ComboBoxDisabled Edit EditDisabled Grid ListBox ListBoxDisabled ListView TreeView HintGradientBase HintGradientEnd clInfoBk clWindow"),
                         (LINE, "Border clActiveBorder clInactiveBorder clBtnShadow clWindowFrame"),
                         (FIELD, "ButtonNormal ButtonDisabled AlternatingRowBackground"), (GROOVE, "ButtonFocused FocusEffect clHighlight clBtnHighlight"),
                         ((255, 255, 255), "ButtonHot"), (KNOB, "ButtonPressed")):
        for name in names.split():
            table(name, color)
    for name in "ButtonTextPressed ButtonTextHot ButtonTextFocused".split():
        font(name, ONSOLID)
    for name in ("ButtonTextNormal CaptionTextNormal StaticTextNormal StaticTextHot StaticTextFocused PanelTextNormal CheckBoxTextNormal CheckBoxTextPressed CheckBoxTextHot "
                 "CheckBoxTextFocused WindowTextNormal EditBoxTextNormal EditBoxTextFocused EditBoxTextHot ListItemTextNormal ListItemTextHot TreeItemTextNormal").split():
        font(name, TEXT)
    font("CaptionTextInactive", DIM)
    # 標明這是改過的版本（名稱長度要一樣）
    old, new = ("Windows11 Modern Dark".encode("utf-16le"), "SubtitleTool (edited)".encode("utf-16le"))
    assert d.count(old) == 1 and len(old) == len(new)
    d = d.replace(old, new)
    Path(out).write_bytes(HEAD + zlib.compress(bytes(d), 9))


if __name__ == "__main__":
    main(*sys.argv[1:3])
