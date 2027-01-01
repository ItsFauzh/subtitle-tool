"""
把 Whisper 辨識出的字（附時間）組成適合當字幕的短句。

規則：
  1. 明顯的停頓（≥ 0.5 秒）或句號、問號一定換行。停頓是用實際的聲音量的（見 aligner.py）。
  2. 只在「詞和詞之間」換行（用 jieba 斷詞），不會把「西瓜」切成「西 / 瓜」。
  3. 每個可以換行的位置都打分數：停頓越長、有逗號、前面是「喔、吧、啦」這類句尾詞、
     後面是「然後、但是、所以」這類接續詞，分數就越高。
  4. 用動態規劃找出整段最好的切法：每行不超過字數上限，盡量少出現只有一兩個字的行。

有智慧斷句（smart_break.py）的結果時，第 3 點的分數改成主要看「語意上這裡是不是講完了」。

斷句方式有兩種：LineBuilder（句首的「哇、欸、OK」可以自己一句）、FlowBuilder（一口氣一句，預設）。
"""

import copy
import math
import re

import jieba
from opencc import OpenCC

jieba.setLogLevel(60)
_t2s = OpenCC("t2s")  # jieba 的詞典是簡體，先轉成簡體再斷詞（字數不變）

LONG_GAP = 1.0      # 停頓超過這麼多秒，很適合換行（除非剛好在一個詞的中間）
NAME_GAP = 2.5      # 詞庫裡的名詞（岩漿）中間要停超過這麼多秒才切開：多半是字的時間沒對準
PAUSE_BOUND = 0.6   # 停頓超過這麼多秒，就算在詞中間也允許換行（但會扣分）
EMIT_AT = 48        # 累積到這麼多字，就先輸出前面已經確定的字幕行
OVERFLOW = 2        # 為了不切壞句子，允許稍微超過字數上限幾個字

PARTICLES = set("喔哦噢吧啦呢嗎吗啊呀欸耶齁唷嘛囉咧哇")
BAD_END = set("的跟和與与在把被給给對对從从向是很讓让")  # 不適合放在行尾的字
BAD_START = set("的了著着過过們们得地個个子")               # 不適合放在行首的字
CONNECTIVES = ("然後", "然后", "但是", "可是", "所以", "因為", "因为", "而且", "不然", "結果", "结果",
               "如果", "還是", "还是", "那麼", "那么", "接著", "接着", "其實", "其实", "不過", "不过",
               "反正", "總之", "总之", "接下來", "接下来", "另外", "像是", "比如", "於是", "于是")
# 後面一定還有話的詞：不要自己留在行尾（「應該要放個計時器我／現在有點怕」）
DANGLING = ("我們", "我们", "你們", "你们", "他們", "他们", "我", "你", "他", "她", "它", "那", "這", "这", "就", "也", "都", "又",
            "還", "还", "要", "會", "会", "想", "用", "是因為", "是因为", "就是", "一個", "一个", "應該", "应该", "可能", "已經", "已经", "但", "而", "才", "每", "大概", "還有", "还有", "不是", "是") + CONNECTIVES
UNITS = set("月日年分秒點点個个隻只次塊块號号人天小集萬万千百元名週周歲岁級级步格條条張张度倍支把種种組组")  # 數字後面的單位
HARD_PUNCT = set("。？！?!.")
SOFT_PUNCT = set("，、；：,;:…")
KEEP_PUNCT = {"?": "？", "!": "！", "？": "？", "！": "！"}
SEM_SURE = 0.3                   # 智慧斷句：機率超過這麼多，就算是可以斷的地方
SEM_END, SEM_COMMA = 24.0, 9.0   # 智慧斷句：句尾、句中停頓的分數
FLASH = 30.0                     # 智慧斷句：一閃而過的行要扣多少分
# 語助詞自己一句：單獨喊出來，或在一句話開頭的時候（「哇」／「這片村莊也太大了吧」）。
# 在句尾的（「好像是欸」、「走開喔」）是跟著前面講的，留在原本那句。
EXCLAIM = ("我的天啊", "我的天哪", "我的天", "天啊", "天哪", "哇塞", "哇噻", "哇靠", "哇哦", "哇喔", "哇", "唉唷", "哎唷", "唉呦", "哎呦",
           "唉呀", "哎呀", "喔唷", "蛤", "咦", "oh my god", "oh my gosh", "oh my jesus", "oh my", "omg", "wow")
REPLIES = ("ok", "okay", "nice")  # 也會當成句子的一部分（「這邊 OK」），只有停頓不算，要真的是一句話的開頭
MAYBE_TAIL = ("欸", "诶", "喔", "哦", "噢", "啊", "呃", "嗯", "嘿", "齁")  # 也常常放在句尾，要更確定是開頭才分開
SOLO = sorted(((re.findall(r"[a-z]+|[^ ]", w), w) for w in EXCLAIM + REPLIES + MAYBE_TAIL), key=lambda x: -len(x[0]))
TOKEN_RE = re.compile(r"\s+|[A-Za-z0-9'’]+(?:\.\d+)?|.", re.S)


_added_words = set()
_phrases = set()  # 詞庫裡有英文的詞（方塊 BOY）：斷詞字典放不了，另外記


def dangling(text):
    """text 的最後是不是「後面還有話」的詞（整個詞，不是某個詞的一部分）。"""
    tail = text[-8:]
    if not tail.endswith(DANGLING):
        return False
    s = word_spans(tail)[-1][0]
    return tail[s:] in DANGLING


def add_words(words):
    """把詞庫的詞（頻道名稱、終界龍…）加進斷詞字典，斷詞和斷句時就不會把它們切開。"""
    for w in words:
        s = _t2s.convert(w)
        if re.search(r"[A-Za-z0-9]", s):
            key = re.sub(r"\s", "", s).lower()
            if len(key) > 1:
                _phrases.add(key)
        if s and s not in _added_words and not re.search(r"[\sA-Za-z0-9]", s):
            jieba.add_word(s, freq=2000)
            _added_words.add(s)


def word_spans(text):
    """把一句話斷詞，回傳每個詞在原文中的位置 [(開始, 結束), ...]。"""
    simp = _t2s.convert(text)
    if len(simp) != len(text):
        simp = text
    return [(start, end) for _, start, end in jieba.tokenize(simp)]


def char_width(text, is_ascii):
    return len(text) * 0.5 if is_ascii else len(text)


class Unit:
    """一個字（中文）或一個英文單字，附開始、結束時間。"""
    __slots__ = ("text", "start", "end", "width", "ascii", "space", "seg_start", "punct", "tail", "sem", "fix", "part")

    def __init__(self, text, start, end, is_ascii, space, seg_start):
        self.text, self.start, self.end = text, start, end
        self.ascii, self.space, self.seg_start = is_ascii, space, seg_start
        self.width = char_width(text, is_ascii)
        self.punct = None  # 後面接的標點：None / "soft" / "hard"
        self.tail = ""     # 要保留在字幕上的標點（問號、驚嘆號）
        self.sem = None    # 智慧斷句：(這裡是一句話結尾的機率, 是句子中停頓的機率)
        self.fix = None    # 這個字屬於哪一個自動換過的詞（mcwords.Fixed）
        self.part = False  # 和前面的字在同一句，但中間停了一下：用空格隔開（FlowBuilder）


class LineBuilder:
    FULL_STOP = True  # 句號、問號一定換行

    def __init__(self, max_chars=16, convert=lambda s: s, breaks=None, solo=False):
        self.max_w = max_chars
        self.solo = solo      # 語助詞自己一句
        self.alone = set()    # 這次斷句的結果裡，哪幾行是單獨的語助詞
        self.last = None      # 上一個已經輸出的字
        self.convert = convert
        self.breaks = breaks  # 智慧斷句的結果：第幾個字 → (句尾機率, 停頓機率)；沒有就用規則判斷
        self.count = 0
        self.units = []
        self.space = False

    # ---------- 輸入 ----------
    def add_word(self, text, start, end, seg_first=False):
        """加入 Whisper 的一個詞，回傳因此完成的字幕行。"""
        out = []
        pieces = []
        for m in TOKEN_RE.finditer(text):
            tok = m.group()
            if tok.isspace():
                pieces.append(("space", tok))
            elif tok in HARD_PUNCT or tok in SOFT_PUNCT:
                pieces.append(("punct", tok))
            elif re.fullmatch(r"[A-Za-z0-9'’]+(?:\.\d+)?", tok):
                pieces.append(("ascii", tok))
            else:
                pieces.append(("cjk", tok))
        total = sum(char_width(p[1], p[0] == "ascii") for p in pieces if p[0] in ("cjk", "ascii")) or 1
        t, dur = start, max(0.0, end - start)
        first = True
        for kind, tok in pieces:
            if kind == "space":
                self.space = True
                continue
            if kind == "punct":
                if self.units:
                    u = self.units[-1]
                    level = "hard" if tok in HARD_PUNCT else "soft"
                    if u.punct != "hard":
                        u.punct = level
                    if tok in KEEP_PUNCT:
                        u.tail = KEEP_PUNCT[tok]
                self.space = False
                continue
            is_ascii = kind == "ascii"
            w = char_width(tok, is_ascii)
            us, ue = t, t + dur * w / total
            t = ue
            prev = self.units[-1] if self.units else None
            if (is_ascii and first and not seg_first and not self.space and prev is not None
                    and prev.ascii and prev.punct is None):
                # 英文單字被拆成好幾段（例如 Mine + craft），接回去
                prev.text += tok
                prev.width = char_width(prev.text, True)
                prev.end = ue
            else:
                u = Unit(tok, us, ue, is_ascii, self.space, seg_first and first)
                u.fix = text if hasattr(text, "was") else None
                if self.breaks is not None:
                    u.sem = self.breaks[self.count]
                self.count += 1
                if self.FULL_STOP and prev is not None and prev.punct == "hard":
                    out += self._flush()  # 句號、問號：前面的一定可以先輸出
                self.units.append(u)
            self.space = False
            first = False
        if len(self.units) >= EMIT_AT:
            out += self._emit_settled()
        return out

    def finish(self):
        return self._flush()

    # ---------- 斷句 ----------
    def _flush(self):
        units, self.units = self.units, []
        if not units:
            return []
        lines = [self._make_line(units[i:j], (i, j) in self.alone) for i, j in self._split(units)]
        self.last = units[-1]
        return lines

    def _emit_settled(self):
        """先輸出前面的行，最後兩行留著，等後面的字進來再決定怎麼切。"""
        spans = self._split(self.units)
        if len(spans) <= 2:
            return []
        keep_from = spans[-2][0]
        lines = [self._make_line(self.units[i:j], (i, j) in self.alone) for i, j in spans[:-2]]
        self.last = self.units[keep_from - 1]
        self.units = self.units[keep_from:]
        return lines

    def _make_line(self, units, alone=False):
        parts = []
        for k, u in enumerate(units):
            if k and (u.space or u.part or u.ascii != units[k - 1].ascii):
                parts.append(" ")  # 中英文之間加空格，例如「奇怪的 Minecraft 世界」
            parts.append(u.text + u.tail)
        text = re.sub(r"\s+", " ", "".join(parts)).strip()
        line = {"start": round(units[0].start, 3), "end": round(units[-1].end, 3), "text": self.convert(text)}
        # 自動換過的詞：[[現在的字, 原本的字], ...]
        fixed = {id(u.fix): [self.convert(str(u.fix)), self.convert(u.fix.was)] for u in units if u.fix is not None}
        fixed = [p for p in fixed.values() if p[0] != p[1] and p[0] in line["text"]]
        if fixed:
            line["fixed"] = fixed
        if alone:
            line["alone"] = True  # 給 polish()：太短的話多留一下
        return line

    def _solo_spans(self, units):
        """哪幾段是要自己一句的語助詞：[(從第幾個字, 到第幾個字), ...]。"""
        n, texts = len(units), [u.text.lower() for u in units]

        def edge(k, pauses=True):
            """第 k 個字前面是一句話開頭的機率。pauses：停很久也算。"""
            a = units[k - 1] if k else self.last
            if a is None or a.punct:
                return 1.0
            gap = units[k].start - a.end if k < n else 0.0
            if gap >= PAUSE_BOUND and pauses:
                return 1.0
            if a.sem is not None:
                return sum(a.sem)
            if k == n or units[k].seg_start:
                return 1.0
            return 0.5 if gap >= 0.25 or units[k].space else 0.0

        spans, k, before = [], 0, None
        while k < n:
            words, name = next((x for x in SOLO if texts[k:k + len(x[0])] == x[0]), (None, None))
            if not words:
                k += 1
                continue
            j = k + len(words)
            sure = 0.6 if name in MAYBE_TAIL else 0.3
            if name in MAYBE_TAIL and 0 < k and j < n:
                rest = units[j].start - units[j - 1].end
                if rest >= PAUSE_BOUND and rest > units[k].start - units[k - 1].end:
                    sure = 0.9  # 講完停很久、離前面比較近：多半是跟著前面講的（「怎麼辦欸」）
            begins = edge(k, name not in REPLIES) >= sure
            touching = spans and spans[-1][1] == k
            # 「哇哇哇」這樣連著喊的放在一起；「好像是欸，欸這是什麼」後面那個欸是新的一句
            again = touching and words == before and spans[-1][2] and units[k].start - units[k - 1].end < PAUSE_BOUND
            if again or (touching and not begins):
                spans[-1][1] = j
            else:
                spans.append([k, j, begins])
            before, k = words, j
        spans = [(i, j) for i, j, begins in spans if begins and (units[j - 1].sem is None or edge(j) >= 0.2)]
        if spans:
            keep = self._name_spans(units)
            glued = {k for k in range(1, n) if units[k].fix is not None and units[k].fix is units[k - 1].fix}
            spans = [(i, j) for i, j in spans if i not in glued and j not in glued
                     and not any(a < j and i < b and (a < i or j < b) for a, b in keep)]
        return spans

    def _known_spans(self, units):
        """詞庫裡的詞在哪裡：[(從第幾個字, 到第幾個字), ...]。"""
        return self._name_spans(units, known=True)

    def _name_spans(self, units, known=False):
        """
        不能從中間切開的詞：詞庫裡的（例如名字裡有「哇」）；沒有智慧斷句的時候，一般的詞也算（我的天賦）。
        known：只要詞庫裡的。
        """
        text, at = "", {}
        for k, u in enumerate(units):
            at[len(text)] = k
            text += u.text
        at[len(text)] = len(units)
        simp = _t2s.convert(text)
        return [(at[a], at[b]) for a, b in word_spans(text)
                if b - a > 1 and a in at and b in at and (simp[a:b] in _added_words or (units[at[a]].sem is None and not known))]

    def _word_bounds(self, units):
        """回傳 (可以換行的位置, 詞與詞之間的位置)。位置 k 表示在第 k 個字之前。"""
        n = len(units)
        bounds = set()
        i = 0
        while i < n:
            if units[i].ascii:
                bounds.update((i, i + 1))
                i += 1
                continue
            j = i
            while j < n and not units[j].ascii:
                j += 1
            run = "".join(u.text for u in units[i:j])
            simp = _t2s.convert(run)
            if len(simp) != len(run):
                simp = run
            pos = i
            for word in jieba.cut(simp, HMM=True):
                pos += len(word)
                bounds.add(pos)
            i = j
        words = {b for b in bounds if 0 < b < n}
        for k in range(1, n):
            a, b = units[k - 1], units[k]
            if a.punct or b.space or b.start - a.end >= PAUSE_BOUND or (a.sem and sum(a.sem) >= SEM_SURE):
                bounds.add(k)
        glued = self._glued(units)
        return {b for b in bounds if 0 < b < n} - glued, words - glued

    def _glued(self, units):
        """絕對不要換行的位置：數字和單位之間（8 月、15 分鐘）、詞庫裡有英文的詞中間（方塊 BOY）、自動換過的詞中間。"""
        out = set()
        for k in range(1, len(units)):
            a, b = units[k - 1], units[k]
            if a.fix is not None and a.fix is b.fix:
                out.add(k)
            if a.punct or b.start - a.end >= PAUSE_BOUND:
                continue
            if a.text[-1:].isdigit() and b.text[:1] in UNITS:
                out.add(k)
            elif b.text[:1].isdigit() and (a.text == "第" or (a.text in "年月" and k > 1 and units[k - 2].text[-1:].isdigit())):
                out.add(k)
        if _phrases:
            text, at = "", {}
            for k, u in enumerate(units):
                at[len(text)] = k
                text += _t2s.convert(u.text).lower()
            for p in _phrases:
                i = text.find(p)
                while i >= 0:
                    if i in at and (i + len(p) in at or i + len(p) == len(text)):
                        out.update(at[x] for x in range(i + 1, i + len(p)) if x in at)
                    i = text.find(p, i + 1)
        return out

    def _smart_score(self, units, j, in_word):
        """有智慧斷句的結果時的分數：主要看語意，停頓當輔助。"""
        a, b = units[j - 1], units[j]
        end, comma = a.sem
        sure = min(1.0, end + comma)
        gap = max(0.0, b.start - a.end)
        # 話還沒講完的停頓（那個…蒼白森林）不太算數；停很久就一定要切
        trust = max(min(1.0, sure / SEM_SURE), 0.25, min(1.0, (gap - 0.5) * 2))
        # 「欸、喔」是上一句的尾巴還是下一句的開頭：停頓在它前面，就是下一句的開頭
        after = units[j + 1].start - b.end if j + 1 < len(units) else 9.0
        opener = b.text in PARTICLES and a.text not in PARTICLES and gap >= 0.12 and gap > after + 0.05
        if opener:
            trust = 1.0
        s = (min(gap, 0.6) / 0.6 * 12 + (10 if gap >= LONG_GAP else 0)) * trust
        s += SEM_END * end + SEM_COMMA * comma
        s += 1.5 * math.log10(sure + 1e-3)  # 一定要在句子中間切的時候，挑相對最適合的地方
        if sure < SEM_SURE:
            if in_word:
                s = s * 0.3 - 15
            if a.text in BAD_END or dangling("".join(u.text for u in units[max(0, j - 8):j])):
                s -= 5
            if b.text in BAD_START or (b.text in PARTICLES and not opener):
                s -= 7
            if a.ascii and b.ascii and gap < 0.3:
                s -= 4
        return s

    def _flash_cost(self, seconds):
        """一行顯示不到半秒，觀眾來不及看：盡量和旁邊的合在一起。"""
        return max(0.0, 0.5 - seconds) * FLASH

    def _score(self, units, j, in_word):
        """在第 j 個字之前換行有多好（越高越好）。"""
        a, b = units[j - 1], units[j]
        if a.sem is not None and not a.punct:
            return self._smart_score(units, j, in_word)
        gap = max(0.0, b.start - a.end)
        s = min(gap, 0.6) / 0.6 * 12
        if gap >= LONG_GAP:
            s += 10
        if in_word:
            s = s * 0.3 - 15  # 切在詞中間：除非真的沒辦法，否則不要
        if a.punct == "hard":
            s += 20
        elif a.punct == "soft":
            s += 8
        if b.space and not a.ascii and not b.ascii:
            s += 6  # Whisper 常用空格代替逗號
        if b.seg_start:
            s += 4
        if a.ascii != b.ascii:
            s += 2
        if a.text[-1:] in PARTICLES and b.text not in PARTICLES:
            s += 8
        if len(b.text) == 1 and b.text in PARTICLES:
            s -= 8  # 不要把「喔、吧」放到下一行的開頭
        if a.text in BAD_END and not a.punct:
            s -= 5
        elif not a.punct and gap < LONG_GAP and dangling("".join(u.text for u in units[max(0, j - 8):j])):
            s -= 7
        if a.ascii and b.ascii and gap < 0.3 and not a.punct:
            s -= 4  # 「oh my god」不要拆開
        after = units[j + 1].text if j + 1 < len(units) else ""
        if b.text in BAD_START or (b.text == "完" and after not in ("蛋", "全", "美", "成", "了")):
            s -= 7
        ahead = "".join(u.text for u in units[j:j + 3])
        if ahead.startswith(CONNECTIVES):
            s += 5
        if ahead.startswith(("才對", "才对", "才行", "而已", "就對了", "就对了", "就好")):
            s -= 8  # 跟著前面那句的
        for k in (1, 2):  # 「一層一層」「好好」這種重複的詞不要拆開
            if j - k >= 0 and j + k <= len(units) and \
                    [u.text for u in units[j - k:j]] == [u.text for u in units[j:j + k]]:
                s -= 6
                break
        return s

    def _line_cost(self, w):
        c = 6.0 + 0.04 * w * w  # 平方項：讓各行長度平均，也讓太長的行比較容易被切開
        if w > self.max_w + OVERFLOW:
            c += 100 + (w - self.max_w) * 10
        elif w > self.max_w:
            c += 10 * (w - self.max_w)
        elif w < 2:
            c += 14
        elif w < 4:
            c += 4
        return c

    def _long_pauses(self, units):
        """停很久的地方：一定要換行，不然後半句還沒講，字幕就先出現了。詞的中間要停更久才算（多半是時間沒對準）。"""
        gaps = [(k, units[k].start - units[k - 1].end) for k in range(1, len(units))]
        if all(g < PAUSE_BOUND for _, g in gaps):
            return []
        words = self._word_bounds(units)[1]
        names = {k for a, b in self._known_spans(units) for k in range(a + 1, b)}  # 詞庫裡的名詞停再久也不切開（岩／漿）
        return [k for k, g in gaps if g >= PAUSE_BOUND and (k in words or units[k].ascii or units[k - 1].ascii or g >= LONG_GAP)
                and (units[k].fix is None or units[k].fix is not units[k - 1].fix) and (k not in names or g >= NAME_GAP)]

    def _split(self, units):
        """把 units 切成一行一行：[(從第幾個字, 到第幾個字), ...]。"""
        self.alone = set(self._solo_spans(units)) if self.solo else set()
        inside = {k for i, j in self.alone for k in range(i + 1, j)}
        cuts = sorted({0, len(units), *(k for span in self.alone for k in span), *(k for k in self._long_pauses(units) if k not in inside)})
        return [(a + i, a + j) for a, b in zip(cuts, cuts[1:]) for i, j in self._best_split(units[a:b])]

    def _best_split(self, units):
        n = len(units)
        pre = [0.0]
        for u in units:
            pre.append(pre[-1] + u.width)
        bounds, words = self._word_bounds(units)
        cand = [0] + sorted(bounds) + [n]
        scores = {j: self._score(units, j, j not in words and not units[j].ascii
                                 and not units[j - 1].ascii)
                  for j in cand[1:-1]}
        dp, back = {0: 0.0}, {}
        for jj in range(1, len(cand)):
            j = cand[jj]
            best, arg = float("inf"), None
            for ii in range(jj - 1, -1, -1):
                i = cand[ii]
                w = pre[j] - pre[i]
                if w > self.max_w + OVERFLOW and ii < jj - 1:
                    break
                cost = dp[i] + self._line_cost(w) - scores.get(j, 0.0)
                if self.breaks is not None:
                    # 後面有空檔的話，字幕會多留一下，所以算到下一個字開始為止
                    until = units[j].start if j < n else units[j - 1].end + 0.5
                    cost += self._flash_cost(until - units[i].start)
                if cost < best:
                    best, arg = cost, i
            dp[j], back[j] = best, arg
        spans, j = [], n
        while j > 0:
            i = back[j]
            spans.append((i, j))
            j = i
        return spans[::-1]


# 一口氣一句：什麼情況適合換行。這些數字是從切得很自然的字幕（633 句）統計出來的，
# 正的 = 適合換行，負的 = 不適合；FLOW_CUT 決定要不要換行，FLOW_PART 決定要不要用空格隔開。
# RAW_ 開頭的是沒有智慧斷句的結果時（辨識途中、模型還沒下載好）用的。
OPENERS = set("欸 诶 哇 喔 哦 噢 好 ok okay 來 来 啊 呃 嗯 nice wow 哇塞".split())  # 一句話開頭的語助詞：留在後面那句
ENDERS = set("吧啦呢嗎吗耶唷囉啰咧嘛")   # 只會在句尾，不會是下一句的開頭
FLOW_NAMES = ("基本", "停頓", "停 0.2 秒", "停 0.6 秒", "停 1 秒", "句尾", "停頓處", "可以斷", "語意", "詞中間", "前面是開頭的語助詞",
              "後面是語助詞", "後面是單獨的語助詞", "前面是句尾詞", "接續詞", "還沒講完", "那個", "不放行尾", "不放行首", "後面是句尾詞",
              "前面是 OK", "後面是 OK", "重複的詞", "停在語助詞前面", "辨識的段落開頭", "前面是吧啦呢", "前面是喔啊欸了")
FLOW_CUT = (-3.86, 1.11, 1.02, -0.22, 0.52, 1.96, 0.65, 0.87, 1.75, -5.0, -2.29, 0.0, 0.55, -0.05, 0.9, -1.03, 0.11,
            0.11, -2.5, -4.0, -0.02, -1.8, -1.8, -0.24, 2.51, 0.59, 0.08)
FLOW_PART = (-2.3, 1.8, 0.56, 0.0, 0.21, 2.07, 1.47, 0.97, 1.73, -5.0, 1.07, -0.21, 0.62, 0.92, 1.03, -1.23, -0.7,
            0.06, -2.5, -4.0, 0.83, 1.03, -1.85, 0.25, 2.53, 0.43, 0.78)
RAW_CUT = (-2.27, 0.07, -0.05, 0.92, 0.52, 0.0, 0.0, 0.0, 0.0, -5.0, -0.6, 0.46, 0.0, 0.43, 1.97, -1.69, 0.03, -0.17,
            -2.5, -4.0, 0.03, -0.42, -0.74, -0.52, 3.71, 2.19, 1.42)
RAW_PART = (-1.4, 0.93, 0.12, 0.31, -0.28, 0.0, 0.0, 0.0, 0.0, -5.0, 1.75, 0.44, 0.0, 2.63, 2.71, -1.76, -0.57, -0.34,
            -2.5, -4.0, 2.77, 2.91, 0.35, 0.54, 3.82, 1.06, 1.84)
FLOW_IDEAL, FLOW_SHORT, FLOW_LONG, FLOW_FLASH = 9, 1.5, 3.0, 1.0  # 理想字數；太短、太長、顯示不到一秒各扣多少


class FlowBuilder(LineBuilder):
    """
    一口氣一句：連著講的短句放在同一行，中間用空格隔開（「哇 這棟房子好大」），大約 8～10 個字一行。
    每個可以換行的位置，用 FLOW_CUT 算出適不適合換行，再找出整段最好的切法。
    """
    FULL_STOP = False

    def _meaning(self, u):
        """(這裡是一句話結尾的機率, 是句子中停頓的機率)；沒有智慧斷句的時候看辨識出來的標點。"""
        if u.sem is not None:
            return u.sem
        return {"hard": (0.8, 0.2), "soft": (0.1, 0.8)}.get(u.punct, (0.0, 0.0))

    def _features(self, units, words):
        """每個字前面那個位置的特徵（順序同 FLOW_NAMES）；第 0 個字前面不用算。"""
        n, text = len(units), [u.text.lower() for u in units]
        sem = [self._meaning(u) for u in units]
        sure = [min(1.0, a + b) for a, b in sem]
        gap = [0.0] + [max(0.0, units[q].start - units[q - 1].end) for q in range(1, n)] + [9.0]
        opens = [q == 0 or sure[q - 1] >= SEM_SURE or gap[q] >= 0.25 for q in range(n)]  # 是不是一小段話的開頭
        out = [None]
        for q in range(1, n):
            a, b, t = text[q - 1], text[q], sure[q - 1]
            before, ahead = "".join(text[max(0, q - 8):q]), "".join(text[q:q + 3])
            out.append([float(x) for x in (
                1, min(gap[q], 0.6) / 0.6, gap[q] >= 0.2, gap[q] >= 0.6, gap[q] >= 1,
                sem[q - 1][0], sem[q - 1][1], t >= SEM_SURE, math.log10(t + 1e-3) / 3 + 1,
                q not in words and not units[q].ascii and not units[q - 1].ascii,
                a in OPENERS and opens[q - 1], b in OPENERS, b in OPENERS and sure[q] >= SEM_SURE,
                a in PARTICLES and not opens[q - 1], ahead.startswith(CONNECTIVES),
                dangling(before), before.endswith(("那個", "那个", "這個", "这个")), a in BAD_END, b in BAD_START, b in ENDERS,
                a in ("ok", "okay"), b in ("ok", "okay"),
                any(q >= k and text[q - k:q] == text[q:q + k] for k in (1, 2, 3)),
                b in OPENERS and gap[q] > gap[q + 1] + 0.05,
                units[q].seg_start, a in ENDERS, a in "喔啊欸了")])
        return out

    def _make_line(self, units, alone=False):
        # 句尾的「啊、喔、欸」是跟著前面講的，不要用空格隔開（除非前面停了一下）
        if len(units) > 1 and units[-1].text in PARTICLES and units[-1].start - units[-2].end < 0.25:
            units[-1].part = units[-2].text in PARTICLES and units[-1].part
        return super()._make_line(units, alone)

    def _length_cost(self, w, seconds):
        c = FLOW_SHORT * max(0.0, FLOW_IDEAL - w) / FLOW_IDEAL + FLOW_LONG * max(0.0, w - FLOW_IDEAL) ** 2 / 50
        if w > self.max_w:
            c += 1.5 * (w - self.max_w)
        return c + FLOW_FLASH * max(0.0, 1.0 - seconds)

    def _split(self, units):
        cuts = [0, *self._long_pauses(units), len(units)]
        return [(a + i, a + j) for a, b in zip(cuts, cuts[1:]) for i, j in self._best_split(units[a:b])]

    def _best_split(self, units):
        n = len(units)
        bounds, words = self._word_bounds(units)
        table = self._features(units, words)
        for_cut, for_part = (FLOW_CUT, FLOW_PART) if self.breaks is not None else (RAW_CUT, RAW_PART)
        cut = [0.0] + [sum(x * w for x, w in zip(f, for_cut)) for f in table[1:]]
        for q in range(1, n):
            units[q].part = q in bounds and sum(x * w for x, w in zip(table[q], for_part)) > 0
        pre = [0.0]
        for u in units:
            pre.append(pre[-1] + u.width)
        cand = [0] + sorted(bounds) + [n]
        best, back = {0: 0.0}, {}
        for jj in range(1, len(cand)):
            j = cand[jj]
            until = units[j].start if j < n else units[j - 1].end + 0.5
            low, arg = float("inf"), None
            for ii in range(jj - 1, -1, -1):
                i = cand[ii]
                w = pre[j] - pre[i]
                if w > self.max_w + OVERFLOW and ii < jj - 1:
                    break
                c = best[i] + self._length_cost(w, until - units[i].start) - (cut[j] if j < n else 0.0)
                if c < low:
                    low, arg = c, i
            best[j], back[j] = low, arg
        spans, j = [], n
        while j > 0:
            spans.append((back[j], j))
            j = back[j]
        return spans[::-1]


class _Collector(LineBuilder):
    """只把字收集起來、不斷句（用一樣的規則拆字，順序才會和 LineBuilder 完全對得上）。"""

    def __init__(self):
        super().__init__()
        self.all = []

    def _flush(self):
        self.all += self.units
        self.units = []
        return []

    def _emit_settled(self):
        return []


def spoken_units(sentences):
    """把辨識結果拆成一個一個字（英文是一個單字）。"""
    c = _Collector()
    for words in sentences:
        for k, (text, start, end) in enumerate(words):
            c.add_word(text, start, end, seg_first=(k == 0))
    c.finish()
    return c.all


def spoken_tokens(units):
    """給智慧斷句用：[(文字, 前面有沒有空格), ...]。"""
    return [(u.text, u.space) for u in units]


class Draft:
    """
    智慧斷句一邊決定，一邊算出會切成哪幾句。給進度視窗的動畫看的，用和字幕一樣的規則切；
    時間還沒重新對過，所以有些地方會和最後的字幕不一樣。units：spoken_units() 的結果。
    """

    def __init__(self, units, max_chars=16, convert=lambda s: s, solo=False):
        self.units, self.convert, self.breaks, self.at = units, convert, [], 0  # at：前面這幾個字已經切好了
        self.builder = LineBuilder(max_chars, convert, [], solo=True) if solo else FlowBuilder(max_chars, convert, [])

    def add(self, breaks):
        """接下來這幾個字後面的斷句機率。回傳 (新切好的幾句, 接下來還沒切的字)。"""
        self.breaks += breaks
        units = [copy.copy(u) for u in self.units[self.at:len(self.breaks)]]
        for u, b in zip(units, settle_breaks(spoken_tokens(units), self.breaks[self.at:])):
            u.sem = b
        spans = self.builder._split(units) if units else []
        if len(self.breaks) < len(self.units):
            spans = spans[:-1]  # 最後一句可能還會和後面的字接在一起，下次再說
        lines = [self.builder._make_line(units[i:j], (i, j) in self.builder.alone)["text"] for i, j in spans]
        if spans:
            self.builder.last = units[spans[-1][1] - 1]
            self.at += spans[-1][1]
        return lines, run_on(self.units[self.at:self.at + 40], self.convert)


def run_on(units, convert=lambda s: s):
    """還沒斷句的字連在一起的樣子。"""
    return convert("".join((" " if k and (u.space or u.ascii != units[k - 1].ascii) else "") + u.text + u.tail
                           for k, u in enumerate(units)))


def settle_breaks(tokens, breaks):
    """
    修正智慧斷句常見的小錯（中文裡沒有例外的規則）：
      -「了、的、們」一定跟著前面的字，不會是下一句的開頭
      -「哇」是新的一句的開頭，不會是上一句的結尾
    """
    out = [tuple(b) for b in breaks]
    text, at = "", {}
    for k, (t, _) in enumerate(tokens):
        at[len(text)] = k
        text += t
    alone = {at[s] for s, e in word_spans(text) if e - s == 1 and s in at}  # 自己是一個詞（不是「了解、的話」）
    for k in range(1, len(tokens)):
        t, before = tokens[k][0], tokens[k - 1][0]
        if t in "了的們们" and k in alone and sum(out[k - 1]) >= SEM_SURE:
            if sum(out[k]) < sum(out[k - 1]):
                out[k] = out[k - 1]
            out[k - 1] = (0.0, 0.0)
        elif t == "哇" and before != "哇":
            out[k - 1] = (max(out[k - 1][0], 0.6), out[k - 1][1])
    return out
