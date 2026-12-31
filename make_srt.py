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
from difflib import SequenceMatcher
from pathlib import Path


def add_cuda_dll_paths():
    """讓 Windows 找得到用 pip 安裝的 NVIDIA CUDA 函式庫（cuBLAS、cuDNN）。"""
    base = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for bin_dir in glob.glob(str(base / "*" / "bin")):
        os.add_dll_directory(bin_dir)
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]


add_cuda_dll_paths()
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from faster_whisper import WhisperModel, decode_audio  # noqa: E402
from opencc import OpenCC  # noqa: E402

import lexicon  # noqa: E402
import mcwords  # noqa: E402
from aligner import Realigner, Trimmed, Voice, polish  # noqa: E402
from segmenter import (Draft, FlowBuilder, LineBuilder, add_words, settle_breaks,  # noqa: E402
                       spoken_tokens, spoken_units)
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


def load_model(name: str):
    """優先用顯示卡；失敗就退回 CPU。回傳 (模型, 裝置名稱)。"""
    folder = model_folder(name)  # 直接從硬碟打開，不用每次都上網檢查
    name = str(folder) if folder else MODEL_ALIASES.get(name, name)
    root = model_dir()
    try:
        return WhisperModel(name, device="cuda", compute_type="float16", download_root=root), "GPU"
    except Exception:  # noqa: BLE001
        return WhisperModel(name, device="cpu", compute_type="int8", download_root=root), "CPU"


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


def taiwan_words(text, convert=OpenCC("s2twp").convert, back=OpenCC("t2s").convert):
    """詞彙換成台灣用語（軟件 → 軟體）。只換詞，不動本來就對的字（只要、干擾）。"""
    out, done = convert(text), []
    for op, a, b, c, d in SequenceMatcher(None, text, out, autojunk=False).get_opcodes():
        if op == "replace" and b - a == d - c:
            done += [x if back(x) == back(y) else y for x, y in zip(text[a:b], out[c:d])]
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


REC_SHARE = 0.35  # 有智慧斷句時，辨識大約占全部時間的多少（給進度條用）


def transcribe_lines(model, src, taiwan_phrases=False, max_chars=16, vocab="", lex=None,
                     report=lambda stage, progress, part: None, should_stop=lambda: False, split="flow", upper=True,
                     on_cut=lambda lines, rest: None):
    """
    辨識 src，回傳 (音訊秒數, 字幕行產生器)。
    每一行是 {"start": 秒, "end": 秒, "text": 文字}，辨識出來就馬上產生。
    自動換過麥塊名詞的行會多一個 "fixed"：[[現在的字, 原本的字], ...]。
    最後如果智慧斷句成功，會再產生一個 {"replace": [重新斷句的全部字幕]}，用來換掉前面的；
    失敗的話是 {"problem": 原因}，前面的字幕就是最後的結果。
    vocab：額外的常用詞彙。lex：詞庫（預設讀 lexicon.json），包含常用詞彙和自動修正。
    split：斷句方式。"flow" = 一口氣一句（「哇 這棟房子好大」）；"solo" = 句首的「哇、欸、ok」自己一句。
    upper：英文轉成大寫。
    report(階段名稱, 全部的進度 0~1, 這個階段的進度 0~1)：回報進度。should_stop()：使用者按了停止，還沒開始辨識的話會丟出 InterruptedError。
    on_cut(剛切好的幾句, 接下來還沒切的字)：智慧斷句做到哪裡，給進度視窗的動畫用。
    """
    if not model.model.model_is_loaded:  # 上次跑語意模型時，把顯示卡的記憶體讓出來了
        model.model.load_model()
    if lex is None:
        lex = lexicon.load()
    to_trad = ToTraditional()
    fixes = lexicon.make_fixer(lex["fixes"], str.upper if upper else str)
    fix = (lambda s: fixes(taiwan_words(s))) if taiwan_phrases else fixes
    minecraft = "minecraft" in lex["presets"]
    all_words = lexicon.all_words(lex, parse_vocab(vocab))
    add_words(all_words)  # 斷句時不要切開詞庫裡的詞
    words_list = lexicon.hotwords(all_words)
    # 提示詞：引導模型輸出繁體字、加上標點（標點幫助斷句）。
    # 常用詞彙放在 hotwords：它會套用到整支影片（提示詞只影響開頭 30 秒）
    prompt = "以下是繁體中文的字幕，包含標點符號。"
    audio = src if hasattr(src, "dtype") else decode_audio(str(src), sampling_rate=16000)  # 檔案路徑，或已經解好的聲音
    if should_stop():
        raise InterruptedError
    settings = {"language": "zh", "beam_size": 5, "initial_prompt": prompt}
    seconds = audio.size / 16000
    trimmed = Trimmed(audio)  # 自動跳過沒有人聲的片段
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

    def corrected(words):
        """換掉聽錯的麥塊名詞；出問題的話就用原本的，不能讓辨識停下來。"""
        try:
            return mcwords.correct(words, listen, add_words)
        except Exception:  # noqa: BLE001
            return words

    def recognized(voice):
        """辨識出來的每一句。"""
        for seg in segments:
            if should_stop():
                return
            words = [(w.word, w.start, w.end) for w in seg.words or []] or [(seg.text, seg.start, seg.end)]
            words = to_trad.words(words)
            if minecraft:
                words = corrected(words)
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
        realigner = Realigner(voice)
        builder = (LineBuilder(max_chars, fix, breaks, solo=True) if split == "solo"
                   else FlowBuilder(max_chars, fix, breaks))
        for words in aligned(source, realigner):
            for k, (word, start, end) in enumerate(words):
                yield from builder.add_word(word, start, end, seg_first=(k == 0))
        yield from builder.finish()

    def run():
        nonlocal smart
        smart = start_smart_break(trimmed.audio)
        try:
            voice = Voice(audio)
            yield from polish(lines(recognized(voice), voice), voice)
            if smart and heard and not should_stop():
                yield from improve(voice)
        finally:
            if smart:
                smart.cancel()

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
            better = list(polish(lines(timed, voice, settle_breaks(tokens, breaks)), voice))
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
