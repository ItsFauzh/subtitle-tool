"""
重複的話只寫一次：「這裡 這裡 這裡」→「這裡」，「快點快點 我們走」→「快點 我們走」。

只看得到字幕的文字，所以寧可少合，也不要把意思合錯：
  - 一定要在詞和詞之間：「是不是不會」裡的「是不是不」不是重複。
  - 本來就要疊的不動：哈哈哈、謝謝、一個一個、左右左右、2020。
  - 前一段的結尾剛好是下一段的開頭也不動：「第一個叫做紅心 紅心就是…」是兩句話。
"""

import re

from segmenter import PARTICLES, _t2s, word_spans

NEAR = 1.0  # 同一個人的兩條一樣的字幕，中間停不到這麼多秒就合成一條
LONGEST = 10  # 重複的一段話最多幾個字
def _both(words):
    """繁體和簡體的寫法都算。"""
    return set(words) | {_t2s.convert(w) for w in words}


SOUNDS = _both("哈呵嘿嘻齁吼欸诶誒啊喔哦噢嗯呃唉哎耶嘩哇呀唷喲咦蛤嗚呼噗哼")  # 笑聲和語助詞：疊著寫才像
COUNTED = re.compile(r"(?:[一二兩两三四五六七八九十幾几半每]|\d+).")  # 一個一個、兩隻兩隻
DOUBLED = _both("研究 討論 考慮 休息 認識 商量 嘗試 準備 了解 觀察 打掃 整理 運動 介紹 意思 活動 收拾 BYE".split())  # 說兩次是另一種說法
ALWAYS = _both("左右 上下 前後 來回 咕嚕 叮咚 滴答 嘩啦".split())
MEANS_MORE = _both("不是 沒有 什麼".split())  # 後面直接接著別的字時意思會變：「沒有沒有人」不是「沒有人」
ASKING = re.compile(r"(.)[不沒没]\1")  # 有沒有、要不要：後面的「沒有」「不要」是回答


def _plain(s):
    return re.sub(r"[\s，。！？、,.!?~～…]", "", s).upper()


def _keep(unit, times):
    """這段話重複 times 次是不是本來就該這樣寫。"""
    u = _plain(unit)
    return (not u or set(u) <= SOUNDS or u.isdigit() or u in ALWAYS
            or times == 2 and (u in DOUBLED or bool(COUNTED.fullmatch(u))))


def _inside(s):
    """一段中間沒有停頓的話：「騙一下騙一下」→「騙一下」，「往下往下疊」→「往下疊」。"""
    edges, i, out = None, 0, ""
    while i < len(s):
        for n in range(2, min(LONGEST, (len(s) - i) // 2) + 1):
            unit, k = s[i:i + n], 1
            while s.startswith(unit, i + k * n):
                k += 1
            if k < 2:
                continue
            if unit.isascii() or len(set(unit)) == 1 or _keep(unit, k):  # 整串留著（咕嚕咕嚕咕嚕）
                out, i = out + s[i:i + k * n], i + k * n
                break
            end, rest = i + k * n, s[i + k * n:]
            if i or rest:  # 整段都是同一句話的話，不用管詞的邊界
                edges = edges or {x for span in word_spans(s) for x in span}
                if not all(i + j * n in edges for j in range(k + 1)):
                    continue
                if unit in MEANS_MORE and rest and rest[0] not in PARTICLES:
                    continue
            out, i = out + unit, end
            break
        else:
            out, i = out + s[i], i + 1
    return out


def _starts(a, b):
    """a 是 b 的開頭，而且切在詞和詞之間。"""
    return len(b) > len(a) and b.upper().startswith(a.upper()) and len(a) in {x for span in word_spans(b) for x in span}


def _ends(a, b):
    """b 是 a 的結尾，而且切在詞和詞之間。"""
    return (len(a) > len(b) and a.upper().endswith(b.upper()) and not ASKING.search(a)
            and len(a) - len(b) in {x for span in word_spans(a) for x in span})


def once(text):
    """一條字幕裡重複的話只留一次。"""
    parts = [_inside(p) for p in text.split()]
    i = 0
    while i < len(parts):  # 有停頓的：「等一下 等一下」、「OH MY GOD OH MY GOD」
        for n in range(1, (len(parts) - i) // 2 + 1):
            unit, k = [p.upper() for p in parts[i:i + n]], 1
            while [p.upper() for p in parts[i + k * n:i + (k + 1) * n]] == unit:
                k += 1
            if k > 1 and not _keep("".join(unit), k):
                del parts[i + n:i + k * n]
                break
        i += 1
    i = 0
    while i + 1 < len(parts):
        a, b = parts[i], parts[i + 1]
        if min(len(a), len(b)) < 2 or a.isascii() or b.isascii() or _keep(a, 2) or _keep(b, 2):
            i += 1
        elif _starts(a, b) and (a not in MEANS_MORE or b[len(a)] in PARTICLES):  # 「大家 大家小心點」
            del parts[i]
            i = max(0, i - 1)
        elif _ends(a, b) and b not in MEANS_MORE:  # 「我聽到了 聽到了」
            del parts[i + 1]
        else:
            i += 1
    return " ".join(parts)


def _key(text):
    """兩條字幕是不是同一句話。空的 = 不能合。"""
    u = _plain(text)
    return "" if _keep(u, 2) else u[0] if len(set(u)) == 1 else u


def merge(lines):
    """
    字幕裡重複的話只留一次；同一個人連著幾條都一樣的，合成一條蓋住整段時間。
    lines：[{"start", "end", "text", "spk"…}]，不會改到原本的，回傳新的（順序一樣）。
    """
    out, last = [], {}
    for x in sorted(({**x, "text": once(x["text"])} for x in lines), key=lambda x: x["start"]):
        p, key = last.get(x.get("spk")), _key(x["text"])
        if p and key and key == _key(p["text"]) and x["start"] - p["end"] < NEAR:
            p["end"] = max(p["end"], x["end"])
            if x.get("fixed"):
                p["fixed"] = p.get("fixed", []) + [f for f in x["fixed"] if f not in p.get("fixed", [])]
            continue
        out.append(x)
        last[x.get("spk")] = x
    for x in out:
        if x.get("fixed"):
            x["fixed"] = [f for f in x["fixed"] if f[0] in x["text"]]
            if not x["fixed"]:
                del x["fixed"]
    return out
