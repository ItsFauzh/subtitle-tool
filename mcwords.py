"""
麥塊詞彙優化：把聽錯的麥塊名詞換成正確的詞（詞庫的「麥塊詞彙優化」打開時才會用）。

  1. 固定的聽錯（minecraft/fixes.txt，例如 甘草捆 → 乾草捆）：直接換。
  2. 聽起來像麥塊名詞的（minecraft/names.txt）：把那一句重新聽一次，並告訴辨識模型可能是哪幾個詞，
     真的聽到那個詞才換。只看讀音就換的話，「時間」會變成「石劍」，所以一定要再聽一次。

換過的字會記住原本是什麼（Fixed），編輯器才能標出來、改回去。
"""

import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache

import jieba

from paths import APP_DIR
from segmenter import _t2s

DIR = APP_DIR / "minecraft"
HINTS = 4            # 重聽時最多給幾個提示
NEAR = 0.3           # 讀音差多少以內，值得重聽一次（0 是完全一樣）
RATE = 16000
CJK = r"[\u3400-\u9fff]"

# 只是語助詞、代名詞…：麥塊的名詞裡不會有，通常是切到半句話（「的木頭」不是「地獄磚」）
FUNC = set("的了嗎吧啊喔欸耶啦呢哇哦呀嘛是不也很就都還又才我你他她它牠們這那哪個有沒在會要可以能跟和被把讓給從到來去過說想看"
           "上下裡中先再太更最只後前什麼怎多少一")


class Fixed(str):
    """自動換過的字；was 是原本辨識出來的字。"""
    was = ""

    def __new__(cls, text, was):
        s = super().__new__(cls, text)
        s.was = was
        return s


def _read(name):
    try:
        lines = (DIR / name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.split() for ln in lines if ln.strip() and not ln.startswith("#")]


@lru_cache(None)
def names():
    """麥塊的名詞，玩家常講的在前面。"""
    return list(dict.fromkeys(w[0].replace("台", "臺") for w in _read("names.txt")))


def long_names():
    """三個字以上的名詞：斷句時不要切開（終界城、掠奪三…）。兩個字的太容易和一般的話混在一起。"""
    return [w for w in names() if len(w) >= 3]


@lru_cache(None)
def _tables():
    by_len, known = defaultdict(list), defaultdict(set)
    for w in names():
        known[len(w)].add(w)
        if len(w) >= 3 and re.fullmatch(CJK + "+", w):
            by_len[len(w)].append(w)
    direct, check = {}, defaultdict(list)
    for row in _read("fixes.txt"):
        if row[0] == "?" and len(row) == 3:
            check[row[1]].append(row[2])
        elif len(row) == 2:
            direct[row[0]] = row[1]
    return by_len, known, direct, check


# ---------------- 讀音有多像 ----------------
@lru_cache(None)
def _readings():
    out = defaultdict(list)
    for row in _read("pinyin.txt"):
        syllable, tone = row[0][:-1], row[0][-1]
        head = next((h for h in ("zh", "ch", "sh") if syllable.startswith(h)),
                    syllable[0] if syllable[0] in "bpmfdtnlgkhjqxrzcsyw" else "")
        for ch in row[1]:
            out[ch].append((head, syllable[len(head):], tone))
    return out


def _pairs(table):
    return {frozenset(k.split()): v for k, v in table.items()}


# 台灣口音常混在一起的音差最少（ㄓㄗ、ㄣㄥ、ㄋㄌ），其他是辨識模型容易搞混的
HEADS = _pairs({
    "zh z": .1, "ch c": .1, "sh s": .1, "n l": .2, "r l": .25, "f h": .25, "zh j": .45, "ch q": .45, "sh x": .4,
    "z j": .45, "c q": .45, "s x": .45, "b p": .4, "d t": .4, "g k": .4, "j q": .4, "zh ch": .4, "z c": .4,
    "y w": .6, "j x": .5, "q x": .5, "r y": .4, "zh r": .5})
TAILS = _pairs({
    "in ing": .08, "en eng": .08, "an ang": .2, "ian iang": .2, "uan uang": .2, "un ong": .4, "ie ian": .35, "e o": .3,
    "uo o": .1, "uo ou": .3, "e uo": .3, "ai ei": .35, "ao ou": .35, "i ü": .3, "ie üe": .3, "ue ie": .3, "iao ao": .25,
    "ia a": .25, "i ei": .4, "ui ei": .2, "un en": .25, "an ai": .4, "en an": .35, "u ü": .4, "ie an": .45,
    "iao iu": .35, "e en": .35, "eng ong": .25})


@lru_cache(None)
def _far(a, b):
    """兩個字的讀音差多少：0 是同一個字，同音不同字 0.01，完全不像接近 1。"""
    if a == b:
        return 0.0
    best = 1.0
    for h1, t1, n1 in _readings().get(a, ()):
        for h2, t2, n2 in _readings().get(b, ()):
            h = 0 if h1 == h2 else HEADS.get(frozenset((h1, h2)), .75)
            t = 0 if t1 == t2 else TAILS.get(frozenset((t1, t2)), .75)
            best = min(best, .5 * h + .5 * t + (.04 if n1 != n2 else 0) + .01)
    return best


# ---------------- 找出可疑的地方 ----------------
def _protected(text):
    """已經是正確名詞的那些字：不准動。"""
    known = _tables()[1]
    sizes, out, i = sorted(known, reverse=True), set(), 0
    while i < len(text):
        n = next((n for n in sizes if n > 1 and text[i:i + n] in known[n]), 0)
        out.update(range(i, i + n))
        i += n or 1
    return out


def _word_edges(text):
    simp = _t2s.convert(text)
    edges, pos = {0}, 0
    for w in jieba.cut(simp if len(simp) == len(text) else text, HMM=False):
        pos += len(w)
        edges.add(pos)
    return edges


def _ordinary(word):
    """這幾個字全部都是平常會講的詞。"""
    freq = jieba.dt.FREQ
    return all(len(w) > 1 and (freq.get(w) or 0) >= 30 for w in jieba.cut(_t2s.convert(word), HMM=False))


def suspects(text):
    """
    text（繁體）裡聽起來像麥塊名詞的地方：[(差多少, 開始, 結束, 可能的詞), ...]，越像的在前面。
    """
    by_len, known, _, check = _tables()
    safe = edges = None
    out = []
    for wrong, rights in check.items():
        for m in re.finditer(re.escape(wrong), text):
            out += [(0.0, m.start(), m.end(), r) for r in rights]
    for run in re.finditer(CJK + "{3,}", text):
        chars = run.group()
        for n, terms in by_len.items():
            for i in range(len(chars) - n + 1):
                w = chars[i:i + n]
                if w in known[n]:
                    continue
                for term in terms:
                    if _far(w[0], term[0]) > .6:
                        continue
                    far = [_far(a, b) for a, b in zip(w, term)]
                    score = sum(far) / n
                    if score > NEAR or max(far) > .8:
                        continue
                    if safe is None:
                        safe, edges = _protected(text), _word_edges(text)
                    a, b = run.start() + i, run.start() + i + n
                    changed = [k for k in range(n) if w[k] != term[k]]
                    if any(a + k in safe for k in changed) or (score > .05 and any(w[k] in FUNC for k in changed)):
                        continue
                    whole = a in edges and b in edges
                    if not whole and score > .05:
                        continue  # 切到半個詞，讀音又不是很像
                    if len(changed) == n and score > .15:
                        continue
                    # 「岩漿吃」是正確的名詞多一個字，不是「岩漿池」：除非那個字幾乎同音，而且自己是一個詞
                    if (w[:-1] in known[n - 1] or w[1:] in known[n - 1]) and not (whole and max(far) <= .1):
                        continue
                    if score > .06 and _ordinary(w):
                        continue  # 本來就是平常會講的話（海豚游泳），要幾乎同音才懷疑
                    out.append((round(score, 3), a, b, term))
    return sorted(out)


def _swap(words, spots):
    """把 words（[(文字, 開始, 結束), ...]）裡的幾個地方換掉。spots：[(從第幾個字, 到第幾個字, 新的詞), ...]。"""
    cuts = sorted({k for a, b, _ in spots for k in (a, b)})
    out, pos = [], 0
    for w, s, e in words:
        marks = [0, *(c - pos for c in cuts if pos < c < pos + len(w)), len(w)]
        for i, j in zip(marks, marks[1:]):
            t0, t1 = (s + (e - s) * k / max(1, len(w)) for k in (i, j))
            part = w if j - i == len(w) else w[i:j]
            spot = next((x for x in spots if x[0] <= pos + i < x[1]), None)
            if spot is None or not w:
                out.append((part, t0, t1))
                continue
            was = getattr(part, "was", part)  # 換了兩次的話，記最早的那個
            if pos + i == spot[0]:
                out.append((Fixed(spot[2], was), t0, t1))
            else:  # 被換掉的詞的後半段
                new, start, _ = out[-1]
                out[-1] = (Fixed(new, new.was + was), start, t1)
        pos += len(w)
    return out


def _plain(text):
    return re.sub(r"[\W_]+", "", text.replace("台", "臺"))


def correct(words, listen, learn=lambda terms: None, allows=lambda text, a, b, term: True):
    """
    修正一句話。words：[(文字, 開始, 結束), ...]（繁體）。
    listen(開始秒, 結束秒, 提示的詞) → 重新聽一次的文字；learn(詞)：告訴斷詞字典這些詞不要切開。
    allows(整句, 開始, 結束, 詞)：有逐字稿的時候，稿子同不同意這裡換成這個詞。
    """
    direct = _tables()[2]
    text = "".join(w for w, _, _ in words)
    edges, spots = _word_edges(text), []
    for wrong in sorted(direct, key=len, reverse=True):
        for m in re.finditer(re.escape(wrong), text):
            a, b = m.span()
            whole = a in edges and b in edges  # 「裝滿冰塊」裡的「滿冰」不是「蠻兵」
            if (whole or len(wrong) > 2 and not _cuts_word(text, edges, a, b)) and not _overlap(spots, a, b) and \
                    allows(text, a, b, direct[wrong]):
                spots.append((a, b, direct[wrong]))
    if spots:
        words = _swap(words, spots)
        text = "".join(w for w, _, _ in words)

    found = [x for x in suspects(text) if allows(text, *x[1:])]
    if found:
        hints = list(dict.fromkeys(term for *_, term in found))[:HINTS]
        heard = _plain(listen(words[0][1], words[-1][2], hints))
        spots = []
        for _, a, b, term in found:
            if term not in heard or term in text or _overlap(spots, a, b):
                continue
            rest, other = _plain(text[:a] + text[b:]), heard.replace(term, "", 1)
            if len(rest) >= 4 and SequenceMatcher(None, rest, other, autojunk=False).ratio() < .5:
                continue  # 整句都聽成別的，不能信
            spots.append((a, b, term))
        if spots:
            words = _swap(words, spots)
    learn([str(w) for w, _, _ in words if isinstance(w, Fixed)])
    return words


def _cuts_word(text, edges, a, b):
    """頭或尾切在一個平常的詞中間：「很相似目前」裡的「相似目」不是「相思木」。"""
    for p in (a, b):
        if p not in edges:
            lo, hi = max(e for e in edges if e < p), min(e for e in edges if e > p)
            if hi - lo > 1 and _ordinary(text[lo:hi]):
                return True
    return False


def _overlap(spots, a, b):
    return any(a < y and b > x for x, y, _ in spots)

