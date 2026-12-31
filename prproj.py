"""
讀 Premiere 的專案檔（.prproj），找出每個序列用了哪些畫面片段。只會讀取，不會改到專案。

專案檔是壓縮過的 XML，東西用編號互相指來指去：
  Sequence → 每一軌 VideoClipTrack → 片段 VideoClipTrackItem（放在時間軸哪裡）
           → SubClip → VideoClip（用了素材的哪一段）
時間的單位是 1/254016000000 秒。
"""
import gzip
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

TICKS = 254016000000
NEST_DEPTH = 4   # 巢狀序列最多往裡面看幾層
OLD_VERSIONS = 60  # 自動儲存最多往回找幾份


class NotAProject(Exception):
    pass


class _File:
    def __init__(self, path):
        data = Path(path).read_bytes()
        try:
            self.root = ET.fromstring(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)
        except (OSError, EOFError, ET.ParseError) as e:
            raise NotAProject(str(e)) from e
        if self.root.tag != "PremiereData":
            raise NotAProject(self.root.tag)
        self.ids = {e.get("ObjectID"): e for e in self.root if e.get("ObjectID")}
        self.uids = {e.get("ObjectUID"): e for e in self.root if e.get("ObjectUID")}

    def go(self, e):
        """e 指到的東西。"""
        if e is None:
            return None
        return self.ids.get(e.get("ObjectRef")) if e.get("ObjectRef") else self.uids.get(e.get("ObjectURef"))


def _secs(e, name, default=0):
    try:
        return int(e.findtext(name) or default) / TICKS
    except ValueError:
        return default / TICKS


def _tracks(f, seq, kind):
    for second in seq.iterfind(".//TrackGroups/TrackGroup/Second"):
        group = f.go(second)
        for ref in group.iter("Track") if group is not None else ():
            track = f.go(ref)
            if track is not None and track.tag == kind:
                yield track


def _items(f, track):
    """這一軌的片段：(片段, 開始, 結束)。"""
    for ref in track.iterfind("ClipTrack/ClipItems/TrackItems/TrackItem"):
        item = f.go(ref)
        clip = item.find("ClipTrackItem") if item is not None else None
        place = clip.find("TrackItem") if clip is not None else None
        if place is not None:
            s, e = _secs(place, "Start"), _secs(place, "End")
            if e > s:
                yield clip, s, e


def _picture(f, seq, depth=0):
    """序列裡看得到的畫面片段：[(開始, 結束, 素材的開始, 播放速度, 素材), ...]，巢狀序列會拆開。"""
    out = []
    for track in _tracks(f, seq, "VideoClipTrack"):
        if track.findtext("ClipTrack/Track/IsMuted") == "true":  # 這一軌的眼睛關掉了
            continue
        for item, s, e in _items(f, track):
            if item.findtext("IsMuted") == "true":  # 關掉的片段
                continue
            sub = f.go(item.find("SubClip"))
            holder = f.go(sub.find("Clip")) if sub is not None else None
            clip = holder.find("Clip") if holder is not None else None
            if clip is None:
                out.append((s, e, 0.0, 0.0, "?"))
                continue
            i, o = _secs(clip, "InPoint"), _secs(clip, "OutPoint")
            rate = (o - i) / (e - s)
            source = f.go(clip.find("Source"))
            inner = f.go(source.find("SequenceSource/Sequence")) if source is not None else None
            if inner is not None and depth < NEST_DEPTH and rate > 0:
                for s2, e2, i2, r2, name in _picture(f, inner, depth + 1):
                    a, b = max(s, s + (s2 - i) / rate), min(e, s + (e2 - i) / rate)
                    if b - a > 0.001:
                        out.append((a, b, i2 + (i + (a - s) * rate - s2) * r2, r2 * rate, name))
                continue
            media = source.find("MediaSource/Media") if source is not None else None
            name = media.get("ObjectURef") if media is not None else None
            out.append((s, e, i, rate, name or sub.findtext("Name") or "?"))
    return out


def _window(clips, a, b):
    """只留 a 到 b 秒，時間從 a 開始算。"""
    return [(max(s, a) - a, min(e, b) - a, i + (max(s, a) - s) * r, r, n) for s, e, i, r, n in clips if min(e, b) > max(s, a)]


def read(path):
    """
    專案裡的每個序列：[{"id", "name", "length" 幾秒, "clips"}, ...]。
    序列設了入點、出點的話（只匯出一段），那一段會另外算一個。
    """
    f = _File(path)
    out = []
    for seq in f.root.iterfind("Sequence"):
        clips = _picture(f, seq)
        ends = [e for kind in ("VideoClipTrack", "AudioClipTrack") for t in _tracks(f, seq, kind) for _, _, e in _items(f, t)]
        if not ends:
            continue
        end, name, uid = max(ends), seq.findtext("Name") or "（沒有名稱）", seq.get("ObjectUID") or ""
        out.append({"id": uid, "name": name, "length": end, "clips": clips})
        a, b = _secs(seq, ".//MZ.InPoint", -TICKS), _secs(seq, ".//MZ.OutPoint", -TICKS)
        if a > 0 or 0 < b < end:
            a, b = max(a, 0.0), b if b > 0 else end
            if b > a:
                out.append({"id": uid + "#marked", "name": name + "（入點到出點）", "length": b - a, "clips": _window(clips, a, b)})
    return out


def old_versions(path):
    """這個專案的自動儲存，新的在前面：[(檔案, 什麼時候存的), ...]。"""
    p = Path(path)
    pattern = re.compile(re.escape(p.stem) + r"(?:--[0-9a-f-]{36})?(?:-(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)|-\d+)?\.prproj", re.I)
    out = []
    for folder in (p.parent / "Adobe Premiere Pro Auto-Save", p.parent):
        try:
            files = [x for x in folder.iterdir() if x.suffix.lower() == ".prproj"]
        except OSError:
            continue
        for x in files:
            m = pattern.fullmatch(x.name)
            if not m or x == p:
                continue
            if folder == p.parent and not m[1]:  # 同一個資料夾裡的 a-2.prproj 可能是別的專案
                continue
            when = datetime.strptime(m[1], "%Y-%m-%d_%H-%M-%S") if m[1] else datetime.fromtimestamp(x.stat().st_mtime)
            out.append((x, when))
    return sorted(out, key=lambda x: x[1], reverse=True)[:OLD_VERSIONS]
