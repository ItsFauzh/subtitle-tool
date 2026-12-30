"""
校正每個字的時間。

辨識模型給的字時間常常差 0.2～0.5 秒，句子中間停頓了也看不出來，字幕就會太早或太晚切。
這裡先從聲音找出「真的有人在講話」的每一段，再決定哪些字屬於哪一段（動態規劃）：
  - 字原本的時間離這一段越近越好
  - 這一段的長度要裝得下這些字（正常講話大約一秒 4～6 個字）
  - 盡量不要把一個詞拆到兩段
最後修正段落開頭和結尾的時間；段落裡面的字保留原本的時間。
"""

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


def _speech_prob(audio):
    """每 10 毫秒是人聲的機率（Silero，faster-whisper 內建）。"""
    from faster_whisper.vad import get_vad_model
    pad = (-audio.size) % 512
    p = np.asarray(get_vad_model()(np.pad(audio, (0, pad)))).reshape(-1)
    n = audio.size // HOP
    return p[np.minimum(np.arange(n) * HOP // 512, p.size - 1)]


def _runs(mask):
    e = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


class Voice:
    """一條聲音裡，哪些時間真的有人在講話。"""

    def __init__(self, audio):
        self.db = _energy(audio)
        prob = _speech_prob(audio)
        n = self.db.size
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
        return [r for r in self.regions if r[1] > a and r[0] < b]

    def dip(self, t, span=0.12):
        """t 附近最安靜的時間點。"""
        c = int(round(t * 100))
        r = int(span * 100)
        a, b = max(0, c - r), min(self.db.size, c + r + 1)
        if b - a < 3:
            return t
        cost = self.db[a:b] + np.abs(np.arange(a, b) - c) * 0.35
        return (a + int(cost.argmin())) / 100 + 0.005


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


def align(words, voice, lo=0.0, hi=1e9):
    """
    words：[(文字, 開始, 結束), ...]，回傳時間校正後的同樣格式。
    lo、hi：前一句的結束、下一句的開始，不能超過。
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
    out, j = [None] * n, n
    for k in range(len(regions), 0, -1):
        i = back[k][j]
        if i < j:
            _fit(words, weight, i, j, regions[k - 1], out)
        j = i
    return out


class Realigner:
    """一邊辨識一邊校正：收集幾句話，遇到停頓就把這一批對到聲音上。"""

    def __init__(self, voice):
        self.voice = voice if isinstance(voice, Voice) else Voice(voice)
        self.batch = []   # 還沒校正的句子，每句是 [(文字, 開始, 結束), ...]
        self.last = 0.0   # 已經輸出到幾秒

    def add(self, words):
        """加入一句，回傳已經校正好的句子。"""
        out = []
        if self.batch and (words[0][1] - self.batch[-1][-1][2] >= 0.6 or sum(map(len, self.batch)) >= 60):
            out = self.flush(words[0][1] + 0.3)
        self.batch.append(words)
        return out

    def flush(self, hi=1e9):
        batch, self.batch = self.batch, []
        if not batch:
            return []
        words = align([w for s in batch for w in s], self.voice, self.last, hi)
        self.last = max(self.last, words[-1][2])
        out, i = [], 0
        for s in batch:
            out.append(words[i:i + len(s)])
            i += len(s)
        return out


LEAD, HOLD = 0.06, 0.2      # 字幕比聲音早一點點出現、講完多留一下，看起來才自然
JOIN = 0.3                  # 兩句的空檔比這個短就接起來，不要閃一下
MIN_SHOW = 0.6              # 一句最少顯示多久（後面有空檔的話）
SOLO_SHOW, SOLO_LATE = 0.4, 0.3  # 單獨的語助詞（哇、欸）最少顯示多久；為了這個，下一句最多可以晚幾秒出現


def polish(lines, voice):
    """最後調整每句顯示的時間。lines 是產生器，一句一句進來。"""
    prev = None
    for line in _timed(lines, voice):
        if prev is not None:
            if prev.pop("alone", False):
                _linger(prev, line)
            yield _rounded(prev)
        prev = line
    if prev is not None:
        prev.pop("alone", None)
        yield _rounded(prev)


def _timed(lines, voice):
    prev = None
    for line in lines:
        line = dict(line)
        if prev is not None:
            gap = line["start"] - prev["end"]
            if gap < 0.03:  # 連著講的：切在兩個字中間最安靜的地方
                cut = voice.dip(line["start"])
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
