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
import sys
import time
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
from aligner import Realigner, polish  # noqa: E402
from segmenter import LineBuilder, add_words  # noqa: E402
from srt_io import format_time, write_srt  # noqa: E402

# 介面上的模型名稱 → 實際下載的模型
MODEL_ALIASES = {
    "breeze": "SoybeanMilk/faster-whisper-Breeze-ASR-25",  # 聯發科 Breeze ASR 25：台灣國語、中英夾雜
}


def load_model(name: str):
    """優先用顯示卡；失敗就退回 CPU。回傳 (模型, 裝置名稱)。"""
    name = MODEL_ALIASES.get(name, name)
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


def transcribe_lines(model, src, taiwan_phrases=False, max_chars=16, vocab="", lex=None):
    """
    辨識 src，回傳 (音訊秒數, 字幕行產生器)。
    每一行是 {"start": 秒, "end": 秒, "text": 文字}，辨識出來就馬上產生。
    vocab：額外的常用詞彙。lex：詞庫（預設讀 lexicon.json），包含常用詞彙和自動修正。
    """
    if lex is None:
        lex = lexicon.load()
    to_trad = OpenCC("s2twp" if taiwan_phrases else "s2tw").convert
    fix = lexicon.make_fixer(lex["fixes"])
    all_words = lexicon.all_words(lex, parse_vocab(vocab))
    add_words(all_words)  # 斷句時不要切開詞庫裡的詞
    words_list = lexicon.hotwords(all_words)
    # 提示詞：引導模型輸出繁體字、加上標點（標點幫助斷句）。
    # 常用詞彙放在 hotwords：它會套用到整支影片（提示詞只影響開頭 30 秒）
    prompt = "以下是繁體中文的字幕，包含標點符號。"
    audio = src if hasattr(src, "dtype") else decode_audio(str(src), sampling_rate=16000)  # 檔案路徑，或已經解好的聲音
    segments, info = model.transcribe(
        audio,
        language="zh",
        vad_filter=True,  # 自動跳過沒有人聲的片段
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=5,
        word_timestamps=True,  # 每個字的時間點，用來斷句
        initial_prompt=prompt,
        hotwords=" ".join(words_list) or None,
    )

    def sentences(realigner):
        """辨識出來的每一句，字的時間已經對到實際的聲音。"""
        for seg in segments:
            words = [(w.word, w.start, w.end) for w in seg.words or []] or [(seg.text, seg.start, seg.end)]
            yield from realigner.add(words)
        yield from realigner.flush()

    def lines(realigner):
        builder = LineBuilder(max_chars, lambda s: fix(to_trad(s)))
        for words in sentences(realigner):
            for k, (word, start, end) in enumerate(words):
                yield from builder.add_word(word, start, end, seg_first=(k == 0))
        yield from builder.finish()

    def run():
        realigner = Realigner(audio)
        yield from polish(lines(realigner), realigner.voice)

    return info.duration, run()


def transcribe_to_srt(model, src, out, taiwan_phrases=False,
                      on_segment=None, should_stop=None, max_chars=16, vocab=""):
    """
    辨識 src 並寫入 out（SRT）。給指令版和簡易視窗版使用。
    on_segment(進度0~1, 時間字串, 文字)：每辨識出一行就呼叫一次。
    回傳 (行數, 音訊秒數, 是否被中止)。
    """
    duration, gen = transcribe_lines(model, src, taiwan_phrases, max_chars, vocab)
    result, stopped = [], False
    for line in gen:
        if should_stop and should_stop():
            stopped = True
            break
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
