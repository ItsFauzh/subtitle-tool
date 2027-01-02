"""
我的詞庫：常用詞彙 + 自動修正，存在 lexicon.json。

  - 常用詞彙：辨識時提示模型（Whisper 能參考的長度有限，只取前面一部分）
  - 內建詞彙表：presets/*.txt，例如 Minecraft
  - 自動修正：辨識完把「錯誤」換成「正確」，沒有數量限制
"""

import json
import os
import re
import shutil
import time

from paths import APP_DIR, DATA_DIR

LEX_FILE = DATA_DIR / "lexicon.json"
BACKUP_FILE = DATA_DIR / "lexicon.bak.json"  # 詞庫壞掉時用這份
PRESET_DIR = APP_DIR / "presets"
HOTWORD_BUDGET = 70  # 給模型參考的詞彙總字數上限（太長會擠掉辨識空間）

DEFAULT = {
    "vocab": [],
    "fixes": [["終界王", "終界龍"], ["製建臺", "製箭臺"], ["製建台", "製箭臺"], ["巖漿", "岩漿"]],
    "presets": ["minecraft"],
}


def split_words(text):
    return [w for w in re.split(r"[\s,，、;；]+", text or "") if w]


def preset_names():
    return sorted(p.stem for p in PRESET_DIR.glob("*.txt"))


def preset_words(name):
    path = PRESET_DIR / f"{name}.txt"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def _read(path):
    """沒有這個檔案是 None，內容壞掉是 ValueError，被別的程式鎖住是 RuntimeError。"""
    for wait in (.1, .3, .6, None):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return None
        except OSError as e:  # 常常是防毒軟體正在看，等一下就好
            if wait is None:
                raise RuntimeError("詞庫暫時讀不到，請稍等一下再試") from e
            time.sleep(wait)
    if not isinstance(data, dict):
        raise ValueError("詞庫的內容不對")
    return data


def load():
    """讀不到的時候不能當成空的：之後一儲存，原本的詞就被蓋掉了。"""
    try:
        data = _read(LEX_FILE)
    except ValueError:
        shutil.copy2(LEX_FILE, DATA_DIR / "lexicon.broken.json")
        data = None
    if data is None:
        try:
            data = _read(BACKUP_FILE) or {}
        except ValueError:
            data = {}
    lex = {**DEFAULT, **{k: v for k, v in data.items() if k in DEFAULT}}
    return clean(lex)


def clean(lex):
    vocab = lex.get("vocab", [])
    if isinstance(vocab, str):
        vocab = split_words(vocab)
    vocab = list(dict.fromkeys(str(w).strip() for w in vocab if str(w).strip()))[:500]
    fixes, seen = [], set()
    for pair in lex.get("fixes", []):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        wrong, right = str(pair[0]).strip(), str(pair[1]).strip()
        if wrong and wrong != right and wrong not in seen:
            seen.add(wrong)
            fixes.append([wrong, right])
    presets = [p for p in lex.get("presets", []) if p in preset_names()]
    return {"vocab": vocab, "fixes": fixes[:2000], "presets": presets}


def save(lex):
    lex = clean(lex)
    tmp = LEX_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(lex, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, LEX_FILE)
    try:
        shutil.copy2(LEX_FILE, BACKUP_FILE)
    except OSError:  # 備份沒存到沒關係，下次再存
        pass
    return lex


def all_words(lex, extra=()):
    """要給模型參考的詞：額外指定的、自己的詞彙、修正後的正確詞優先，再來是內建詞彙表。"""
    words = list(extra) + lex["vocab"]
    words += [right for _, right in reversed(lex["fixes"])]  # 最近學到的優先
    for p in lex["presets"]:
        words += preset_words(p)
    return list(dict.fromkeys(words))


def hotwords(words, budget=HOTWORD_BUDGET):
    out, used = [], 0
    for w in words:
        if used + len(w) > budget:
            break
        out.append(w)
        used += len(w) + 1
    return out


def suggest_fix(old, new):
    """
    使用者把 old 改成 new，找出「錯誤詞 → 正確詞」。
    例如「這是終界王耶」→「這是終界龍耶」得到「終界王 → 終界龍」（以正確句子的斷詞決定範圍）。
    只是新增或刪除字、或改動太大時回傳 None。
    """
    from segmenter import add_words, word_spans
    add_words(all_words(load()))
    p = 0
    while p < len(old) and p < len(new) and old[p] == new[p]:
        p += 1
    s = 0
    while s < len(old) - p and s < len(new) - p and old[-1 - s] == new[-1 - s]:
        s += 1
    a0, a1, b0, b1 = p, len(old) - s, p, len(new) - s
    if a1 <= a0 or b1 <= b0 or a1 - a0 > 6 or b1 - b0 > 6:
        return None
    spans = word_spans(new)
    # 把改動的範圍擴大到完整的詞
    nb0 = next(st for st, en in spans if en > b0)
    nb1 = next(en for st, en in spans if st <= b1 - 1 < en)
    a0, a1 = a0 - (b0 - nb0), a1 + (nb1 - b1)
    b0, b1 = nb0, nb1
    # 太短（例如只改一個字的詞）就再帶一個相鄰的詞，避免誤換
    if a1 - a0 < 2:
        left = [st for st, en in spans if en == b0]
        right = [en for st, en in spans if st == b1]
        if left and not new[left[0]:b0].isspace():
            a0, b0 = a0 - (b0 - left[0]), left[0]
        elif right and not new[b1:right[0]].isspace():
            a1, b1 = a1 + (right[0] - b1), right[0]
    wrong, right_word = old[a0:a1].strip(), new[b0:b1].strip()
    if len(wrong) < 2 or re.search(r"\s", wrong) or wrong == right_word or not right_word:
        return None
    return [wrong, right_word]


_ENGLISH = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*(?:[ ,\-]+[A-Za-z]+(?:['’][A-Za-z]+)*)*")  # 連在一起的一段英文
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


def capital_each(s, before=""):
    """
    每個英文字的第一個字母大寫：oh my god → Oh My God。before：s 前面的字，用來知道開頭是不是接著一個字的中間。
    縮寫（TNT、PVP）和 iPhone 照原樣；整段都是大寫的話（OH MY GOD）會變成 Oh My God。
    """
    def phrase(m):
        run = m.group()
        loud = run.isupper() and (len(_WORD.findall(run)) > 1 or len(run) > 4)

        def one(w):
            word = w.group()
            if word.lower() == "ok":
                return "OK"
            if m.start() + w.start() == 0 and re.search(r"[A-Za-z]$", before):  # 接著前面那個字的後半
                return word.lower() if loud else word
            if re.match(r"[a-z]+[A-Z]", word):  # iPhone 這種本來就有自己的寫法
                return word
            if loud and re.search(r"[AEIOUY]", word):  # 沒有母音的是縮寫（TNT、NPC）
                word = word.lower()
            return word[0].upper() + word[1:]

        return _WORD.sub(one, run)

    return _ENGLISH.sub(phrase, s)


CASES = {"all": lambda s, before="": s.upper(), "first": capital_each, "none": lambda s, before="": s}  # 英文大寫的三種選擇


def make_fixer(fixes, rest=CASES["none"]):
    """
    回傳一個函式：把文字裡的錯誤詞換成正確詞（長的先換，避免互相干擾；英文不分大小寫）。
    rest(這一段, 前面的字)：沒有被換掉的部分要怎麼處理（例如英文轉大寫）。使用者自己指定的正確詞會照原樣保留。
    """
    if not fixes:
        return rest
    table = {wrong.lower(): right for wrong, right in fixes}
    # 「終界 → 終界龍」：本來就是「終界龍」的不能再換一次，變成「終界龍龍」
    keep = [right for wrong, right in fixes if wrong.lower() in right.lower() and right.lower() not in table]
    table.update((right.lower(), right) for right in keep)
    pairs = [*fixes, *((right, right) for right in keep)]
    pairs.sort(key=lambda p: -len(p[0]))
    pattern = re.compile("(" + "|".join(re.escape(w) for w, _ in pairs) + ")", re.I)

    def fix(s):
        out = ""
        for k, x in enumerate(pattern.split(s)):  # 沒換的、要換的、沒換的…輪流
            out += table[x.lower()] if k % 2 else rest(x, out)
        return out

    return fix
