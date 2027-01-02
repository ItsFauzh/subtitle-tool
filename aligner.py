"""
校正每個字的時間。

辨識模型給的字時間常常差 0.2～0.5 秒，句子中間停頓了也看不出來，字幕就會太早或太晚切。
這裡先從聲音找出「真的有人在講話」的每一段，再決定哪些字屬於哪一段（動態規劃）：
  - 字原本的時間離這一段越近越好
  - 這一段的長度要裝得下這些字（正常講話大約一秒 4～6 個字）
  - 盡量不要把一個詞拆到兩段
最後修正段落開頭和結尾的時間；段落裡面的字保留原本的時間。
"""

import os
import threading
import weakref
from bisect import bisect_left, bisect_right

import numpy as np

from segmenter import BAD_END, BAD_START, PARTICLES, dangling, word_spans

RATE = 16000
HOP = 160            # 每 10 毫秒一格
MIN_SILENCE = 0.14   # 安靜超過這麼久，才算兩段
MIN_SPEECH = 0.07
SEC_PER_CHAR = 0.19  # 一個中文字大約多久
MAX_MOVE = 1.6       # 字最多移動幾秒
# 各項規則的比重（用實際影片調出來的）：時間、字太多、字太少、拆開詞、原本就有停頓
W_TIME, W_TIGHT, W_LOOSE, W_SPLIT, W_PAUSE = 3.0, 1.2, 0.6, 2.0, 1.5
LATE, TAIL = 0.2, 0.6  # 字比有聲音的地方晚開始／早結束超過這麼多秒：多出來的是笑聲、雜音，不是在講話
FOLLOW = {"了", "的", "們", "们"}  # 自己是一個詞的時候，一定跟著前面的字
MIN_QUIET = 500        # 沒人講話超過這麼多毫秒，辨識前就剪掉
OVER, HEARD = 0.25, 0.05  # 字超過剪接處這麼多秒，或後面有這麼多秒的人聲：是空白後面那句的字
# 重新對過時間的字很準（差 0.1 秒以內）。開頭和結尾講得比較輕的時候，會被當成還沒有人講話，所以：
SOFT_IN, SOFT_OUT = 0.45, 1.0  # 字比有聲音的地方早開始／晚結束這麼多秒以內，相信字的時間
HALF = 0.45            # 要真的有聲音才算：至少到附近音量範圍的這裡（0 最安靜，1 最大聲）
FAR = 0.8              # 重新對時間的時候，字移動超過這麼多秒就不可信（剪過的聲音裡沒有長的空白）


def _energy(audio):
    """每 10 毫秒的音量（只看人聲的頻率）。分段計算，長影片也不會用太多記憶體。"""
    n = audio.size // HOP
    out = np.empty(n, np.float32)
    block = RATE * 30
    for s in range(0, n * HOP, block):
        x = audio[s:min(s + block, n * HOP)]
        X = np.fft.rfft(x)
        f = np.fft.rfftfreq(x.size, 1 / RATE)
        X[(f < 200) | (f > 3800)] = 0
        y = np.fft.irfft(X, x.size)
        out[s // HOP:s // HOP + x.size // HOP] = (y.reshape(-1, HOP) ** 2).mean(axis=1)
    return 10 * np.log10(np.convolve(out, np.ones(3) / 3, "same") + 1e-10)


_heard = {}  # 聽過的聲音：id → (聲音, 每一小格是人聲的機率)。聲音不用了就自動丟掉
_mine = threading.local()


def listen(audio):
    """
    整條聲音每 32 毫秒是人聲的機率（Silero，faster-whisper 內建）。找人聲最花時間的就是這一步，
    同一條聲音會用到好幾次，所以只聽一次，結果留著。可以好幾條聲音同時聽。
    """
    from faster_whisper import vad
    known = _heard.get(id(audio))
    if known and known[0]() is audio:
        return known[1]
    if not hasattr(_mine, "ear"):
        _mine.ear = vad.SileroVADModel(os.path.join(vad.get_assets_path(), "silero_vad_v6.onnx"))  # 每條執行緒各用一個
    # 和 get_speech_timestamps 一樣，最後面補滿一格
    p = np.asarray(_mine.ear(np.pad(audio, (0, 512 - audio.size % 512)))).reshape(-1)
    key = id(audio)
    _heard[key] = weakref.ref(audio, lambda _: _heard.pop(key, None)), p
    return p


def speech_spans(audio, options):
    """有人聲的地方 [(開始, 結束), ...]，第幾個取樣。和 get_speech_timestamps 的結果一樣，但是不用重聽。"""
    from faster_whisper import vad
    p = listen(audio)
    with _swap:
        real = vad.get_vad_model
        vad.get_vad_model = lambda: lambda x: p[:x.size // 512].reshape(-1, 1)
        try:
            return [(c["start"], c["end"]) for c in vad.get_speech_timestamps(audio, options)]
        finally:
            vad.get_vad_model = real


_swap = threading.Lock()


def _speech_prob(audio):
    """每 10 毫秒是人聲的機率。"""
    p = listen(audio)[:-(-audio.size // 512)]
    n = audio.size // HOP
    return p[np.minimum(np.arange(n) * HOP // 512, p.size - 1)]


def _runs(mask):
    e = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


class Voice:
    """一條聲音裡，哪些時間真的有人在講話。"""

    def __init__(self, audio, missed=()):
        """missed：重聽才找到的話 [(開始, 結束), ...]，人聲機率判斷不出來，直接當成有人在講話。"""
        self.db = _energy(audio)
        prob = _speech_prob(audio)
        n = self.db.size
        for a, b in missed:
            prob[int(a * 100):int(b * 100)] = 1.0
        # 音量的門檻跟著附近 20 秒變：有人小聲、有人大聲，或有背景音樂時才準
        win, step = 2000, 500
        cs, th = [], []
        for c in range(0, max(n, 1), step):
            seg = self.db[max(0, c - win // 2):c + win // 2]
            loud = seg[prob[max(0, c - win // 2):c + win // 2] > 0.5]
            hi = np.percentile(loud, 85) if loud.size > 20 else np.percentile(self.db, 97)
            lo = np.percentile(seg, 10)
            cs.append(c)
            th.append(max(hi - 26, lo + 0.35 * (hi - lo)))
        level = np.interp(np.arange(n), cs, th)
        near = np.convolve(prob > 0.35, np.ones(21), "same") > 0  # 人聲附近 0.1 秒內
        mask = (self.db > level) & near
        regions = []
        for a, b in _runs(mask):
            if regions and a - regions[-1][1] < MIN_SILENCE * 100:
                regions[-1][1] = b
            else:
                regions.append([a, b])
        self.regions = [(a / 100, b / 100) for a, b in regions if b - a >= MIN_SPEECH * 100]

    def between(self, a, b):
        # 照時間排好的，用二分搜尋：長影片要查上萬次
        return self.regions[bisect_right(self.regions, a, key=lambda r: r[1]):bisect_left(self.regions, b, key=lambda r: r[0])]

    def spoken(self, a, b):
        """a 到 b 之間，真的有人講話的時間一共幾秒。"""
        return sum(min(q, b) - max(p, a) for p, q in self.between(a, b))

    def loud(self, a, b):
        """a 到 b 之間夠大聲的地方 (開始, 結束)，沒有的話是 None。大不大聲是和前後 2 秒比。"""
        i, j = max(0, round(a * 100)), round(b * 100)
        near = self.db[max(0, i - 200):j + 200]
        if j <= i or not near.size:
            return None
        lo, hi = np.percentile(near, 10), np.percentile(near, 90)
        at = np.flatnonzero(self.db[i:j] >= lo + HALF * (hi - lo))
        return ((i + int(at[0])) / 100, (i + int(at[-1]) + 1) / 100) if at.size >= 3 else None

    def dip(self, t, span):
        """t 附近最安靜的時間點。"""
        c = int(round(t * 100))
        r = int(span * 100)
        a, b = max(0, c - r), min(self.db.size, c + r + 1)
        if b - a < 3:
            return t
        cost = self.db[a:b] + np.abs(np.arange(a, b) - c) * 0.35
        return (a + int(cost.argmin())) / 100 + 0.005


class Trimmed:
    """
    辨識之前剪掉沒人講話的地方，辨識完再把每個字換回影片裡的時間。

    剪掉以後，前一句和後一句是黏在一起的。模型常常把後一句的第一個字，算成從前一句講完就開始，
    只看字的中間在哪一邊的話，這個字就會跑到十幾秒前的上一句。所以要看空白的哪一邊真的有聲音。
    """

    def __init__(self, audio):
        from faster_whisper.vad import VadOptions
        self._keep(audio, speech_spans(audio, VadOptions(min_silence_duration_ms=MIN_QUIET)))

    def add(self, audio, missed):
        """把重聽才找到的話 [(開始, 結束), ...] 加回來。"""
        spans = []
        for a, b in sorted([(int(s * RATE), int(e * RATE)) for s, e in [*zip(self.start, self.end), *missed]]):
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(b, spans[-1][1])
            else:
                spans.append([a, b])
        self._keep(audio, spans)

    def _keep(self, audio, spans):
        self.audio = np.concatenate([audio[a:b] for a, b in spans] or [audio[:0]])
        self.start = [a / RATE for a, _ in spans]       # 每一段在影片裡從哪裡開始
        self.end = [b / RATE for _, b in spans]
        self.at = [0.0]                                 # 每一段在剪過的聲音裡從哪裡開始，最後是總長度
        for a, b in zip(self.start, self.end):
            self.at.append(self.at[-1] + b - a)

    def restore(self, words, voice, rough=None):
        """
        words：一句話 [(文字, 開始, 結束), ...]，剪過的聲音裡的時間 → 影片裡的時間。
        rough：words 是重新對過時間的話，這是辨識模型原本給的時間。兩個說法不一樣時，看哪個比較可信。
        """
        if not self.start:
            return words
        picks = []  # 每個字：[在第幾段, 可能在哪幾段, {第幾段: 用哪個時間}]
        far = self._far(words, rough) if rough else []
        for n, (_, s, e) in enumerate(words):
            k = self._part(s, e, voice)
            may, use, sure = self._span(s, e), {k: (s, e)}, self._heard(s, e, k, voice)
            if rough:
                _, s0, e0 = rough[n]
                rk = self._part(s0, e0, voice)
                may |= self._span(s0, e0)
                if rk != k:
                    sure, use[rk] = False, (s0, e0)
                    if self._trust_rough((s, e, k), (s0, e0, rk), far[n], voice):
                        k = rk
                elif far[n]:
                    use[k] = s0, e0
            picks.append([k, {k} if sure else may | set(use), use, (s, e)])
        if picks[0][0] != picks[-1][0]:
            self._keep_words(words, picks)
        out, last = [], 0
        for (text, _, _), (k, _, use, own) in zip(words, picks):
            s, e = use.get(k, own)
            k = last = max(k, last)
            a, b = self.at[k], self.at[k + 1]
            s, e = min(max(s, a), b), min(max(e, a), b)
            s = max(self.start[k] + s - a, out[-1][2] if out else 0.0)
            out.append((text, s, max(s, self.start[k] + e - a)))
        return out

    def _span(self, s, e):
        """這個時間碰到哪幾段。"""
        last = len(self.start) - 1
        first = min(max(bisect_right(self.at, s) - 1, 0), last)
        return set(range(first, min(max(bisect_left(self.at, e) - 1, first), last) + 1))

    @staticmethod
    def _far(words, rough):
        """重新對時間的時候，哪些字移動得太遠：同一個詞連講好幾次的時候常常對錯，那一串都用原本的時間。"""
        # 辨識模型常常把停頓後的第一個字拉長到前一句講完的地方（一個字 1.7 秒）：對到的時間在那個範圍裡面就不算遠
        move = [max(s0 - (s + e) / 2, (s + e) / 2 - e0, 0.0) + min(e0 - s0, 0.4) / 2
                for (_, s, e), (_, s0, e0) in zip(words, rough)]
        far = [m > FAR for m in move]
        for order in (range(1, len(far)), range(len(far) - 2, -1, -1)):
            for n in order:
                far[n] = far[n] or (move[n] > FAR / 2 and far[n - order.step])
        return far

    def _trust_rough(self, new, rough, far, voice):
        """兩個說法在不同段：要不要用辨識模型原本的時間。"""
        heard, before = self._heard(*new, voice), self._heard(*rough, voice)
        if heard != before:
            return before
        return heard and (far or len(self._span(*rough[:2])) < len(self._span(*new[:2])))

    @staticmethod
    def _keep_words(words, picks):
        """不要讓空白把一個詞切開（「哇／塞」「完蛋／了」）。只移動不確定的字，確定聽到在哪一邊的不動。"""
        owner = [n for n, (text, _, _) in enumerate(words) for _ in text]
        for a, b in word_spans("".join(text for text, _, _ in words)):
            n = owner[a]
            if b - a == 1 and n and words[n][0].strip() in FOLLOW and picks[n - 1][0] in picks[n][1]:
                picks[n][0] = picks[n - 1][0]
            inside = [picks[n] for n in sorted(set(owner[a:b]))]
            if len({p[0] for p in inside}) > 1:
                both = set.intersection(*(p[1] for p in inside))
                if both:
                    k = min(both, key=lambda k: (sum(p[0] != k for p in inside), -k))
                    for p in inside:
                        p[0] = k

    def _heard(self, s, e, k, voice):
        """第 k 段的這個時間，是不是真的有人聲。"""
        a, move = self.at[k], self.start[k] - self.at[k]
        return voice.spoken(max(s, a) + move, min(e, self.at[k + 1]) + move) >= HEARD

    def _part(self, s, e, voice):
        """這個字是在第幾段講的。"""
        last = len(self.start) - 1
        first = min(max(bisect_right(self.at, s) - 1, 0), last)
        for k in range(min(max(bisect_left(self.at, e) - 1, first), last), first, -1):
            over, a = e - self.at[k], self.start[k]
            if over >= OVER or voice.spoken(a, a + over) >= HEARD:
                return k
            b = self.end[k - 1]
            if over > self.at[k] - s and voice.spoken(b - (self.at[k] - s), b) < HEARD:
                return k  # 兩邊都聽不出來：看字比較靠近哪一邊
        return first


def forward(sentences):
    """每一句是分開換回影片時間的，偶爾會跑到上一句前面，字幕就會重疊，甚至結束比開始早。時間只能往後走。"""
    last = 0.0
    for words in sentences:
        out = []
        for text, s, e in words:
            s = max(s, last)
            last = e = max(s, e)
            out.append((text, s, e))
        yield out


def _weight(text):
    """這個詞大約有幾個音節。"""
    w = 0.0
    ascii_run = 0
    for ch in text:
        if ch.isascii():
            if ch.isdigit():
                w += 1
            elif ch.isalpha():
                ascii_run += 1
        elif ch.isalnum():
            w += 1
    return w + ascii_run * 0.4


def _split_cost(words):
    """在每個字前面停頓有多不合理（拆開一個詞、把「的」放到下一段開頭…）。"""
    text, at = "", []
    for w, _, _ in words:
        at.append(len(text))
        text += w
    inside = set()
    for s, e in word_spans(text):
        inside.update(range(s + 1, e))
    cost = [0.0] * len(words)
    for k in range(1, len(words)):
        before, after = text[:at[k]].rstrip(), text[at[k]:].lstrip()
        if not before or not after:
            continue
        a, b = before[-1], after[0]
        if a in "，。？！、,.?!":
            cost[k] = -0.4
        elif at[k] in inside:
            cost[k] = 1.0
        elif a.isdigit() and not b.isspace():
            cost[k] = 0.6
        else:
            cost[k] = 0.25 * (a in BAD_END) + 0.3 * dangling(before) + 0.4 * (b in BAD_START or b in PARTICLES) - 0.15 * (a in PARTICLES)
    return cost


def align(words, voice, lo=0.0, hi=1e9, exact=False):
    """
    words：[(文字, 開始, 結束), ...]，回傳時間校正後的同樣格式。
    lo、hi：前一句的結束、下一句的開始，不能超過。exact：這些時間重新對過了，很準。
    """
    words = [(w, float(s), float(e)) for w, s, e in words]
    n = len(words)
    if not n:
        return words
    regions = voice.between(max(lo, words[0][1] - 0.6), min(hi, words[-1][2] + 0.6))
    regions = [(max(a, lo), min(b, hi)) for a, b in regions if min(b, hi) - max(a, lo) > 0.04]
    if not regions:
        return words
    weight = [_weight(w) for w, _, _ in words]
    pre = [0.0, *np.cumsum(weight).tolist()]
    split = _split_cost(words)
    inf = float("inf")
    # cost[k][i]：前 k 段放了前 i 個字
    cost = [[inf] * (n + 1) for _ in range(len(regions) + 1)]
    back = [[0] * (n + 1) for _ in range(len(regions) + 1)]
    cost[0][0] = 0.0
    for k, (a, b) in enumerate(regions):
        prev, cur, bk = cost[k], cost[k + 1], back[k + 1]
        skip = min(b - a, 1.5) * 3.0  # 這一段沒有字（笑聲、雜音）
        for j in range(n + 1):
            if prev[j] < inf:
                cur[j], bk[j] = prev[j] + skip, j
        for i in range(n):
            if prev[i] == inf:
                continue
            ds = words[i][1] - a
            if abs(ds) > MAX_MOVE + (b - a):
                continue
            open_cost = prev[i] + min(abs(ds), 2.0) * W_TIME
            for j in range(i + 1, n + 1):
                de = words[j - 1][2] - b
                if de > MAX_MOVE:
                    break
                need = max(pre[j] - pre[i], 0.4) * SEC_PER_CHAR
                ratio = np.log(need / (b - a)) if b - a > 0.05 else 1.5
                # 塞太多字比放太少字更不合理（拉長音很常見，講話快兩倍以上很少見）
                fit = (ratio * W_TIGHT if ratio > 0 else -ratio * W_LOOSE) * min(1.0, 0.4 + need)
                c = open_cost + min(abs(de), 2.0) * W_TIME + fit
                if j < n:  # 在這裡停頓合不合理
                    pause = words[j][1] - words[j - 1][2]
                    c += split[j] * W_SPLIT - min(pause, 0.5) * W_PAUSE

                if c < cur[j]:
                    cur[j], bk[j] = c, i
    if cost[-1][n] == inf:
        return words
    out, j, parts = [None] * n, n, []
    for k in range(len(regions), 0, -1):
        i = back[k][j]
        if i < j:
            _fit(words, weight, i, j, regions[k - 1], out)
            parts.append((i, j))
        j = i
    if exact:
        _soften(words, parts[::-1], out, voice, lo, hi)
    return out


def _soften(words, parts, out, voice, lo, hi):
    """
    每一段開頭和結尾講得比較輕的字：字的時間說有在講、那裡也真的有聲音的話，放回來。
    parts：每一段是第幾個到第幾個字。
    """
    for i, j in parts:
        text, s, e = out[i]
        first = max(words[i][1], lo, words[i - 1][2] if i else lo)
        if 0 < s - first <= SOFT_IN:
            heard = voice.loud(first, s)
            if heard:
                s = max(first, heard[0] - 0.03)
                if i and out[i - 1][2] > s:  # 前一句的尾巴讓出來
                    out[i - 1] = (out[i - 1][0], min(out[i - 1][1], s), s)
                out[i] = (text, s, e)
        text, s, e = out[j - 1]
        last = min(words[j - 1][2], out[j][1] if j < len(out) else hi)
        if 0 < last - e <= SOFT_OUT:
            heard = voice.loud(e, last)
            if heard:
                out[j - 1] = (text, s, heard[1])


class Realigner:
    """一邊辨識一邊校正：收集幾句話，遇到停頓就把這一批對到聲音上。"""

    def __init__(self, voice, exact=False):
        """exact：字的時間重新對過了（見 align）。"""
        self.voice, self.exact = voice if isinstance(voice, Voice) else Voice(voice), exact
        self.batch = []   # 還沒校正的句子，每句是 [(文字, 開始, 結束), ...]
        self.last = 0.0   # 已經輸出到幾秒

    def add(self, words):
        """加入一句，回傳已經校正好的句子。"""
        out = []
        if self.batch and (words[0][1] - self.batch[-1][-1][2] >= 0.6 or sum(map(len, self.batch)) >= 60):
            # 時間很準的話，這一批只能到下一句開始為止：多留 0.3 秒的話，連著講的下一句就會晚 0.3 秒
            out = self.flush(words[0][1] + (0 if self.exact else 0.3))
        self.batch.append(words)
        return out

    def flush(self, hi=1e9):
        batch, self.batch = self.batch, []
        if not batch:
            return []
        words = align([w for s in batch for w in s], self.voice, self.last, hi, self.exact)
        self.last = max(self.last, words[-1][2])
        out, i = [], 0
        for s in batch:
            out.append(words[i:i + len(s)])
            i += len(s)
        return out


DIP, DIP_EXACT = 0.12, 0.06  # 兩句連著講的時候，在多近的地方找最安靜的點切開
LEAD, HOLD = 0.06, 0.2      # 字幕比聲音早一點點出現、講完多留一下，看起來才自然
JOIN = 0.3                  # 兩句的空檔比這個短就接起來，不要閃一下
MIN_SHOW = 0.6              # 一句最少顯示多久（後面有空檔的話）
SOLO_SHOW, SOLO_LATE = 0.4, 0.3  # 單獨的語助詞（哇、欸）最少顯示多久；為了這個，下一句最多可以晚幾秒出現


def polish(lines, voice, exact=False):
    """最後調整每句顯示的時間。lines 是產生器，一句一句進來。exact：時間重新對過了（見 align）。"""
    prev = None
    for line in _timed(lines, voice, DIP_EXACT if exact else DIP):
        if prev is not None:
            if prev.pop("alone", False):
                _linger(prev, line)
            yield _rounded(prev)
        prev = line
    if prev is not None:
        prev.pop("alone", None)
        yield _rounded(prev)


def _timed(lines, voice, span):
    prev = None
    for line in lines:
        line = dict(line)
        if prev is not None:
            gap = line["start"] - prev["end"]
            if gap < 0.03:  # 連著講的：切在兩個字中間最安靜的地方
                cut = voice.dip(line["start"], span)
                if prev["start"] + 0.2 < cut < line["end"] - 0.2:
                    prev["end"] = line["start"] = cut
            else:
                line["start"] = max(prev["end"] + gap / 2, line["start"] - LEAD)
                room = line["start"] - prev["end"]
                want = max(HOLD, MIN_SHOW - (prev["end"] - prev["start"]))
                prev["end"] = line["start"] if room < JOIN else prev["end"] + min(want, room)
            yield prev
        else:
            line["start"] = max(0.0, line["start"] - LEAD)
        prev = line
    if prev is not None:
        prev["end"] = min(prev["end"] + HOLD, voice.db.size / 100)
        yield prev


def _linger(prev, line):
    """prev 是單獨的語助詞，太短會一閃就過：多留一下，下一句晚一點點出現。"""
    want = prev["start"] + SOLO_SHOW
    if prev["end"] >= want:
        return
    if line["start"] < want:
        # 下一句自己也要留 0.3 秒；下一句也是語助詞的話，它會再往後借
        spare = SOLO_LATE if line.get("alone") else line["end"] - line["start"] - 0.3
        line["start"] += max(min(want - line["start"], SOLO_LATE, spare), 0.0)
        line["end"] = max(line["end"], line["start"] + 0.1)
    prev["end"] = max(prev["end"], min(want, line["start"]))


def _rounded(line):
    line["start"], line["end"] = round(line["start"], 3), round(line["end"], 3)
    return line


def _fit(words, weight, i, j, region, out):
    """
    把第 i～j-1 個詞放進 region。段落裡面保留模型原本的時間（實測比平均攤開準很多），
    只有跑到段落外面的詞才推進來，每個字至少留 0.08 秒。
    段落的頭尾可能是笑聲、喘氣或遊戲音效，所以字原本晚很多才開始的話，不會拉到段落的開頭。
    """
    a, b = region
    total = sum(weight[i:j]) or 1.0
    tight = min(0.08, (b - a) / total)
    t, left = a, total
    for k in range(i, j):
        if words[k][1] - t > LATE:
            t = max(t, min(words[k][1] - 0.05, b - tight * left))
        left -= weight[k]
        e = min(max(words[k][2], t + tight * weight[k]), b - tight * left)
        if k == j - 1:
            e = b if b - words[k][2] <= TAIL else max(e, min(b, words[k][2] + 0.3))
        e = max(e, t)
        out[k] = (words[k][0], t, e)
        t = e
