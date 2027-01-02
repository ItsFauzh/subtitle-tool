"""
逐字稿：使用者有稿子的話，用稿子的字修正聽錯的地方。

錄影的時候常常會改詞，所以不是照抄稿子：每一句先找出對到稿子的哪裡，
  1. 讀音幾乎一樣的字，換成稿子的字（在來 → 再來）
  2. 讀音有點像的，告訴辨識模型稿子怎麼寫，再聽一次，真的聽到才換（小賣店 → 小麥店）
  3. 整段聽爛的（中間好幾個字都和稿子不一樣）：不給提示再聽一次，說法變了表示沒聽清楚，才用稿子的
  4. 多講、少講、換句話說的地方都照實際講的，稿子有但是沒講的不會出現
  5. 本來就聽對的麥塊用詞不動：稿子可能是別的軟體聽出來的 SRT，裡面也有錯字（絲綢鎬 → 絲綢稿）
  6. 聽到的和稿子寫的已經一樣：誰都不能改，麥塊用詞的修正也不行（稿子 → 鎬子）
  7. 每個改動都再比對一次聲音，臨場講的詞和稿子不一樣很常見：換成稿子的字以後明顯更不像，就照原本聽到的（再來幾個 → 再再幾個）
"""

import re
from collections import Counter, defaultdict
from itertools import accumulate

import jieba

from mcwords import FUNC, Fixed, _far, _ordinary, _protected, _swap, _t2s, _word_edges, names

SAME, LIKE = 0.3, 0.68   # 讀音差多少以內：直接換、要再聽一次才換
HOMO = 0.06              # 讀音一樣（聲調可以不同）
MATCH = 0.5              # 一句話至少要有這麼多字對得上，才算是在講稿子的這一段
GAP = 0.55               # 多一個字或少一個字的代價
SOUND = set("啊阿哎唉欸誒喔哦噢哼亨嗯恩呃吧嘛耶呀啦哈嘿呵嘖呦唷喲齁吼嘞囉嘍")  # 語助詞照聽到的，稿子常常隨便寫
SAME_MAN = set("他她它牠祂")  # 聲音一模一樣，照稿子寫的
TOOLS = set("劍鎬斧鍬鋤弓弩箭")  # 一個字的麥塊東西
# 換上稿子的字以後，這段聲音的分數最多可以掉多少（分數是模型給的，越負越不像）：
DROP, DROP_LOST, DROP_NAME = 4.8, 10, 13  # 換一兩個字、整段聽爛、自己寫的稿子裡字典沒有的詞（名字、諧音）


def _cjk(c):
    return "\u3400" <= c <= "\u9fff"


def _key(text):
    return "".join(c for c in text.lower() if c.isalnum())


class Script:
    def __init__(self, text, minecraft=False):
        self.minecraft = minecraft and self._about_minecraft(text)
        self.rough = not re.search("[，。！？、,!?]", text)  # 沒有標點：多半是別的軟體聽出來的字幕，裡面也會有錯字
        lines = []
        for line in text.replace("\r", "").split("\n"):
            line = re.sub(r"^\s*[^\s：:，。！？,.!?]{1,8}\s*(?:：|:(?!\d))", "", line)  # 「小麥：」是誰在講話，不是台詞
            lines.append(_key(re.sub(r"[（(【\[][^）)】\]]*[）)】\]]", "", line)))  # （跳起來）是動作
        self.text = "".join(lines)
        self.terms = self._terms(self.text)
        self.at = 0  # 上一句對到哪裡：稿子裡一樣的話講好幾次時，選最近的
        self.pairs = defaultdict(list)
        for i in range(len(self.text) - 1):
            self.pairs[self.text[i:i + 2]].append(i)
        # 稿子裡講過兩次以上、平常不會講的詞，多半是名字
        words = Counter(w for line in lines for w in jieba.cut(line) if 2 <= len(w) <= 4 and all(map(_cjk, w)))
        self.rare = set()  # 自己寫的稿子裡，第幾個字是字典沒有的詞
        for line, at in zip([] if self.rough else lines, accumulate(map(len, lines), initial=0)):
            for w in jieba.cut(_t2s.convert(line)):
                if len(w) > 1 and not jieba.dt.FREQ.get(w):
                    self.rare.update(range(at, at + len(w)))
                at += len(w)
        self.names = [w for w, n in words.items() if n > 1 and not _ordinary(w) and not self._plain(w)]

    @staticmethod
    def _about_minecraft(text):
        """稿子夠長、卻幾乎沒有麥塊才有的詞：這支影片不是在講麥塊，不要套麥塊用詞。"""
        text = text.replace("台", "臺")
        if len(_key(text)) < 200:
            return True
        return sum(w in text and not _ordinary(w) for w in names() if len(w) > 1) >= 2

    def __bool__(self):
        return len(self.text) >= 2

    @staticmethod
    def _plain(word):
        """有「我、給、這、然後」這種字的不是名字，是剛好講了好幾次的話（給我、太大）。「阿傑」的阿可以。"""
        return bool((FUNC | SOUND).intersection(word.removeprefix("阿")) or "然後" in word)

    def _terms(self, text):
        """第幾個字是麥塊用詞的一部分。"""
        return _protected(text.replace("台", "臺")) if self.minecraft else set()

    def _near(self, heard):
        """這句話大概在稿子的哪裡：[(開始, 結束), ...]，最可能的在前面。"""
        votes = Counter()
        for j in range(len(heard) - 1):
            spots = self.pairs.get(heard[j:j + 2], ())
            for i in spots:
                votes[(i - j) // 6] += 1 / len(spots)
        tops = sorted(votes, key=lambda k: (-votes[k] - votes.get(k + 1, 0), abs(k * 6 - self.at)))[:3]
        out = [k * 6 for k in tops] + [self.at]
        return [(max(0, a - 12), min(len(self.text), a + len(heard) + 24)) for a in out]

    def _align(self, heard, lo, hi):
        """聽到的整句，對到稿子 lo～hi 裡面的一段。回傳 (像不像 0~1, [(稿子第幾個字, 聽到的第幾個字), ...])。"""
        part = self.text[lo:hi]
        n, m = len(heard), len(part)
        cost = [[0.0] * (m + 1)] + [[i * GAP] + [0.0] * m for i in range(1, n + 1)]
        for i in range(1, n + 1):
            row, up, h = cost[i], cost[i - 1], heard[i - 1]
            for j in range(1, m + 1):
                row[j] = min(up[j - 1] + (0 if h == part[j - 1] else .1 + _far(h, part[j - 1])),
                             up[j] + GAP, row[j - 1] + GAP)
        j = min(range(m + 1), key=lambda k: cost[n][k])
        i, pairs, good = n, [], 0
        while i and j:
            far = 0 if heard[i - 1] == part[j - 1] else .1 + _far(heard[i - 1], part[j - 1])
            if abs(cost[i][j] - cost[i - 1][j - 1] - far) < 1e-9:
                i, j = i - 1, j - 1
                pairs.append((lo + j, i))
                good += far <= SAME + .1
            elif abs(cost[i][j] - cost[i - 1][j] - GAP) < 1e-9:
                i -= 1
            else:
                j -= 1
        return good / max(1, n), pairs[::-1]

    def _find(self, heard):
        best = max((self._align(heard, a, b) for a, b in dict.fromkeys(self._near(heard)) if b > a),
                   key=lambda r: r[0], default=(0, []))
        return best

    def like(self, text):
        """這段話像不像稿子裡寫的：0～1。"""
        heard = _key(text)
        return self._find(heard)[0] if len(heard) >= 3 else 0

    def wrote(self, old, new):
        """
        自動修正、臺灣用語想把 old 換成 new：使用者自己寫的稿子裡就是寫 old 的話，不要換。
        （沒有標點的稿子多半是別的軟體聽出來的，不能當作使用者的意思。）
        """
        old, new = _key(old), _key(new)
        return not self.rough and bool(old) and old in (self.text.replace(new, "\n") if old in new else self.text)

    def allows(self, text, a, b, term):
        """
        麥塊用詞的修正想把 text 的第 a～b 個字換成 term，稿子同不同意。
        稿子對得到這個地方的話：已經一樣的不准換；使用者自己寫的稿子，這裡有寫 term 才換。對不到就照原本的規則。
        """
        heard = _key(text)
        i, j = len(_key(text[:a])), len(_key(text[:b]))
        good, pairs = self._find(heard) if len(heard) >= 2 else (0, [])
        if good < MATCH:
            return True
        same = {y: x for x, y in pairs if heard[y] == self.text[x]}
        left, right = max((y for y in same if y < i), default=None), min((y for y in same if y >= j), default=None)
        lo = pairs[0][0] if left is None else same[left] + i - left
        hi = pairs[-1][0] + 1 if right is None else same[right] - (right - j)
        wrote = self.text[max(0, lo):max(0, hi)]
        if wrote == heard[i:j]:  # 稿子也這樣寫。別的軟體聽出來的稿子可能錯得一樣（絲綢稿），平常的詞才算數
            return self.rough and not _ordinary(wrote)
        return self.rough or _key(term) in self.text[max(0, lo - 2):hi + 2]

    def correct(self, words, listen, score=None):
        """
        修正一句話。words：[(文字, 開始, 結束), ...]。listen(開始秒, 結束秒, 提示) → 重新聽一次的文字。
        score(開始秒, 結束秒, [文字, ...]) → 這段聲音和每一種文字有多像（越大越像）；沒有就不比對。
        換過的字是 Fixed，編輯器會標「換過」，可以改回去。
        """
        where = [(n, k) for n, (w, _, _) in enumerate(words) for k, c in enumerate(w) if c.isalnum()]
        heard = "".join(words[n][0][k].lower() for n, k in where)
        if len(where) != len(heard) or not heard:
            return words
        def fits(a, b, want, drop, heard=heard):
            """第 a～b 個字換成 want，聲音還像不像。"""
            if score is None or self._terms(want) or (self.minecraft and TOOLS.intersection(want)):
                return True  # 麥塊用詞本來就少見，分數一定比較低，不能這樣比
            old, now = score(words[0][1], words[-1][2], [heard, heard[:a] + want + heard[b:]])
            return now >= old - drop

        new, good, pairs = {}, 0, []
        if len(heard) >= 2:
            good, pairs = self._find(heard)
        if good >= MATCH:
            self.at = pairs[-1][0] + 1
            unsure, right = [], self._terms(heard)
            for run in self._runs(heard, pairs):
                if any(j in right and i not in self.terms for i, j in run):
                    continue
                if any(heard[j] in SOUND or self.text[i] in SOUND or not _cjk(heard[j]) or not _cjk(self.text[i])
                       for i, j in run):
                    continue
                far = [_far(heard[j], self.text[i]) for i, j in run]
                small = any(heard[j] in FUNC or self.text[i] in FUNC for i, j in run)  # 「是、的、這」換錯意思就變了
                want = "".join(self.text[i] for i, j in run)
                if max(far) <= (HOMO if small else SAME):
                    name = any(i in self.rare for i, j in run)
                    if all(heard[j] in SAME_MAN for i, j in run) or \
                            fits(run[0][1], run[-1][1] + 1, want, DROP_NAME if name else DROP):
                        new.update({j: self.text[i] for i, j in run})
                elif len(run) <= 3 and sum(far) / len(far) <= LIKE and len(heard) >= 4:
                    unsure.append(run)
            if unsure:
                again = _key(listen(words[0][1], words[-1][2], [self.text[pairs[0][0]:pairs[-1][0] + 1]]))
                for run in unsure:
                    a, b = run[0][0], run[-1][0] + 1
                    if self.text[max(pairs[0][0], a - 1):min(pairs[-1][0] + 1, b + 1)] in again and \
                            fits(run[0][1], run[-1][1] + 1, self.text[a:b], DROP):
                        new.update({j: self.text[i] for i, j in run})
            words, where, heard, new = self._garbled(words, where, heard, new, pairs, listen, fits)
        right = self._terms(heard)
        for name in self.names:  # 稿子裡的名字，在沒有寫進稿子的話裡也會出現
            for a in range(len(heard) - len(name) + 1):
                spot = range(a, a + len(name))
                if right.intersection(spot) and len(self._terms(name)) < len(name):
                    continue
                said = "".join(new.get(j, heard[j]) for j in spot)
                if said != name and said not in self.text and max(map(_far, said, name)) <= HOMO and \
                        fits(a, a + len(name), name, DROP, heard):
                    new.update(zip(spot, name))
        return self._put(words, where, new) if new else words

    def _garbled(self, words, where, heard, new, pairs, listen, fits):
        """前後都對得上、中間好幾個字完全不一樣的地方：不確定有沒有聽清楚，再聽兩次決定。"""
        # 只用一模一樣的字當兩邊的界線；中間剛好有一個字讀音很像（是／實）不算對上
        same = [(i, j) for i, j in pairs if heard[j] == self.text[i] or (heard[j] in SOUND and self.text[i] in SOUND)]
        holes = [(a, b) for a, b in zip(same, same[1:]) if 3 <= b[0] - a[0] - 1 <= 10 and 3 <= b[1] - a[1] - 1 <= 10]
        if not holes:
            return words, where, heard, new
        span = words[0][1], words[-1][2]
        plain = _key(listen(*span, []))
        told = _key(listen(*span, [self.text[pairs[0][0]:pairs[-1][0] + 1]]))
        spots, right = [], self._terms(heard)
        for (i, j), (i2, j2) in holes:
            want = self.text[i + 1:i2]
            terms = "".join(heard[k] if k in right else " " for k in range(j + 1, j2)).split()
            if any(t in plain and t not in want for t in terms):  # 再聽一次還是這個麥塊用詞：沒有聽錯
                continue
            if heard[j + 1:j2] not in plain and self.text[i] + want in told and fits(j + 1, j2, want, DROP_LOST):
                spots.append((j + 1, j2, want))
        if not spots:
            return words, where, heard, new
        words = self._put(words, where, new) if new else words
        starts, pos = [], 0
        for w, _, _ in words:
            starts.append(pos)
            pos += len(w)
        where = [(n, k) for n, (w, _, _) in enumerate(words) for k, c in enumerate(w) if c.isalnum()]
        char = [starts[n] + k for n, k in where]
        words = _swap(words, [(char[a], char[b - 1] + 1, want) for a, b, want in spots])
        where = [(n, k) for n, (w, _, _) in enumerate(words) for k, c in enumerate(w) if c.isalnum()]
        return words, where, "".join(words[n][0][k].lower() for n, k in where), {}

    def _runs(self, heard, pairs):
        """連續幾個字都和稿子不一樣的地方，前後要接著一樣的字。多講或少講的地方不算。"""
        run = []
        for n, (i, j) in enumerate(pairs):
            if run and (i, j) != (run[-1][0] + 1, run[-1][1] + 1):
                run = []  # 中間多了或少了字：那裡是換句話說
                broken = True
            else:
                broken = n > 0 and (i, j) != (pairs[n - 1][0] + 1, pairs[n - 1][1] + 1)
            if heard[j] == self.text[i]:
                if run:
                    yield run
                run = []
            elif run or not broken:
                run.append((i, j))
        if run:
            yield run

    @staticmethod
    def _put(words, where, new):
        out = [list(w) for w, _, _ in words]
        for j, c in new.items():
            n, k = where[j]
            out[n][k] = c
        items = [(w if "".join(o) == w else Fixed("".join(o), getattr(w, "was", w)), s, e)
                 for o, (w, s, e) in zip(out, words)]
        # 只有一個字的話，和同一個詞的其他字合在一起（在→再 變成 在來→再來），改回原本的字時才不會改到別的地方
        edges, done, pos = _word_edges("".join(w for w, _, _ in items)), [], 0
        for w, s, e in items:
            if done and pos not in edges and (isinstance(w, Fixed) or isinstance(done[-1][0], Fixed)):
                old, start, _ = done[-1]
                done[-1] = (Fixed(old + w, getattr(old, "was", old) + getattr(w, "was", w)), start, e)
            else:
                done.append((w, s, e))
            pos += len(w)
        return done
