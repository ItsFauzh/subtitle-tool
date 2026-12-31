"""讀 Premiere 匯出的文字樣式（.prtextstyle）。只讀，不會改到檔案。

檔案是 XML，文字的設定在「源文字」參數裡：base64 編碼的 FlatBuffer。等於預設值的欄位 Premiere 不會寫。
下面的欄位編號和預設值是拿 Premiere 專案和它自己算好的預覽畫面對照出來的（2023 到 2025 版）。
"""

import base64
import gzip
import math
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

MAGIC = b"\x44\x33\x22\x11"
KNOWN = {0, 1, 2, 4, 5, 6, 17, 20, 21, 23, 24}  # 每段文字的設定裡，看得懂的欄位
OUTSIDE = {0: 0.5, 1: 0.0, 2: 1.0}  # 外框的位置：置中（一半在外面）、內側、外側


class _Table:
    """FlatBuffer 裡的一張表。"""

    def __init__(self, data, at):
        self.b, self.at = data, at
        v = at - self._read("<i", at)
        self.where = [self._read("<H", v + 4 + 2 * i) for i in range((self._read("<H", v) - 4) // 2)]

    def _read(self, kind, at):
        if at < 0:
            raise ValueError
        return struct.unpack_from(kind, self.b, at)[0]

    def has(self, i):
        return i < len(self.where) and self.where[i] > 0

    def get(self, i, kind, default):
        return self._read(kind, self.at + self.where[i]) if self.has(i) else default

    def num(self, i, default=0.0):
        v = self.get(i, "<f", default)
        return v if math.isfinite(v) else default

    def table(self, i):
        p = self.at + self.where[i] if self.has(i) else 0
        return _Table(self.b, p + self._read("<I", p)) if p else None

    def items(self, i):
        """清單裡每一項的位置。"""
        if not self.has(i):
            return []
        p = self.at + self.where[i]
        p += self._read("<I", p)
        return [p + 4 + 4 * k + self._read("<I", p + 4 + 4 * k) for k in range(min(64, self._read("<I", p)))]

    def text(self, at):
        return self.b[at + 4:at + 4 + self._read("<I", at)].decode("utf-8", "replace")


def _color(t, default="#ffffff"):
    return "#" + "".join(f"{t.get(i, '<B', 255):02x}" for i in range(3)) if t else default


def _outline(t, color, width, kind):
    """一層外框：顏色，和在字外面有多寬。"""
    return {"color": _color(t.table(color)), "w": t.num(width, 1.0) * OUTSIDE.get(t.get(kind, "<I", 0), 0.5)}


def _decode(data):
    doc = _Table(data, struct.unpack_from("<I", data, 0)[0]).table(0)
    fonts = [doc.text(at) for at in doc.items(1)]
    run = _Table(data, doc.items(0)[0]).table(1)
    left = []  # 帶不進來的設定，要告訴使用者
    if any(run.has(i) for i in range(len(run.where)) if i not in KNOWN):
        left.append("字距之類的其他設定")
    font = run.get(0, "<I", 0)
    out = {"font": fonts[font] if font < len(fonts) else "", "px": run.num(1, 100.0),
           "fill": _color(run.table(2)), "fill2": "", "shadow": None, "bar": None}

    if not 1 <= out["px"] <= 4000:
        raise ValueError

    stops = [_Table(data, at) for at in run.table(21).items(1)] if run.get(20, "<I", 0) and run.has(21) else []
    if stops:  # 漸層：取頭尾兩個顏色
        stops.sort(key=lambda s: s.num(1))
        out["fill"], out["fill2"] = _color(stops[0].table(0)), _color(stops[-1].table(0))
        left.append("漸層的角度" + ("和中間的顏色" if len(stops) > 2 else ""))

    lines = [_outline(run, 4, 6, 24)] if run.get(5, "<B", 0) else []
    lines += [_outline(t, 0, 2, 3) for t in (_Table(data, at) for at in run.items(17)) if t.get(1, "<B", 0)]
    if any(x["w"] <= 0 for x in lines):
        left.append("內側的外框")
    lines = [x for x in lines if x["w"] > 0]
    if len(lines) > 2:
        left.append("第三層以後的外框")
    out["lines"] = lines[:2]
    out["join"] = "round" if doc.get(30, "<I", 0) else "miter"  # 外框的邊角：Premiere 沒有另外設定就是尖的

    if doc.get(11, "<B", 0):
        a = math.radians(doc.num(13, 135.0))  # 0 度往上，順時針
        d = doc.num(14, 7.0)
        out["shadow"] = {"color": _color(doc.table(10), "#000000"), "opacity": doc.num(12, 75.0) / 100,
                         "x": round(math.sin(a) * d, 3), "y": round(-math.cos(a) * d, 3),
                         "grow": doc.num(15) / 2, "blur": doc.num(16, 40.0)}
    if doc.get(18, "<B", 0):
        out["bar"] = {"color": _color(doc.table(17), "#000000"), "opacity": doc.num(19, 75.0) / 100}
        left.append("底色的範圍")
    out["left"] = left
    return out


def read(path):
    """檔案裡的文字樣式：[{name, font（PostScript 名稱）, px, fill, …}, ...]。長度的單位都是像素。"""
    p = Path(path)
    if p.suffix.lower() != ".prtextstyle":
        raise ValueError("只能匯入 .prtextstyle 檔")
    if not p.is_file():
        raise ValueError("找不到檔案")
    out = []
    try:
        data = p.read_bytes()
        root = ET.fromstring(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)
        objects = {o.get("ObjectID"): o for o in root if o.get("ObjectID")}
        for item in root.iter("StyleProjectItem"):
            comp = objects.get(item.find("Component").get("ObjectRef"))
            for ref in comp.iter("Param"):
                value = objects[ref.get("ObjectRef")].find("StartKeyframeValue")
                blob = base64.b64decode(value.text or "") if value is not None else b""
                if blob[8:12] == MAGIC:
                    out.append({"name": (item.findtext(".//Name") or p.stem).strip()[:40], **_decode(blob[12:])})
                    break
    except (OSError, EOFError, ET.ParseError, struct.error, ValueError, KeyError, IndexError, AttributeError) as e:
        raise ValueError("讀不懂這個樣式檔，可能是比較新或比較舊的 Premiere 存的") from e
    if not out:
        raise ValueError("這個檔案裡沒有文字樣式")
    return out
