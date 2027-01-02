"""
字幕要寫成簡體字時用的。只換字，不換說法：「網路」變成「网路」，不會變成「网络」，才會和影片裡講的一樣。

辨識、詞庫、麥塊名詞、逐字稿、重複的話全部都用繁體做，最後存檔和顯示的時候才換，所以不會影響準不準。
"""
from functools import lru_cache

from opencc import OpenCC

_simple, _trad = OpenCC("tw2s").convert, OpenCC("s2tw").convert
ALSO = str.maketrans("妳牠祂", "你它他")  # 簡體沒有分開寫的字


@lru_cache(50000)
def simple(text):
    """繁體變成簡體，字數不會變。"""
    out = _simple(text)
    if len(out) != len(text):
        out = "".join(c if len(c) == 1 else t for t in text for c in [_simple(t)])
    return out.translate(ALSO).replace("甚么", "什么")


def simple_lines(lines):
    """字幕換成簡體，回傳新的，不會改到原本的。"""
    return [{**x, "text": simple(x["text"]), **({"fixed": [[simple(w) for w in p] for p in x["fixed"]]} if x.get("fixed") else {})}
            for x in lines]


def traditional(text):
    """從簡體字幕裡記下來的詞，換回繁體再放進詞庫。"""
    out = _trad(text)
    return out if len(out) == len(text) else text
