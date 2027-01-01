"""輸出有樣式的字幕：透明背景的字幕影片（.mov）或直接燒進影片（.mp4）。

字幕的畫面由介面用和預覽一樣的程式畫好（每句一張 PNG），
這裡只負責把它們依時間排好，交給 ffmpeg 合成。
"""
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from fractions import Fraction
from pathlib import Path

from srt_io import NOT_ALLOWED, can_save

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
NAME_RE = re.compile(r"^(blank|\d{1,6})$")
MODES = {"mov": ".mov", "mp4": ".mp4"}


def installed_fonts():
    """Windows 登錄檔裡已安裝的字型名稱（包含只裝給目前使用者的）。"""
    names = set()
    try:
        import winreg
    except ImportError:
        return []
    key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key_path) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    name = re.sub(r"\s*\(.*?\)\s*$", "", winreg.EnumValue(k, i)[0])
                    names.update(n.strip() for n in name.split("&"))
        except OSError:
            pass
    return sorted(names)


def find_ffprobe(ffmpeg):
    p = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    return str(p) if p.is_file() else (shutil.which("ffprobe") or "ffprobe")


def probe(ffprobe, path):
    """讀出影片的寬、高、影格率和長度。"""
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate:stream_side_data=rotation"
         ":format=duration", "-of", "json", path],
        capture_output=True, creationflags=NO_WINDOW)
    info = json.loads(proc.stdout or b"{}")
    streams = info.get("streams") or []
    if not streams:
        raise RuntimeError("這個檔案沒有畫面，沒辦法輸出字幕影片")
    st = streams[0]
    w, h = int(st["width"]), int(st["height"])
    rot = 0
    for sd in st.get("side_data_list") or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"])) % 180
    if rot == 90:  # 手機直拍的影片
        w, h = h, w
    fps = None
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            f = Fraction(st.get(key, "0/1"))
            if 1 <= f <= 240:
                fps = f
                break
        except (ValueError, ZeroDivisionError):
            pass
    fps = fps or Fraction(30)
    duration = float((info.get("format") or {}).get("duration") or 0)
    if duration <= 0:
        raise RuntimeError("讀不到影片長度")
    return {"width": w, "height": h, "fps": f"{fps.numerator}/{fps.denominator}",
            "fps_value": float(fps), "duration": duration}


def build_concat(lines, total, fps="60"):
    """
    把每句的圖片依時間排好：沒有字幕的地方放透明的空白圖。
    fps：影片每秒幾格。沒寫的話 ffmpeg 把圖片當成每秒 25 格，字幕會差一格才換。
    """
    entries, t = [], 0.0
    for line in sorted(lines, key=lambda x: float(x["start"])):
        # 先取到百萬分之一秒再相減，很多小段加起來才不會慢慢偏掉
        s, e = max(t, round(float(line["start"]), 6)), round(min(float(line["end"]), total), 6)
        if e - s < 0.001:
            continue
        if s - t > 0.0005:
            entries.append(("blank", s - t))
        entries.append((line["name"], e - s))
        t = e
    if total - t > 0.0005 or not entries:
        entries.append(("blank", max(total - t, 0.04)))
    text = "ffconcat version 1.0\n"
    for name, d in entries:
        text += f"file '{name}.png'\noption framerate {fps}\nduration {d:.6f}\n"
    return text + f"file '{entries[-1][0]}.png'\noption framerate {fps}\n"  # 最後一張要再寫一次，長度才會算進去


class Render:
    def __init__(self, cache_dir):
        self.root = Path(cache_dir) / "render"
        self.lock = threading.Lock()
        self.thread = None
        self.proc = None
        self.task = None
        self.status, self.message, self.progress, self.out = "idle", "", 0.0, ""
        self.stop = threading.Event()

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    # 1) 建立工作：讀影片資訊、開暫存資料夾
    def begin(self, ffmpeg, video, mode, out, audio=None):
        """audio：[{path, stream, offset}] 要混進影片的音軌；None = 保留影片原本的聲音。"""
        if self.running():
            raise RuntimeError("正在輸出字幕影片，請等它完成")
        if mode not in MODES:
            raise RuntimeError("不認識的輸出格式")
        if not Path(video).is_file():
            raise RuntimeError("找不到影片檔")
        out_p = Path(out)
        if out_p.suffix.lower() != MODES[mode]:
            raise RuntimeError(f"檔名要是 {MODES[mode]}")
        if out_p.resolve() == Path(video).resolve():
            raise RuntimeError("不能覆蓋原本的影片，請換一個檔名")
        if not can_save(out_p.parent):  # 先試試看，才不會準備了很久最後存不進去
            raise RuntimeError(NOT_ALLOWED)
        if out_p.exists():  # 要取代的檔案：先確認沒有被別的程式開著
            try:
                out_p.open("r+b").close()
            except OSError:
                raise RuntimeError(f"「{out_p.name}」正在被別的程式使用，請先關掉它，或換一個檔名") from None
        info = probe(find_ffprobe(ffmpeg), video)
        shutil.rmtree(self.root, ignore_errors=True)  # 清掉上次留下的暫存圖
        tid = secrets.token_hex(6)
        d = self.root / tid
        d.mkdir(parents=True)
        # 先做在旁邊的暫存檔，全部完成才換上去：中途停止或失敗，不會弄壞原本同名的影片
        self.task = {"id": tid, "dir": d, "video": video, "mode": mode, "out": str(out_p), "audio": audio,
                     "part": str(out_p.with_name(f"{out_p.stem}.{tid}{out_p.suffix}")),
                     "info": info, "ffmpeg": ffmpeg}
        self.status, self.message, self.progress, self.out = "preparing", "", 0.0, ""
        self.stop.clear()
        return {"id": tid, **{k: info[k] for k in ("width", "height", "fps", "fps_value", "duration")}}

    def _task(self, tid):
        if not self.task or self.task["id"] != tid:
            raise RuntimeError("找不到這個輸出工作，請重新匯出")
        return self.task

    # 2) 收下介面畫好的字幕圖
    def add_frames(self, tid, frames):
        t = self._task(tid)
        for f in frames:
            name, png = str(f["name"]), str(f["png"])
            if not NAME_RE.match(name):
                raise RuntimeError("圖片名稱不對")
            png = png.split(",", 1)[1] if png.startswith("data:") else png
            (t["dir"] / f"{name}.png").write_bytes(base64.b64decode(png))

    # 3) 開始合成
    def start(self, tid, lines):
        t = self._task(tid)
        if self.running():
            raise RuntimeError("正在輸出字幕影片，請等它完成")
        for line in lines:
            if not NAME_RE.match(str(line["name"])) or not (t["dir"] / f"{line['name']}.png").is_file():
                raise RuntimeError("少了字幕圖片，請重新匯出")
        if not (t["dir"] / "blank.png").is_file():
            raise RuntimeError("少了空白圖片，請重新匯出")
        (t["dir"] / "list.txt").write_text(build_concat(lines, t["info"]["duration"], t["info"]["fps"]), encoding="utf-8")
        self.status, self.message, self.progress = "running", "輸出中…", 0.0
        self.thread = threading.Thread(target=self._run, args=(t,), daemon=True)
        self.thread.start()

    def _commands(self, t):
        ff, info, d = t["ffmpeg"], t["info"], t["dir"]
        common = [ff, "-y", "-v", "error", "-nostats", "-progress", "pipe:1"]
        subs = ["-f", "concat", "-safe", "0", "-i", str(d / "list.txt")]
        if t["mode"] == "mov":
            # QuickTime Animation（RLE）：有透明背景，大部分畫面是空的，所以檔案很小。
            # 每 5 秒才存一張完整畫面（預設每 12 格一張，檔案會大十幾倍）
            gop = str(max(12, round(info["fps_value"] * 5)))
            return [common + subs + ["-vf", f"fps={info['fps']},format=argb",
                                     "-t", f"{info['duration']:.3f}", "-c:v", "qtrle", "-g", gop, t["part"]]]
        graph = (f"[1:v]fps={info['fps']},format=rgba[s];"
                 "[0:v][s]overlay=eof_action=pass:format=auto,format=yuv420p[v]")
        inputs, sound, acodec = ["-i", t["video"]] + subs, ["-map", "0:a?"], ["-c:a", "copy"]
        if t["audio"] is not None:  # 把聽得到的音軌混成一條（不然播放器只會播第一條）
            sound, labels, files = [], [], {"": 0}
            for i, a in enumerate(t["audio"]):
                path = a.get("path") or ""
                if path not in files:
                    files[path] = len(files) + 1  # 0 是影片、1 是字幕圖
                    inputs += ["-i", path]
                off = float(a.get("offset") or 0)
                move = f",adelay={round(off * 1000)}:all=1" if off > 0 else f",atrim=start={-off:.3f},asetpts=PTS-STARTPTS" if off < 0 else ""
                graph += (f";[{files[path]}:a:{int(a.get('stream') or 0)}]aresample=48000:async=1:first_pts=0,"
                          f"aformat=channel_layouts=stereo{move}[a{i}]")
                labels.append(f"[a{i}]")
            if labels:
                graph += f";{''.join(labels)}amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.97:level=0:latency=1[a]"
                sound = ["-map", "[a]"]
            acodec = ["-c:a", "aac", "-b:a", "320k"]
        base = common + inputs + ["-filter_complex", graph, "-map", "[v]", *sound,
                                  "-t", f"{info['duration']:.3f}"]
        tail = ["-movflags", "+faststart", t["part"]]
        return [  # 先用顯示卡（NVENC）加速，不行再用 CPU
            base + ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"] + acodec + tail,
            base + ["-c:v", "libx264", "-preset", "fast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "256k"] + tail,
        ]

    def _run(self, t):
        total = t["info"]["duration"]
        err_file = t["dir"] / "ffmpeg.log"
        try:
            ok = False
            for cmd in self._commands(t):
                if self.stop.is_set():
                    break
                with open(err_file, "w", encoding="utf-8", errors="replace") as err:
                    self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err,
                                                 creationflags=NO_WINDOW, text=True)
                    for line in self.proc.stdout:
                        if self.stop.is_set():  # 剛好在程式啟動的瞬間按了停止
                            self.proc.terminate()
                        if line.startswith("out_time_us="):
                            try:
                                self.progress = min(int(line.split("=")[1]) / 1e6 / total, 1.0)
                            except ValueError:
                                pass
                    self.proc.wait()
                if self.stop.is_set():
                    break
                if self.proc.returncode == 0:
                    ok = True
                    break
            if self.stop.is_set():
                self.status, self.message = "stopped", "已停止"
            elif ok:
                self._put(t)
                self.status, self.progress, self.out = "done", 1.0, t["out"]
            else:
                msg = err_file.read_text(encoding="utf-8", errors="replace").strip().splitlines()
                last = msg[-1] if msg else "ffmpeg 發生錯誤"
                blocked = last.endswith(("No such file or directory", "Permission denied"))
                self.status, self.message = "error", NOT_ALLOWED if blocked else last
        except Exception as e:  # noqa: BLE001
            self.status, self.message = "error", str(e)
        finally:
            self.proc = None
            for _ in range(10):  # 沒做完的檔案刪掉；程式剛停下來時，檔案可能還被占用一下子
                try:
                    Path(t["part"]).unlink(missing_ok=True)
                    break
                except OSError:
                    time.sleep(0.1)
            if self.status != "error":
                shutil.rmtree(t["dir"], ignore_errors=True)

    @staticmethod
    def _put(t):
        """做好了，換成正式的檔名。原本同名的檔案正在被別的程式播放的話換不掉，就存成「片名 (2).mp4」，不會白做。"""
        out, n = Path(t["out"]), 2
        try:
            return os.replace(t["part"], out)
        except OSError:
            while out.exists():
                out = Path(t["out"]).with_stem(f"{Path(t['out']).stem} ({n})")
                n += 1
            os.replace(t["part"], out)
            t["out"] = str(out)

    def cancel(self):
        self.stop.set()
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
        if not self.running() and self.status == "preparing":
            self.status = "stopped"

    def state(self):
        return {"status": self.status, "message": self.message,
                "progress": self.progress, "out": self.out}
