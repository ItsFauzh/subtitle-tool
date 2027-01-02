"""
把影片或音訊轉成繁體中文 SRT 字幕。

用法：
    python make_srt.py 影片.mp4
    python make_srt.py 影片.mp4 --model large-v3    # 換成通用的 Whisper 模型
    python make_srt.py 影片.mp4 --taiwan-phrases    # 連詞彙也轉成台灣用語（例如 软件→軟體）
    python make_srt.py 影片.mp4 --max-chars 12      # 每行字數上限
"""

import argparse
import glob
import os
import re
import sys
import time
from bisect import bisect_right
from dataclasses import replace
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace

import numpy as np


def add_cuda_dll_paths():
    """讓 Windows 找得到用 pip 安裝的 NVIDIA CUDA 函式庫（cuBLAS、cuDNN）。"""
    base = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for bin_dir in glob.glob(str(base / "*" / "bin")):
        os.add_dll_directory(bin_dir)
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]


add_cuda_dll_paths()
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from faster_whisper import WhisperModel, decode_audio  # noqa: E402
from faster_whisper.tokenizer import Tokenizer  # noqa: E402
from opencc import OpenCC  # noqa: E402

import lexicon  # noqa: E402
import mcwords  # noqa: E402
from aligner import Realigner, Trimmed, Voice, forward, listen, polish, speech_spans  # listen：app.py 也會用到  # noqa: E402
from segmenter import (Draft, FlowBuilder, LineBuilder, add_words, settle_breaks,  # noqa: E402
                       spoken_tokens, spoken_units)
from transcript import Script  # noqa: E402
from srt_io import format_time, write_srt  # noqa: E402

# 介面上的模型名稱 → 實際下載的模型
MODEL_ALIASES = {
    "breeze": "SoybeanMilk/faster-whisper-Breeze-ASR-25",  # 聯發科 Breeze ASR 25：台灣國語、中英夾雜
}


# 辨識模型要用到的檔案。詞彙表有兩種格式，每個模型只會有其中一種。大的放最後：前面都好了才下載它
MODEL_FILES = ("config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json", "vocabulary.txt", "model.bin")


def _model_file(name, file, **options):
    from faster_whisper.utils import _MODELS
    from huggingface_hub import hf_hub_download
    repo = MODEL_ALIASES.get(name) or _MODELS.get(name, name)
    return Path(hf_hub_download(repo, file, cache_dir=model_dir(), **options))


def model_folder(name):
    """下載好的辨識模型在哪個資料夾；還沒下載、或少了檔案就是 None。"""
    try:
        folder = _model_file(name, "model.bin", local_files_only=True).parent
    except Exception:  # noqa: BLE001
        return None
    whole = (folder / "config.json").is_file() and (folder / "tokenizer.json").is_file() and any(folder.glob("vocabulary.*"))
    return folder if whole else None


def download_model(name, bar, should_stop=lambda: False):
    """
    下載辨識模型。bar：進度條的類別（見 download.py）。下載到一半斷掉的話會再試一次。
    should_stop()：使用者按了停止，中斷後就不要再試，丟出 InterruptedError。
    """
    from huggingface_hub.errors import EntryNotFoundError, LocalEntryNotFoundError
    for last in (False, True):
        try:
            for file in MODEL_FILES:
                try:
                    _model_file(name, file, tqdm_class=bar)
                except LocalEntryNotFoundError:  # 連不上
                    raise
                except EntryNotFoundError:  # 這個模型沒有這個檔案（例如另一種格式的詞彙表）
                    pass
            return
        except TypeError:  # 下載工具的版本不能回報進度：交給 load_model 下載
            return
        except Exception as e:  # noqa: BLE001
            if should_stop():
                raise InterruptedError from e
            if "429" in str(e) or "429" in str(e.__cause__):
                raise RuntimeError("下載模型的網站現在太忙，請過幾分鐘再按一次「產生字幕」") from e
            if last or isinstance(e, LocalEntryNotFoundError):  # 後者是根本連不上，已經等很久了
                raise RuntimeError("模型下載失敗，請檢查網路和硬碟空間，再按一次「產生字幕」") from e


STUCK = re.compile(r"(.{1,8}?)\1{9,}")  # 同一段字連續出現十次以上


def stuck_at(text):
    """模型卡住、一直重複同一段字的話，回傳重複三次之後的位置；沒有卡住是 None。"""
    m = STUCK.search(text)
    return m and m.start() + 3 * len(m[1])


class SteadyModel(WhisperModel):
    """
    不會卡住的辨識模型。

    有人連續喊同一個字時，原本的模型會停不下來，一直寫到字數上限。寫滿之後沒有「講到哪裡」的記號，
    引擎就以為整段 30 秒都處理完了，後面的話全部跳過；下一段又會參考這串重複的字，更容易再卡住。
    這裡發現卡住，就先丟掉前面的參考重聽；還是卡住就切在重複的地方，讓引擎從那裡接著聽。沒卡住的完全不變。
    """
    cuts = 0  # 連續切了幾次

    def generate_with_fallback(self, encoder_output, prompt, tokenizer, options):
        first = super().generate_with_fallback(encoder_output, prompt, tokenizer, options)
        try:
            return self._steady(first, encoder_output, prompt, tokenizer, options)
        except Exception:  # noqa: BLE001  救不回來就用原本的
            return first

    def _steady(self, first, encoder_output, prompt, tokenizer, options):
        def text(got):
            return re.sub(r"[\W_]+", "", tokenizer.decode([x for x in got[0].sequences_ids[0] if x < tokenizer.eot])).lower()

        if stuck_at(text(first)) is None:
            self.cuts = 0
            return first
        clean = self.get_prompt(tokenizer, tokenizer.encode(" " + PROMPT), hotwords=options.hotwords)
        for penalty in (1.0, 1.15):
            again = super().generate_with_fallback(encoder_output, clean, tokenizer, replace(
                options, repetition_penalty=penalty, temperatures=[0.0]))
            if stuck_at(text(again)) is None and again[1] > -1 and text(again):
                self.cuts = 0
                return again[0], again[1], 1.0, again[3]  # 1.0：下一段不要參考前面卡住的字
        self.cuts += 1
        if self.cuts > 8:  # 一直切也聽不完（例如一直響的音效），不要卡在同一個地方
            self.cuts = 0
            return first
        got, tokens = first[0], first[0].sequences_ids[0]
        keep = len(tokens)
        for n in range(1, len(tokens) + 1):  # 留到重複三次的地方為止
            part = re.sub(r"[\W_]+", "", tokenizer.decode([x for x in tokens[:n] if x < tokenizer.eot])).lower()
            if len(part) >= stuck_at(text(first)):
                keep = n
                break
        short = SimpleNamespace(sequences_ids=[tokens[:keep]], scores=got.scores, no_speech_prob=got.no_speech_prob)
        return short, first[1], 1.0, 1.0


PROMPT = "以下是繁體中文的字幕，包含標點符號。"  # 引導模型輸出繁體字、加上標點（標點幫助斷句）


def load_model(name: str):
    """優先用顯示卡；失敗就退回 CPU。回傳 (模型, 裝置名稱)。"""
    folder = model_folder(name)  # 直接從硬碟打開，不用每次都上網檢查
    name = str(folder) if folder else MODEL_ALIASES.get(name, name)
    root = model_dir()
    try:
        return SteadyModel(name, device="cuda", compute_type="float16", download_root=root), "GPU"
    except Exception:  # noqa: BLE001
        return SteadyModel(name, device="cpu", compute_type="int8", download_root=root), "CPU"


def model_dir():
    try:
        from paths import MODEL_DIR
        return MODEL_DIR
    except ImportError:
        return None


def parse_vocab(vocab):
    """「麥塊、苦力怕, 終界龍」→ ["麥塊", "苦力怕", "終界龍"]"""
    return lexicon.split_words(vocab)


# 繁體本來就有的字，在簡體裡又代表別的字（只／隻、干／幹、岩／巖、游／遊、里／裡…）。
# 原本就是繁體的句子不能轉這些字，不然「只要」會變成「隻要」、「干擾」會變成「幹擾」。這幾個例外還是要轉：
STILL_CONVERT = set("台么儿听坏愿荐虫")
COUNTED = re.compile(r"(?<=[一二兩三四五六七八九十幾0-9])只(?=[\u4e00-\u9fff])(?![要能是會好想有剩差需])")  # 「一只豬」
NOT_COUNTED = re.compile(r"(?<![一二兩三四五六七八九十幾每這那半0-9 ])隻(?=[要能是會好想剩差需])")  # 「就是隻要」的「隻」不是數量


class ToTraditional:
    """把辨識出來的字轉成繁體。模型有時輸出簡體、有時輸出繁體，先看是哪一種再決定怎麼轉。"""

    def __init__(self):
        self.cc = OpenCC("s2tw").convert
        self.back = OpenCC("t2s").convert
        self.simplified = False  # 看不出來的時候（「以后」），跟前一句一樣

    def __call__(self, text):
        out = self.cc(text)
        if any(not in_big5(c) for c in text if self.cc(c) != c):
            self.simplified = True
        elif self.back(text) != text:
            self.simplified = False
        if self.simplified or len(out) != len(text):
            return NOT_COUNTED.sub("只", out)
        out = "".join(a if a != b and in_big5(a) and a not in STILL_CONVERT else b for a, b in zip(text, out))
        return COUNTED.sub("隻", out)

    def words(self, words):
        """整句一起轉（看前後文比較準），再分回每個詞。"""
        text = "".join(w for w, _, _ in words)
        out, pos = self(text), 0
        if len(out) != len(text):
            return [(self(w), s, e) for w, s, e in words]
        done = []
        for w, s, e in words:
            done.append((out[pos:pos + len(w)], s, e))
            pos += len(w)
        return done


def script_text(text):
    """逐字稿先變成和字幕一樣的寫法：簡體的稿子不能把聽對的繁體字換成簡體。一行一行轉，行數不會變。"""
    to_trad = ToTraditional()
    to_trad(text)  # 先看過整份，才知道是不是簡體
    lines = [(line, to_trad(line)) for line in text.split("\n")]
    return "\n".join(new if len(new) == len(old) else old for old, new in lines).replace("甚麼", "什麼")


def taiwan_words(text, wrote=lambda *_: False, convert=OpenCC("s2twp").convert, back=OpenCC("t2s").convert):
    """
    詞彙換成台灣用語（軟件 → 軟體）。只換詞，不動本來就對的字（只要、干擾）。
    wrote(原本的, 換成的)：逐字稿裡就是這樣寫的話不換。
    """
    out, done = convert(text), []
    for op, a, b, c, d in SequenceMatcher(None, text, out, autojunk=False).get_opcodes():
        if op == "replace" and b - a == d - c and not wrote(text[max(0, a - 1):b + 1], out[max(0, c - 1):d + 1]):
            done += [x if back(x) == back(y) else y for x, y in zip(text[a:b], out[c:d])]
        elif op != "equal" and wrote(text[max(0, a - 1):b + 1], out[max(0, c - 1):d + 1]):
            done.append(text[a:b])
        else:
            done.append(out[c:d])
    return "".join(done)


def in_big5(ch):
    """是不是繁體中文常用的字。"""
    try:
        return ch.isascii() or 0xA440 <= int.from_bytes(ch.encode("big5"), "big") <= 0xC67E
    except UnicodeEncodeError:
        return False


def start_smart_break(audio):
    """準備智慧斷句（smart_break.py）。沒有那個檔案的話回傳 None，就用原本的斷句方式。"""
    try:
        import smart_break
    except ImportError:
        return None
    from paths import DATA_DIR
    return smart_break.SmartBreaker(audio, model_dir(), DATA_DIR / "engine")


def smart_break_left():
    """智慧斷句的模型還有多少要下載；0 = 都好了（沒有 smart_break.py 就不用下載）。"""
    try:
        import smart_break
    except ImportError:
        return 0
    from paths import DATA_DIR
    return smart_break.left(model_dir(), DATA_DIR / "engine")


def download_smart_break(bar=None):
    """先把智慧斷句的模型下載好。失敗（例如沒有網路）就算了，辨識完會說明這次用原本的斷句。"""
    try:
        import smart_break
        from paths import DATA_DIR
        smart_break.download(model_dir(), DATA_DIR / "engine", bar)
    except Exception:  # noqa: BLE001
        pass


READ, TRIM = 0.45, 0.6  # 讀取聲音的進度：讀完檔案、剪掉空白，各做到多少（剩下的是找回漏掉的話）


def read_audio(path, report=lambda f: None, should_stop=lambda: False):
    """和 decode_audio 一樣，多了回報讀到哪裡（0～1），中途也可以停。"""
    try:
        import av
        from faster_whisper.audio import _group_frames, _ignore_invalid_frames, _resample_frames
    except ImportError:  # 別的版本沒有這些：照原本的讀，只是沒有進度
        return decode_audio(path, sampling_rate=16000)
    parts = []
    with av.open(path, mode="r", metadata_errors="ignore") as box:
        sound = box.streams.audio[0]
        total = float(box.duration or 0) / av.time_base or float((sound.duration or 0) * (sound.time_base or 0))

        def counted(frames):
            done = told = 0.0
            for frame in frames:
                done += frame.samples / (frame.sample_rate or 48000)
                if done - told >= 2:
                    told = done
                    if should_stop():
                        raise InterruptedError
                    if total:
                        report(min(1.0, done / total))
                yield frame

        mono = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in _resample_frames(_group_frames(counted(_ignore_invalid_frames(box.decode(audio=0))), 500000), mono):
            parts.append(frame.to_ndarray().reshape(-1))
    return np.concatenate(parts or [np.zeros(0, np.int16)]).astype(np.float32) / 32768.0


# 找回漏掉的話：空白多長、比講話小聲多少分貝以內才重聽，一次最多聽幾秒，兩次聽到的要多像
GAP, QUIETER, CHUNK, AGREE = 1.2, 15, 25, 0.8
# 只有音樂的時候，模型常常編出這些片尾的話，兩次還會編得一樣
MADE_UP = re.compile("thankyou|thanksfor|forwatching|subscribe|謝謝觀看|谢谢观看|感謝觀看|感谢观看|謝謝收看|谢谢收看|"
                     "點讚|点赞|訂閱|订阅|請勿模仿|请勿模仿|字幕由|字幕志|amara")


def find_missed(model, audio, trimmed, should_stop=lambda: False, script=None, report=lambda f: None):
    """
    激動大喊又混著遊戲聲的時候，人聲機率會低到像沒人講話，整段就被剪掉了。
    這裡把有聲音的空白重新聽兩次（前後的長度、提示詞不一樣），兩次聽到的差不多才算真的有人講話：
    只有音效的時候，模型會亂編字，但是兩次編的通常不一樣，或是一直重複同一個字。
    script：有逐字稿的話，聽到的和稿子很像就不用聽第二次。report(0～1)：聽完多少空白了。
    回傳 [(開始, 結束), ...]，影片裡的時間。
    """
    def loud(x):
        return 20 * np.log10(np.sqrt(np.mean(np.square(x, dtype=np.float64))) + 1e-9) if x.size else -180

    def hear(clip, prompt, words):
        segs = list(model.transcribe(clip, language="zh", beam_size=5, initial_prompt=prompt, temperature=0,
                                     condition_on_previous_text=False, max_new_tokens=160, word_timestamps=words)[0])
        text = "".join(c for s in segs for c in s.text.lower() if c.isalnum())
        return text, segs, (sum(s.avg_logprob for s in segs) / len(segs) if segs else -9)

    if not trimmed.start:
        return []
    least, found, last = loud(trimmed.audio) - QUIETER, [], 0.0
    seconds = audio.size / 16000
    quiet, done = max(1.0, seconds - trimmed.audio.size / 16000), 0.0
    for start, end in [*zip(trimmed.start, trimmed.end), (seconds, seconds)]:
        a, last = last, end
        while start - a >= GAP:
            b = min(start, a + CHUNK)
            at, clip = max(0.0, a - 0.2), audio[int(max(0.0, a - 0.2) * 16000):int((b + 0.2) * 16000)]
            if should_stop():
                return found
            if loud(clip) >= least:
                text, segs, sure = hear(clip, PROMPT, True)
                said = len(re.findall(r"[a-z']+|[^\W_a-z]", "".join(s.text.lower() for s in segs)))  # 幾個字（英文算幾個單字）
                long = sum(w.end - w.start for s in segs for w in s.words or [])
                if (said >= 3 and said >= long * 1.3 and len(set(text)) * 4 >= len(text) and len(set(text)) >= 3
                        and sure > -1 and not MADE_UP.search(text)):
                    written = script and script.like(ToTraditional()(text)) >= 0.7
                    pad = np.zeros(8000, dtype=clip.dtype)
                    again, _, sure = (text, None, 0) if written else hear(np.concatenate([pad, clip[2400:max(2400, clip.size - 2400)]]), None, False)
                    if sure > -1 and SequenceMatcher(None, text, again).ratio() >= AGREE:
                        for w in (w for s in segs for w in s.words or []):
                            s, e = max(a, at + w.start - 0.15), min(b, at + w.end + 0.2)
                            if found and s - found[-1][1] < 0.5 and found[-1][1] > a:
                                found[-1] = (found[-1][0], max(e, found[-1][1]))
                            elif e > s:
                                found.append((s, e))
            done += b - a
            report(min(1.0, done / quiet))
            a = b
    return found


def unloop(words, fastest=0.09):
    """
    模型有時候會卡住，一直重複同一個字（一秒多就有八十幾個「水」），沒有人能講這麼快。只留前三次。
    words：[(文字, 開始, 結束), ...]。真的有人連續喊的，每個字有正常的長度，不會動到。
    """
    out, i = [], 0
    while i < len(words):
        best = None
        for n in (1, 2, 3, 4):  # 幾個字一組在重複
            unit, k = [w[0].strip().lower() for w in words[i:i + n]], 1
            while len(unit) == n and [w[0].strip().lower() for w in words[i + k * n:i + (k + 1) * n]] == unit:
                k += 1
            if k >= 6 and words[i + k * n - 1][2] - words[i][1] < k * n * fastest:
                best = n, k
                break
        if best:
            n, k = best
            out += words[i:i + 3 * n]
            i += n * k
        else:
            out.append(words[i])
            i += 1
    return out


# 補上漏掉的話：沒有字幕的人聲至少多長才重聽，中間隔多久以內算同一段，一次最多聽幾秒，兩次聽到的要多像，模型要多有把握
SKIPPED, NEAR, LONGEST, SAME, SURE = 0.5, 0.7, 25, 0.7, -0.75
JUST_NOISE = re.compile("[哈呵嘿嘻哼呼啊阿呃嗯喔噢哦欸誒诶哇哎唉唷喲哟呦嗚呜耶啦噠]|(?<![a-z])(?:ha|he|ah|uh|um|oh|wow|la|hoi|yay|i|o|a)(?![a-z])")


def find_skipped(model, audio, lines, should_stop=lambda: False):
    """
    模型卡住的時候會跳過後面整段話（最多 30 秒），明明有人在講，卻沒有字幕。
    這裡找出沒有字幕的人聲，每一段單獨重新聽兩次，兩次差不多才算；只有笑聲和語助詞的不算。
    lines：現在的字幕。回傳 [[(文字, 開始, 結束), ...], ...]，影片裡的時間，照順序。
    """
    from faster_whisper.vad import VadOptions
    spans = sorted((x["start"], x["end"]) for x in lines)
    pieces = []  # 有人聲、沒字幕的地方
    for at, end in speech_spans(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=0)):
        at, end = at / 16000, end / 16000
        for a, b in spans[max(0, bisect_right(spans, (at, 0)) - 8):]:
            if a >= end:
                break
            if b > at:
                if a - at > 0.1:
                    pieces.append((at, a))
                at = max(at, b)
        if end - at > 0.1:
            pieces.append((at, end))
    groups = []
    for a, b in pieces:
        if (groups and a - groups[-1][-1][1] < NEAR and b - groups[-1][0][0] <= LONGEST
                and not any(s < a and e > groups[-1][-1][1] for s, e in spans)):
            groups[-1].append((a, b))
        else:
            groups.append([(a, b)])

    def plain(s):
        return "".join(c for c in s.lower() if c.isalnum())

    def once(a, b, pad, prompt):
        rest = np.zeros(int(pad * 16000), np.float32)
        low = max(0.0, a - 0.15)
        clip = np.concatenate([rest, audio[int(low * 16000):int((b + 0.15) * 16000)], rest])
        segs = list(model.transcribe(clip, language="zh", beam_size=5, initial_prompt=prompt, temperature=0, max_new_tokens=160,
                                     condition_on_previous_text=False, word_timestamps=True)[0])
        words = unloop([(w.word, min(max(w.start - pad + low, a), b), min(max(w.end - pad + low, a), b))
                        for s in segs for w in s.words or []])
        return words, (sum(s.avg_logprob for s in segs) / len(segs) if segs else -9)

    def hear(a, b):
        words, sure = once(a, b, 0.5, PROMPT)
        text = plain("".join(w[0] for w in words))
        real = JUST_NOISE.sub("", "".join(w[0] for w in words).lower())
        said = len(re.findall(r"[a-z']+|[0-9]+|[^\W_a-z0-9]", real))
        if sure < SURE or said < 2 or len(plain(real)) < len(text) * 0.3 or MADE_UP.search(text):
            return None
        if len(text) > (b - a) * 14 or len(text) > 8 and len(set(text)) * 4 < len(text):  # 太多字，或一直重複：是編的
            return None
        near = ToTraditional()(text)  # 前後的字幕已經有這句，只是時間沒有蓋滿
        for x in lines:
            if x["end"] > a - 1.5 and x["start"] < b + 1.5:
                other = plain(x["text"])
                if near in other or other and SequenceMatcher(None, near, other).ratio() >= 0.6:
                    return None
        again, sure = once(a, b, 0.3, None)
        if sure < SURE or SequenceMatcher(None, text, plain("".join(w[0] for w in again))).ratio() < SAME:
            return None
        return words

    found = []
    for g in groups:
        tries = [(g[0][0], g[-1][1])] + (g if len(g) > 1 else [])  # 整段聽不清楚的話，再一小段一小段聽
        for n, (a, b) in enumerate(tries):
            if should_stop():
                return found
            words = hear(a, b) if b - a >= SKIPPED else None
            if words:
                found.append(words)
                if n == 0:
                    break
    return found


def put_in(lines, extra):
    """把補上的字幕放進空的地方，不蓋到原本的字幕。"""
    out = sorted(lines, key=lambda x: x["start"])
    for x in extra:
        k = bisect_right([y["start"] for y in out], (x["start"] + x["end"]) / 2)
        a = max(x["start"], out[k - 1]["end"] if k else 0.0)
        b = min(x["end"], out[k]["start"] if k < len(out) else x["end"])
        if b - a >= max(0.3, (x["end"] - x["start"]) * 0.5):
            out.insert(k, {**x, "start": round(a, 3), "end": round(b, 3)})
    return out


REC_SHARE = 0.35  # 有智慧斷句時，辨識大約占全部時間的多少（給進度條用）


def transcribe_lines(model, src, taiwan_phrases=False, max_chars=16, vocab="", lex=None,
                     report=lambda stage, progress, part: None, should_stop=lambda: False, split="flow", upper="all",
                     on_cut=lambda lines, rest: None, script=""):
    """
    辨識 src，回傳 (音訊秒數, 字幕行產生器)。
    每一行是 {"start": 秒, "end": 秒, "text": 文字}，辨識出來就馬上產生。
    自動換過麥塊名詞的行會多一個 "fixed"：[[現在的字, 原本的字], ...]。
    最後如果智慧斷句成功，會再產生一個 {"replace": [重新斷句的全部字幕]}，用來換掉前面的；
    失敗的話是 {"problem": 原因}，前面的字幕就是最後的結果。
    vocab：額外的常用詞彙。lex：詞庫（預設讀 lexicon.json），包含常用詞彙和自動修正。
    split：斷句方式。"flow" = 一口氣一句（「哇 這棟房子好大」）；"solo" = 句首的「哇、欸、ok」自己一句。
    upper：英文大寫。"all" = 全部（OH MY GOD）；"first" = 每個字的開頭（Oh My God）；"none" = 照聽到的。
    report(階段名稱, 全部的進度 0~1, 這個階段的進度 0~1)：回報進度。should_stop()：使用者按了停止，還沒開始辨識的話會丟出 InterruptedError。
    script：逐字稿，用來修正聽錯的字（transcript.py）。
    on_cut(剛切好的幾句, 接下來還沒切的字)：智慧斷句做到哪裡，給進度視窗的動畫用。
    """
    if not model.model.model_is_loaded:  # 上次跑語意模型時，把顯示卡的記憶體讓出來了
        model.model.load_model()
    if lex is None:
        lex = lexicon.load()
    to_trad = ToTraditional()
    minecraft = "minecraft" in lex["presets"]
    script = Script(script_text(script), minecraft) if script.strip() else None
    minecraft = script.minecraft if script else minecraft  # 稿子不是在講麥塊：不套麥塊用詞
    wrote = script.wrote if script else lambda *_: False  # 稿子本來就這樣寫的，後面這兩步也不能改
    fixes = lexicon.make_fixer([p for p in lex["fixes"] if not wrote(*p)], lexicon.CASES[upper])
    fix = (lambda s: fixes(taiwan_words(s, wrote))) if taiwan_phrases else fixes
    all_words = lexicon.all_words(lex, parse_vocab(vocab))
    add_words(all_words)  # 斷句時不要切開詞庫裡的詞
    if minecraft:
        add_words(mcwords.long_names())
    words_list = lexicon.hotwords(all_words)
    # 提示詞：引導模型輸出繁體字、加上標點（標點幫助斷句）。
    # 常用詞彙放在 hotwords：它會套用到整支影片（提示詞只影響開頭 30 秒）
    prompt = "以下是繁體中文的字幕，包含標點符號。"
    def reading(f):
        report("讀取聲音", 0, f)

    audio = src if hasattr(src, "dtype") else read_audio(
        str(src), lambda f: reading(f * READ), should_stop)  # 檔案路徑，或已經解好的聲音
    if should_stop():
        raise InterruptedError
    settings = {"language": "zh", "beam_size": 5, "initial_prompt": prompt}
    seconds = audio.size / 16000
    reading(READ)
    trimmed = Trimmed(audio)  # 自動跳過沒有人聲的片段
    reading(TRIM)
    missed = []
    try:
        missed = find_missed(model, audio, trimmed, should_stop, script,
                             lambda f: reading(TRIM + (1 - TRIM) * f))
        if missed:
            trimmed.add(audio, missed)
    except Exception:  # noqa: BLE001  只是多找幾句，出問題就和以前一樣
        missed = []
    if should_stop():
        raise InterruptedError
    segments, _ = model.transcribe(
        trimmed.audio,
        **settings,
        word_timestamps=True,  # 每個字的時間點，用來斷句
        hotwords=" ".join(words_list) or None,
    )

    smart = None  # 真的開始辨識才準備（run），中途停止時才收得掉
    heard = []  # 辨識出來的每一句（影片裡的時間），智慧斷句要再用一次

    def listen(start, end, hints):
        """把一小段重新聽一次，hints：可能是哪幾個詞。"""
        clip = trimmed.audio[int(max(0.0, start - 0.3) * 16000):int((end + 0.3) * 16000)]
        again, _ = model.transcribe(clip, **settings, hotwords=" ".join(hints), temperature=0,
                                    condition_on_previous_text=False)
        return ToTraditional()("".join(s.text for s in again))

    def score(start, end, texts, audio=None):
        """這一小段的聲音和每一種文字有多像：越大越像。"""
        sound = trimmed.audio if audio is None else audio
        mel = model.feature_extractor(sound[int(max(0.0, start - 0.15) * 16000):int((end + 0.15) * 16000)], padding=160)
        size = min(mel.shape[1], 3000)
        seen = model.encode(np.pad(mel[:, :size], ((0, 0), (0, 3000 - size))))
        tok = Tokenizer(model.hf_tokenizer, True, task="transcribe", language="zh")
        got = [model.model.align(seen, tok.sot_sequence, [tok.encode(t)], size // 2)[0] for t in texts]
        return [float(np.log(np.maximum(g.text_token_probs, 1e-9)).sum()) for g in got]

    def corrected(words, listen=listen):
        """換掉聽錯的麥塊名詞；出問題的話就用原本的，不能讓辨識停下來。"""
        try:
            return mcwords.correct(words, listen, add_words, *([script.allows] if script else []))
        except Exception:  # noqa: BLE001
            return words

    def recognized(voice):
        """辨識出來的每一句。"""
        for seg in segments:
            if should_stop():
                return
            words = [(w.word, w.start, w.end) for w in seg.words or []] or [(seg.text, seg.start, seg.end)]
            words = unloop(to_trad.words(words))
            if minecraft:
                words = corrected(words)
            if script:
                try:
                    words = script.correct(words, listen, score)
                except Exception:  # noqa: BLE001  稿子對不起來的話就照聽到的，不能讓辨識停下來
                    pass
            if smart:
                smart.hear(words)  # 給它剪過的聲音裡的時間：空白前後的字才分得清楚
            words = trimmed.restore(words, voice)
            heard.append(words)
            part = min(words[-1][2] / seconds, 1.0) if seconds else 0
            report("辨識中", part * (REC_SHARE if smart else 1), part)
            yield words

    def aligned(source, realigner):
        """每一句，字的時間已經對到實際的聲音。"""
        for words in source:
            yield from realigner.add(words)
        yield from realigner.flush()

    def lines(source, voice, breaks=None):
        realigner = Realigner(voice, exact=breaks is not None)
        builder = (LineBuilder(max_chars, fix, breaks, solo=True) if split == "solo"
                   else FlowBuilder(max_chars, fix, breaks))
        for words in aligned(forward(source), realigner):
            for k, (word, start, end) in enumerate(words):
                yield from builder.add_word(word, start, end, seg_first=(k == 0))
        yield from builder.finish()

    def run():
        nonlocal smart
        smart = start_smart_break(trimmed.audio)
        try:
            voice = Voice(audio, missed)
            first = []
            for x in polish(lines(recognized(voice), voice), voice):
                first.append(x)
                yield x
            extra = [] if should_stop() else skipped(first, voice)
            if extra:
                yield {"replace": put_in(first, extra)}
            if smart and heard and not should_stop():
                for x in improve(voice):
                    yield {"replace": put_in(x["replace"], extra)} if "replace" in x else x
        finally:
            if smart:
                smart.cancel()

    def skipped(have, voice):
        """模型跳過沒聽的話，做成字幕。"""
        def listen_at(start, end, hints):
            again, _ = model.transcribe(audio[int(max(0.0, start - 0.3) * 16000):int((end + 0.3) * 16000)], **settings,
                                        hotwords=" ".join(hints), temperature=0, condition_on_previous_text=False)
            return ToTraditional()("".join(s.text for s in again))

        try:
            groups = []
            for words in find_skipped(model, audio, have, should_stop):
                words = to_trad.words(words)
                if minecraft:
                    words = corrected(words, listen_at)
                if script:
                    words = script.correct(words, listen_at, lambda a, b, t: score(a, b, t, audio))
                groups.append(words)
            return list(polish(lines(groups, voice), voice)) if groups else []
        except Exception:  # noqa: BLE001  只是多找幾句，出問題就和以前一樣
            return []

    def improve(voice):
        try:
            report("智慧斷句中", REC_SHARE, 0)
            units = spoken_units(heard)
            tokens = spoken_tokens(units)
            draft = Draft(units, max_chars, fix, split == "solo")

            def sure(at, got):
                try:
                    on_cut(*draft.add(got))
                except Exception:  # noqa: BLE001  只是給進度視窗看的，出問題也不能影響字幕
                    pass

            sure(0, [])
            model.model.unload_model()  # 語意模型也要用顯示卡，先把記憶體讓出來；下次辨識再載入
            timed, breaks = smart.finish(
                tokens, lambda f: report("智慧斷句中", REC_SHARE + (1 - REC_SHARE) * f, f), should_stop, sure)
            timed = [trimmed.restore(words, voice, rough) for words, rough in zip(timed, smart.heard)]
            better = list(polish(lines(timed, voice, settle_breaks(tokens, breaks)), voice, True))
        except InterruptedError:
            return
        except Exception as e:  # noqa: BLE001  智慧斷句失敗不能讓辨識好的字幕不見
            if should_stop():  # 是因為按了停止才中斷的，不是失敗
                return
            yield {"problem": f"{type(e).__name__}: {e}"}
            return
        yield {"replace": better}

    return seconds, run()


def transcribe_to_srt(model, src, out, taiwan_phrases=False,
                      on_segment=None, should_stop=None, max_chars=16, vocab=""):
    """
    辨識 src 並寫入 out（SRT）。給指令版和簡易視窗版使用。
    on_segment(進度0~1, 時間字串, 文字)：每辨識出一行就呼叫一次。
    回傳 (行數, 音訊秒數, 是否被中止)。
    """
    duration, gen = transcribe_lines(model, src, taiwan_phrases, max_chars, vocab,
                                     should_stop=should_stop or (lambda: False))
    result, stopped = [], False
    for line in gen:
        if should_stop and should_stop():
            stopped = True
            break
        if "problem" in line:
            print("智慧斷句沒有成功，這次用原本的斷句方式：" + line["problem"], file=sys.stderr)
            continue
        if "replace" in line:  # 智慧斷句的結果，換掉前面全部
            result = line["replace"]
            if on_segment:
                for x in result:
                    on_segment(1.0, format_time(x["start"]), x["text"])
            continue
        result.append(line)
        if len(result) % 20 == 0:  # 定期存檔，中途當掉也不會全部白做
            write_srt(out, result)
        if on_segment:
            p = min(line["end"] / duration, 1.0) if duration else 0
            on_segment(p, format_time(line["start"]), line["text"])
    write_srt(out, result)
    return len(result), duration, stopped


def main():
    parser = argparse.ArgumentParser(description="語音辨識並產生繁體中文 SRT 字幕")
    parser.add_argument("input", help="影片或音訊檔路徑")
    parser.add_argument("-o", "--output", help="輸出的 .srt 路徑（預設與輸入檔同名）")
    parser.add_argument("--model", default="breeze",
                        help="模型：breeze（台灣國語，預設）、large-v3、medium、small")
    parser.add_argument("--taiwan-phrases", action="store_true",
                        help="同時把詞彙轉成台灣慣用語")
    parser.add_argument("--max-chars", type=int, default=16, help="每行最多字數")
    parser.add_argument("--vocab", default="", help="常用詞彙，例如「頻道名稱、麥塊、終界龍」")
    args = parser.parse_args()

    src = Path(args.input)
    if not src.exists():
        sys.exit(f"找不到檔案：{src}")
    out = Path(args.output) if args.output else src.with_suffix(".srt")

    model, device = load_model(args.model)
    print(f"使用 {device} 載入模型 {args.model}")
    print(f"開始辨識：{src.name}")
    start = time.time()
    count, duration, _ = transcribe_to_srt(
        model, src, out, args.taiwan_phrases, max_chars=args.max_chars, vocab=args.vocab,
        on_segment=lambda p, t, text: print(f"[{t}] {text}"),
    )
    elapsed = time.time() - start
    print(f"\n完成！共 {count} 行，音訊長度 {duration:.0f} 秒，花費 {elapsed:.0f} 秒")
    print(f"字幕已存到：{out}")


if __name__ == "__main__":
    main()
