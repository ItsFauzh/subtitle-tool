"""
按「分割」時，決定哪幾個字放前一句、哪幾個字放後一句。

切的時間就是播放線的位置，不會挪動。文字只看時間比例不準（不知道講到哪裡），
所以把那一句的聲音重新聽一次，找出每個字的時間，再選離播放線最近的兩個詞中間分開。
聽聲音的模型和智慧斷句是同一個；還沒下載的話，改用音量估計每個字的時間。
"""

import os
import re
import threading

import jieba
import numpy as np

from mcwords import FUNC, _t2s
from segmenter import word_spans

RATE = 16000
PAD = 0.3      # 前後多聽幾秒
NEAR = 0.35    # 前後一句離多近（秒）就一起聽：連著講的話，不一起聽會把隔壁的字也算進來
PLAIN = {_t2s.convert(c) for c in FUNC}  # 一個字的詞裡，平常就會自己出現的（這、那、個）：用簡體比對，繁體和簡體的字幕都一樣
THREADS = max(2, (os.cpu_count() or 4) // 2)  # 只用一半的處理器聽：全部用的話，影片播放時會頓一下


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
                word_spans("先載入詞典")
                import smart_break as sb
                from huggingface_hub import hf_hub_download
                for f in sb.ALIGN_FILES:
                    hf_hub_download(sb.ALIGN_REPO, f, revision=sb.ALIGN_REV, cache_dir=root, local_files_only=True)
                self.listener = sb.Listener(root, THREADS)
            except Exception:  # noqa: BLE001  沒有模型也可以分割，只是用估計的
                self.tried = False  # 之後下載好了就可以用

    def spots(self, key, load, start, end, text, before=None, after=None, root=None):
        """
        這一句可以切的地方：[[第幾個字, 前一個詞講完的時間, 下一個詞開始的時間], ...]。
        load(從第幾秒, 到第幾秒)：讀那一段的聲音（16000 Hz）。key：是哪一條聲音，用來記住聽過的。
        before、after：同一條聲音的前一句、後一句 (文字, 開始, 結束)，沒有是 None。
        """
        self.warm(root)
        before = before if before and start - before[2] < NEAR else None
        after = after if after and after[1] - end < NEAR else None
        key = (*key, start, end, text, before, after)
        with self.lock:
            if key not in self.heard:
                if len(self.heard) >= 200:
                    self.heard.clear()
                times = self._char_times(load, start, end, text, before, after)
                out = []
                for k in places(text):
                    j = k - 1
                    while j > 0 and text[j].isspace():
                        j -= 1
                    out.append([k, round(float(times[j][1]), 3), round(float(times[k][0]), 3)])
                self.heard[key] = out
            return self.heard[key]

    def _char_times(self, load, start, end, text, before, after):
        if self.listener:
            try:
                said = [x for x in (before, (text, start, end), after) if x]
                lo = max(0.0, said[0][1] - (0 if before else PAD))
                clip = load(lo, said[-1][2] + (0 if after else PAD))
                got = self.listener._batch([[(c, s, e) for c in t] for t, s, e in said], clip, lo)
                return [(a, b) for _, a, b in got[1 if before else 0]]
            except Exception:  # noqa: BLE001
                pass
        lo = max(0.0, start - PAD)
        return guess(text, loudness(load(lo, end + PAD)), lo, start, end)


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


def joints(text):
    """斷詞有時會把兩句話黏成一個詞（欸這邊、那現在）：兩邊都是平常的詞，就也可以切。"""
    simp = _t2s.convert(text)
    if len(simp) != len(text):
        return set()
    out, pos, last = set(), 0, False
    for w in jieba.cut(simp, HMM=False):
        plain = len(w) > 1 or w in PLAIN
        if plain and last:
            out.add(pos)
        pos, last = pos + len(w), plain
    return out


def places(text):
    """可以切的地方：詞和詞中間，不會切開一個詞、英文單字或數字，也不會讓標點跑到開頭。"""
    out = []
    for k in sorted({k for k, _ in word_spans(text)} | joints(text)):
        before, after = text[:k].rstrip(), text[k:].lstrip()
        if not re.search(r"\w", before) or not re.search(r"\w", after) or text[k].isspace() or not after[0].isalnum():
            continue
        if text[k - 1].isascii() and text[k - 1].isalnum() and text[k].isascii():
            continue
        out.append(k)
    return out or [k for k in range(1, len(text)) if text[:k].strip() and text[k:].strip()]  # 只有一個詞：只好切開
