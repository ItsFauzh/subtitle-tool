"""
按「分割」時，決定字幕要切在哪個字、哪個時間。

只看播放線的位置不夠準：文字不知道講到哪裡，播放中按下去也一定會晚一點點。
所以把那一句的聲音重新聽一次，找出每個字的時間，再切在離播放線最近的兩個詞中間：
  - 連著講的：切在兩個詞中間最安靜的地方
  - 中間有停頓的：切在下一個詞快要開口的時候
聽聲音的模型和智慧斷句是同一個；還沒下載的話，改用音量估計每個字的時間。
"""

import re
import threading

import numpy as np

from segmenter import word_spans

RATE = 16000
PAD = 0.3      # 前後多聽幾秒
REACT = 0.2    # 播放中按下去，大約比聽到的晚幾秒
MIN_PART = 0.1  # 切出來的每一句最短幾秒
FAR = 1.0      # 找到的位置離播放線超過這麼多秒：文字和聲音對不起來，不要相信
AFTER = -0.02   # 切點離模型說的開口時間幾秒（負的是早一點）；用別的字幕對照過，這樣誤差最小


class Cutter:
    def __init__(self):
        self.lock = threading.Lock()
        self.listener = None
        self.tried = False
        self.heard = {}  # 聽過的句子，復原後再切一次就不用重聽

    def warm(self, root=None):
        """先載入聽聲音的模型（大約 4 秒），第一次分割就不用等。沒下載過就不載入，也不會在這裡下載。"""
        with self.lock:
            if self.tried:
                return
            self.tried = True
            try:
                import smart_break as sb
                from huggingface_hub import hf_hub_download
                for f in sb.ALIGN_FILES:
                    hf_hub_download(sb.ALIGN_REPO, f, revision=sb.ALIGN_REV, cache_dir=root, local_files_only=True)
                self.listener = sb.Listener(root)
            except Exception:  # noqa: BLE001  沒有模型也可以分割，只是用估計的
                self.tried = False  # 之後下載好了就可以用

    def cut(self, key, load, start, end, text, t, playing=False, root=None):
        """
        回傳 (前一句的文字, 後一句的文字, 切在第幾秒)，不能切的話回傳 None。
        load(從第幾秒, 到第幾秒)：讀那一段的聲音（16000 Hz）。key：是哪一條聲音，用來記住聽過的。
        """
        self.warm(root)
        key = (*key, start, end, text)
        with self.lock:
            if key not in self.heard:
                lo = max(0.0, start - PAD)
                clip = load(lo, end + PAD)
                db = loudness(clip)
                if len(self.heard) >= 50:
                    self.heard.clear()
                self.heard[key] = lo, db, self._char_times(clip, db, lo, start, end, text)
            lo, db, times = self.heard[key]
        return choose(text, times, db, lo, start, end, t - REACT if playing else t)

    def _char_times(self, clip, db, lo, start, end, text):
        if self.listener:
            try:
                got = self.listener._batch([[(c, start, end) for c in text]], clip, lo)[0]
                return [(a, b) for _, a, b in got]
            except Exception:  # noqa: BLE001
                pass
        return guess(text, db, lo, start, end)


def loudness(clip):
    """每 10 毫秒的音量。"""
    from aligner import HOP, _energy
    return _energy(clip) if clip.size >= HOP * 3 else np.full(3, -100.0)


def guess(text, db, lo, start, end):
    """沒有模型時：只算有聲音的時間，把字平均放進去。"""
    a, b = int((start - lo) * 100), int((end - lo) * 100)
    part = db[a:b]
    if part.size < 2:
        return [(start, end)] * len(text)
    quiet, loud = np.percentile(part, 10), np.percentile(part, 95)
    voiced = np.where(part > quiet + 0.4 * (loud - quiet), 1.0, 0.02)
    done = np.r_[0, np.cumsum(voiced)] / voiced.sum()
    weight = [0.0 if not c.isalnum() else 0.4 if c.isascii() and c.isalpha() else 1.0 for c in text]
    pos = np.r_[0, np.cumsum(weight)] / (sum(weight) or 1.0)
    at = lo + (a + np.interp(pos, done, np.arange(done.size))) / 100
    return list(zip(at[:-1].tolist(), at[1:].tolist()))


def places(text):
    """可以切的地方：詞和詞中間，不會切開一個詞、英文單字或數字，也不會讓標點跑到開頭。"""
    out = []
    for k, _ in word_spans(text):
        before, after = text[:k].rstrip(), text[k:].lstrip()
        if not re.search(r"\w", before) or not re.search(r"\w", after) or text[k].isspace() or not after[0].isalnum():
            continue
        if text[k - 1].isascii() and text[k - 1].isalnum() and text[k].isascii():
            continue
        out.append(k)
    return out or [k for k in range(1, len(text)) if text[:k].strip() and text[k:].strip()]  # 只有一個詞：只好切開


def quiet_point(db, lo, before, after):
    """before（前一個詞講完）到 after（下一個詞開始）附近，下一個詞開口前最後安靜的時間點。"""
    c = int(round((after - lo) * 100))
    a = max(0, int((max(before, after - 0.3) - lo) * 100) - 6)
    part = db[a:max(a + 1, min(db.size, c + round(AFTER * 100)))]
    if part.size < 3:
        return after
    return lo + (a + int(np.flatnonzero(part <= part.min() + 4)[-1])) / 100 + 0.005


def choose(text, times, db, lo, start, end, t):
    best = None
    for k in places(text):
        j = k - 1
        while j > 0 and text[j].isspace():
            j -= 1
        before, after = times[j][1], times[k][0]
        off = max(before - t, t - after, 0.0)  # 播放線在停頓裡面，就是切這裡
        if best is None or off < best[0]:
            best = off, k, before, after
    if best is None or end - start < MIN_PART * 2:
        return None
    off, k, before, after = best
    at = quiet_point(db, lo, before, after) if off <= FAR else t
    at = min(max(at, start + MIN_PART), end - MIN_PART)
    return text[:k].strip(), text[k:].strip(), round(float(at), 3)
