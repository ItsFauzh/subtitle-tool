"""讀寫 SRT 字幕檔。"""

import os
import re
from pathlib import Path


def format_time(seconds):
    """把秒數轉成 SRT 的時間格式 00:01:02,345"""
    ms = int(round(max(0, seconds) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(path, lines):
    """lines：[{"start": 秒, "end": 秒, "text": 文字}, ...]。空白的行會略過。"""
    tmp = Path(str(path) + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        n = 0
        for line in lines:
            text = str(line.get("text", "")).strip()
            if not text:
                continue
            n += 1
            f.write(f"{n}\n{format_time(float(line['start']))} --> "
                    f"{format_time(float(line['end']))}\n{text}\n\n")
    os.replace(tmp, path)  # 先寫到暫存檔再換掉，存到一半當掉也不會弄壞原本的字幕


def read_text(path):
    """讀出字幕檔的文字。大多是 UTF-8，也可能是記事本存的 UTF-16 或舊的繁體中文編碼（Big5）。"""
    data = Path(path).read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp950", errors="replace")


def import_srt(path):
    """讀別的軟體做的字幕檔：拿掉 <i>、{\\an8} 這類格式標記，結束時間不對的補到至少 0.1 秒。"""
    lines = []
    for x in parse_srt(read_text(path)):
        text = re.sub(r"</?(?:i|b|u|s|font)\b[^>]*>|\{\\[^}]*\}", "", x["text"], flags=re.I).strip()
        if text:
            lines.append({"start": x["start"], "end": max(x["end"], round(x["start"] + .1, 3)), "text": text})
    return lines


SRT_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def parse_srt(text):
    def secs(h, m, s, ms):
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000

    lines = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").replace("\ufeff", "").strip()):
        rows = block.split("\n")
        for i, row in enumerate(rows):
            m = SRT_TIME.search(row)
            if m:
                g = m.groups()
                body = "\n".join(rows[i + 1:]).strip()
                if body:
                    lines.append({"start": secs(*g[:4]), "end": secs(*g[4:]), "text": body})
                break
    lines.sort(key=lambda x: x["start"])
    return lines
