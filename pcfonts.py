"""找出電腦裡哪些字型適合寫繁體中文。

判斷方式（讀字型檔本身，不看名稱）：
  1. 字型標明支援繁體中文（OS/2 表的 Big5 標記），或有繁體中文名稱、又沒有標明是簡體或日文字型
  2. Big5 的 5,401 個常用字至少有 98.5%，而且常用的口語字（欸、喔、齁…）一個都不能少
簡體字型就算寫得出繁體字，有些字的寫法也不一樣（例如「骨」），所以不列；日文、韓文字型會缺字。
"""
import os
import re
import struct

TW, EN = 0x404, 0x409
MUST = {ord(c) for c in "欸喔哇啊囉嗎吧咧齁耶蛤噢裡麼讓說這們"}
ENOUGH = 0.985
OTHER = re.compile(r"\b(SC|CN|JP|J|KR|K)$")  # 名稱最後標明是其他地區的版本
_cache = {}  # (檔案, 修改時間, 大小) → 這個檔案裡可以用的字型


def _common():
    out = set()
    for hi in range(0xA4, 0xC7):
        for lo in (*range(0x40, 0x7F), *range(0xA1, 0xFF)):
            if hi == 0xC6 and lo > 0x7E:
                break
            try:
                out.add(ord(bytes((hi, lo)).decode("big5")))
            except UnicodeDecodeError:
                pass
    return out


COMMON = _common()
SIMPLE = {ord(bytes((hi, lo)).decode("gb2312")) for hi in range(0xB0, 0xD8) for lo in range(0xA1, 0xFF if hi < 0xD7 else 0xFA)}  # 簡體的 3,755 個常用字


def _simple(have):
    """寫不寫得出簡體字。"""
    return len(SIMPLE & have) >= len(SIMPLE) * ENOUGH


def _files():
    """登錄檔裡登記的字型檔（包含只裝給目前使用者的）。"""
    try:
        import winreg
    except ImportError:
        return []
    out = set()
    base = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    path = os.path.join(base, str(winreg.EnumValue(k, i)[1]))
                    if path.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                        out.add(os.path.normcase(path))
        except OSError:
            pass
    return sorted(out)


def _tables(f):
    """檔案裡的每一個字型（.ttc 一個檔案有好幾個）：回傳讀某個表的函式。"""
    head, starts = f.read(12), (0,)
    if head[:4] == b"ttcf":
        n = struct.unpack(">I", head[8:12])[0]
        starts = struct.unpack(f">{n}I", f.read(4 * n))
    for start in starts:
        f.seek(start)
        n, where = struct.unpack(">H", f.read(12)[4:6])[0], {}
        for _ in range(n):
            tag, _, offset, size = struct.unpack(">4sIII", f.read(16))
            where[tag] = offset, size

        def table(tag, where=where):
            if tag not in where:
                return b""
            f.seek(where[tag][0])
            return f.read(where[tag][1])
        yield table


def _chars(cmap):
    """這個字型有哪些字。"""
    best = None
    for i in range(struct.unpack(">H", cmap[2:4])[0]):
        plat, enc, at = struct.unpack(">HHI", cmap[4 + 8 * i:12 + 8 * i])
        kind = struct.unpack(">H", cmap[at:at + 2])[0]
        if kind in (4, 12) and (plat == 0 or (plat == 3 and enc in (1, 10))) and (best is None or kind > best[0]):
            best = kind, at
    if best is None:
        return set()
    kind, at = best
    out = set()
    if kind == 12:
        for i in range(struct.unpack(">I", cmap[at + 12:at + 16])[0]):
            a, b = struct.unpack(">II", cmap[at + 16 + 12 * i:at + 24 + 12 * i])
            out.update(range(a, min(b, 0x3FFFF) + 1))
    else:
        n = struct.unpack(">H", cmap[at + 6:at + 8])[0] // 2
        ends = struct.unpack(f">{n}H", cmap[at + 14:at + 14 + 2 * n])
        begins = struct.unpack(f">{n}H", cmap[at + 16 + 2 * n:at + 16 + 4 * n])
        for a, b in zip(begins, ends):
            out.update(range(a, b + 1))
    return out


def _names(table):
    """字型的各種名稱：{(第幾種, 語言): 文字}。1 家族、4 全名、6 PostScript 名稱、16 完整的家族名稱。"""
    n, base = struct.unpack(">HH", table[2:6])
    out = {}
    for i in range(n):
        plat, _, lang, which, size, at = struct.unpack(">6H", table[6 + 12 * i:18 + 12 * i])
        if plat == 3 and which in (1, 4, 6, 16):
            out[which, lang] = table[base + at:base + at + size].decode("utf-16-be", "replace").strip("\0 ")
    return out


def _weights(fvar):
    """可變字型（一個檔案有各種粗細）最細到最粗；不是的話回傳 None。"""
    if len(fvar) < 16:
        return None
    at, _, count, size = struct.unpack(">4H", fvar[4:12])
    for i in range(count):
        tag, low, _, high = struct.unpack(">4s3i", fvar[at + size * i:at + size * i + 16])
        if tag == b"wght":
            return low / 65536, high / 65536
    return None


def _look(path):
    """一個字型檔裡，適合繁體中文的字型。"""
    out = []
    with open(path, "rb") as f:
        for table in _tables(f):
            os2 = table(b"OS/2")
            if len(os2) < 82:
                continue
            weight = struct.unpack(">H", os2[4:6])[0]
            italic = struct.unpack(">H", os2[62:64])[0] & 1
            pages = struct.unpack(">I", os2[78:82])[0]
            jp, gb, big5 = (pages >> b & 1 for b in (17, 18, 20))
            names = _names(table(b"name"))
            family = names.get((16, EN)) or names.get((1, EN)) or next((v for (k, _), v in names.items() if k == 1), "")
            chinese = names.get((16, TW)) or names.get((1, TW))
            if italic or not family or family.endswith(" UI") or OTHER.search(family):
                continue  # 「… UI」是同一個字型的選單版本
            if not big5 and not (chinese and not gb and not jp):
                continue
            have = _chars(table(b"cmap"))
            if MUST - have or len(COMMON & have) < len(COMMON) * ENOUGH:
                continue
            full = names.get((4, EN)) or names.get((6, EN)) or next((v for (k, _), v in names.items() if k == 4), "")
            one = {"family": family, "label": chinese or family, "full": full, "ps": names.get((6, EN), ""),
                   "simple": _simple(have)}
            span = _weights(table(b"fvar"))
            if span:
                out += [{**one, "weight": w, "variable": True} for w in (400, 700, 900) if span[0] <= w <= span[1]]
            else:
                out.append({**one, "weight": max(1, min(1000, weight)), "variable": False})
    return out


WEIGHTS = {"thin": 100, "light": 300, "regular": 400, "medium": 500, "bold": 700, "black": 900}
CALLED = {"Microsoft YaHei": "微軟雅黑", "Microsoft YaHei UI": "微軟雅黑 UI"}  # 沒有繁體名稱，但大家都這樣叫的


def find(names):
    """用 PostScript 名稱找電腦裡的字型，不管適不適合繁體中文（匯入的 Premiere 樣式指定的）。格式和 scan 一樣。"""
    want, out = {n.lower(): n for n in names if n}, []
    for path in _files() if want else []:
        try:
            with open(path, "rb") as f:
                for table in _tables(f):
                    n = _names(table(b"name"))
                    ps = (n.get((6, EN)) or "").lower()
                    span = _weights(table(b"fvar")) if any(w.split("-")[0] == ps.split("-")[0] for w in want) else None
                    for w in [w for w in want if w == ps or (span and w.split("-")[0] == ps.split("-")[0])]:
                        family = n.get((16, EN)) or n.get((1, EN)) or ps
                        weight = WEIGHTS.get(w.split("-")[-1], 400) if span else struct.unpack(">H", table(b"OS/2")[4:6])[0]
                        out.append({"family": family, "label": n.get((16, TW)) or n.get((1, TW)) or CALLED.get(family, family),
                                    "full": n.get((4, EN)) or want[w], "ps": want.pop(w),
                                    "weight": max(1, min(1000, weight)), "variable": bool(span),
                                    "simple": _simple(_chars(table(b"cmap") or bytes(4)))})
        except (OSError, struct.error, IndexError, ValueError):
            continue
    return out


def scan(files=None):
    """電腦裡適合繁體中文的字型：[{family, label, full, ps, weight, variable, simple}, ...]。讀過的檔案會記住。"""
    out, seen = [], set()
    for path in _files() if files is None else files:
        try:
            st = os.stat(path)
            key = path, st.st_mtime_ns, st.st_size
            if key not in _cache:
                _cache[key] = _look(path)
            found = _cache[key]
        except (OSError, struct.error, IndexError, ValueError):
            continue  # 檔案不見了、壞掉、或格式很特別：跳過這一個
        for f in found:
            k = f["full"], f["weight"]
            if f["full"] and k not in seen:
                seen.add(k)
                out.append(f)
    return sorted(out, key=lambda f: (f["label"], f["weight"]))
