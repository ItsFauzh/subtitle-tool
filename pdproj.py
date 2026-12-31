"""
讀威力導演（PowerDirector）的專案檔（.pds），找出時間軸上用了哪些畫面片段。只會讀取，不會改到專案。

專案檔是 XML，時間軸是包在裡面的另一份 XML（TimelineChunk/Buffer）：
  TIMELINE → TRACK（TYPE="VIDEO" 是畫面）→ CLIP（START、STOP 放在時間軸哪裡，MEDIASTART、MEDIASTOP 用了素材的哪一段）
時間的單位是 1/10000000 秒。官方沒有公開格式，這是看第 24 版存的專案檔整理出來的。
"""
import xml.etree.ElementTree as ET
from pathlib import Path

from prproj import NotAProject

UNIT = 10_000_000


def _secs(e, name):
    try:
        return int(e.get(name) or 0) / UNIT
    except ValueError:
        return 0.0


def _to_frame(rate):
    """
    片段都放在整數格上，但專案裡一格的長度有四捨五入，影片越長差越多（一小時大約 4 毫秒），會被當成下一格。
    回傳把時間換回正確位置的函式。29.97 其實是 30000/1001。
    """
    try:
        fps = float(rate or 0)
    except ValueError:
        fps = 0.0
    if not 1 <= fps <= 1000:
        return lambda t: t
    whole = round(fps + 0.02)
    if abs(whole * 1000 / 1001 - fps) < 0.01:
        fps = whole * 1000 / 1001
    return lambda t: round(t * fps) / fps


def _picture(timeline, at):
    """看得到的畫面片段：[(開始, 結束, 素材的開始, 播放速度, 素材), ...]，和 prproj 一樣。"""
    out = []
    tracks = [t for t in timeline.iterfind("TRACK") if t.get("TYPE") == "VIDEO"]
    for n, track in enumerate(tracks):
        if track.get("VALID") == "0":  # 這一軌關掉了
            continue
        for clip in track.iterfind("CLIP"):
            if clip.get("VALID") == "0" or (n and clip.get("TYPE") == "TEMPLATE"):  # 疊在畫面上的標題、字幕：畫面沒有換
                continue
            s, e = at(_secs(clip, "START")), at(_secs(clip, "STOP"))
            if e <= s:
                continue
            a, b = _secs(clip, "MEDIASTART"), _secs(clip, "MEDIASTOP")
            name = f"{clip.get('TYPE')} {clip.get('IDREF')}" if clip.get("TYPE") != "TEMPLATE" else f"TEMPLATE {s}"
            if any(p.get("NAME") == "VIDEO_REVERSE_FLAG" and p.get("VALUE") == "TRUE" for p in clip.iter("PARAM")):  # 倒著播
                a, b = b, a
            out.append((s, e, a, (b - a) / (e - s), name))
    return out


def read(path):
    """專案裡的時間軸：[{"id", "name", "length" 幾秒, "clips"}, ...]，和 prproj.read 一樣。"""
    out = []
    try:
        root = ET.fromstring(Path(path).read_bytes())
        for n, chunk in enumerate(root.iterfind(".//Playable/TimelineChunk/Buffer")):
            for k, timeline in enumerate(ET.fromstring(chunk.text or "").iterfind(".//TIMELINE")):
                at = _to_frame(timeline.get("FRAMERATE"))
                ends = [at(_secs(c, "STOP")) for c in timeline.iterfind("TRACK/CLIP")]
                if ends:
                    out.append({"id": f"{n}-{k}", "name": f"時間軸 {len(out) + 1}", "length": max(ends),
                                "clips": _picture(timeline, at)})
    except (ET.ParseError, ValueError) as e:
        raise NotAProject(str(e)) from e
    if root.tag != "Project" or root.find("Aurora") is None:
        raise NotAProject("不是威力導演的專案檔")
    return out
