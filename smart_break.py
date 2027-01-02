"""
智慧斷句：辨識完以後，用兩個在本機跑的模型決定字幕要斷在哪裡。

  1. 聽聲音（Listener，Qwen3-ForcedAligner）：重新對每個字的時間，停頓才會算在對的字上。
  2. 懂語意（Reader，Qwen3.5，用 llama.cpp 執行）：看整段文字，判斷每個字後面是不是一句話講完了。
     輸出用文法規則鎖住：只能在字和字之間加標點，不可能改到任何一個字。

這個檔案是獨立的：任何一步失敗（沒下載、記憶體不夠…），make_srt.py 都會用原本的斷句方式。
要整個拿掉的話，刪掉這個檔案，字幕產生器就會變回原本的斷句。
"""

import itertools
import json
import math
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

import net

RATE = 16000
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

ALIGN_REPO = "flache/Qwen3-ForcedAligner-0.6B-ONNX-INT8"
ALIGN_REV = "8f13406a936a978d572713ee42552703b2be392f"
ALIGN_FILES = ("forced_aligner.onnx", "forced_aligner.onnx.data", "vocab.json", "merges.txt")


def _here(repo, name, rev, root):
    """下載過的模型檔在哪裡；還沒下載過是 None。"""
    from huggingface_hub import hf_hub_download
    try:
        return hf_hub_download(repo, name, revision=rev, cache_dir=root, local_files_only=True)
    except Exception:  # noqa: BLE001
        return None


def _fetch(repo, name, rev, root, bar=None):
    """模型檔在哪裡；還沒下載就先下載。bar：進度條的類別（見 download.py）。"""
    from huggingface_hub import hf_hub_download
    return _here(repo, name, rev, root) or hf_hub_download(
        repo, name, revision=rev, cache_dir=root, **({"tqdm_class": bar} if bar else {}))


# ---------------- 1. 聽聲音：每個字的時間 ----------------
AUDIO_START, AUDIO_PAD, AUDIO_END, STAMP = 151669, 151676, 151670, 151705
SLOT = 0.08          # 模型的時間單位是 80 毫秒
CHUNK = 25.0         # 一次聽幾秒


def _is_cjk(ch):
    return "\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or "\U00020000" <= ch <= "\U0002ceaf"


def _tokens(words):
    """把辨識出來的詞拆成模型要的單位：一個中文字、或一個完整的英文單字。回傳 [(文字, [第幾個詞, ...])]。"""
    out, run, owner = [], "", []

    def flush():
        nonlocal run, owner
        if run:
            out.append((run, owner))
        run, owner = "", []

    for k, (text, _, _) in enumerate(words):
        for ch in text:
            if _is_cjk(ch):
                flush()
                out.append((ch, [k]))
            elif ch == "'" or unicodedata.category(ch)[0] in "LN":
                run += ch
                if not owner or owner[-1] != k:
                    owner = owner + [k]
            else:
                flush()
    flush()
    return out


def _monotonic(t):
    """時間應該越來越晚：找出最長的遞增序列，其他的用前後補上。"""
    import bisect
    tails, idx, parent = [], [], [-1] * len(t)
    for i, v in enumerate(t):
        p = bisect.bisect_right(tails, v)
        if p == len(tails):
            tails.append(v)
            idx.append(i)
        else:
            tails[p], idx[p] = v, i
        parent[i] = idx[p - 1] if p else -1
    keep, i = [], idx[-1] if idx else -1
    while i >= 0:
        keep.append(i)
        i = parent[i]
    keep.reverse()
    return np.interp(np.arange(len(t)), keep, np.asarray(t, float)[keep])


class Listener:
    def __init__(self, root=None, threads=None):
        import onnxruntime as ort
        from faster_whisper.feature_extractor import FeatureExtractor
        from tokenizers import Tokenizer, models, pre_tokenizers
        path = {f: _fetch(ALIGN_REPO, f, ALIGN_REV, root) for f in ALIGN_FILES}
        opt = ort.SessionOptions()
        opt.log_severity_level = 3
        opt.intra_op_num_threads = threads or max(1, (os.cpu_count() or 4) * 3 // 4)
        self.net = ort.InferenceSession(path["forced_aligner.onnx"], opt, providers=["CPUExecutionProvider"])
        self.mel = FeatureExtractor(feature_size=128)
        self.tok = Tokenizer(models.BPE.from_file(path["vocab.json"], path["merges.txt"]))
        self.tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)

    def _times(self, audio, tokens):
        """每個單位的 (開始, 結束)，單位是秒，從這段聲音的開頭算起。"""
        feats = self.mel(audio, padding=0)[:, :audio.size // 160].astype(np.float32)
        n = feats.shape[1]
        rest = n % 100
        pads = ((((rest - 1) // 2 + 1) - 1) // 2 + 1 - 1) // 2 + 1 + n // 100 * 13
        ids = [AUDIO_START] + [AUDIO_PAD] * pads + [AUDIO_END]
        for t, _ in tokens:
            ids += self.tok.encode(t).ids + [STAMP, STAMP]
        ids = np.asarray([ids], np.int64)
        logits = self.net.run(["logits"], {
            "input_ids": ids, "attention_mask": np.ones_like(ids),
            "input_features": feats[None], "feature_attention_mask": np.ones((1, n), np.int32)})[0][0]
        t = _monotonic(logits[ids[0] == STAMP].argmax(-1).tolist()) * SLOT
        return np.minimum(t, audio.size / RATE).reshape(-1, 2)

    def retime(self, sentences, audio):
        """
        sentences：一句一句進來的 [(文字, 開始, 結束), ...]（可以一邊辨識一邊給），
        一句一句回傳時間重新對過的同樣格式。
        """
        batch, last = [], 0.0
        for s in itertools.chain(sentences, [None]):
            # 收集到夠長，或遇到很久沒人講話，就先聽這一段
            if batch and (s is None or s[-1][2] - batch[0][0][1] > CHUNK or s[0][1] - batch[-1][-1][2] > 3.0):
                # 前後多聽一點：原本的時間可能差零點幾秒；但不要聽到上一句、下一句的字
                end = batch[-1][-1][2]
                lo = max(0.0, batch[0][0][1] - 0.6, last - 0.1)
                hi = min(end + 0.6, audio.size / RATE, max(end, s[0][1]) + 0.2 if s else math.inf)
                batch = self._batch(batch, audio[int(lo * RATE):int(hi * RATE)], lo)
                last = batch[-1][-1][2]
                yield from batch
                batch = []
            if s is not None:
                batch.append(s)

    def _batch(self, batch, clip, lo):
        words = [w for s in batch for w in s]
        tokens = _tokens(words)
        if not tokens or clip.size < RATE // 5:
            return batch
        times = self._times(clip, tokens) + lo
        got = {}
        for (text, owner), (a, b) in zip(tokens, times):
            for n, k in enumerate(owner):  # 一個英文單字跨好幾個詞（Mine + craft）：平均分
                s, e = a + (b - a) * n / len(owner), a + (b - a) * (n + 1) / len(owner)
                got[k] = (min(got[k][0], s), max(got[k][1], e)) if k in got else (s, e)
        fixed, last = [], lo
        for k, (text, s, e) in enumerate(words):
            a, b = got.get(k, (last, last))
            if abs(a - s) > 3.0:  # 差太多：這段可能聽錯了，用原本的時間
                a, b = s, e
            a = max(a, last)
            b = max(a, b)
            fixed.append((text, float(a), float(b)))
            last = b
        out, i = [], 0
        for s in batch:
            out.append(fixed[i:i + len(s)])
            i += len(s)
        return out


# ---------------- 2. 懂語意：哪裡是一句話的結尾 ----------------
LLM_REPO, LLM_FILE = "unsloth/Qwen3.5-4B-GGUF", "Qwen3.5-4B-Q4_K_M.gguf"
LLM_REV = "e87f176479d0855a907a41277aca2f8ee7a09523"
ENGINE = "llama-b13368-bin-win-vulkan-x64"  # llama.cpp 1.2.0 正式版；Vulkan 版不分顯示卡廠牌
ENGINE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/b13368/{ENGINE}.zip"
ENGINE_SHA = "77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07"
SIZES = {"forced_aligner.onnx.data": 955_605_760, LLM_FILE: 2_740_937_888}  # 大的檔案有多大（給進度用）

WINDOW = 260         # 一次給模型看幾個字
AHEAD = 40           # 最後這幾個字後面還有話沒看到，判斷不準，留給下一次
HARD, SOFT = "。？！", "，"
PROMPT = ("你是專業的字幕編輯。使用者會給你一段影片裡講話的逐字稿，沒有標點符號。請依照語意加上標點符號："
          "一句話講完了用「。」、問句用「？」、同一句裡面的停頓或語助詞用「，」。"
          "講話的人常常一口氣接著講下一句，請仔細判斷每一句真正在哪裡結束。"
          "不能增加、刪除或修改任何一個字，直接輸出加好標點的逐字稿。")


def _engine(folder, bar=None):
    """llama.cpp 的執行檔；還沒有就下載（約 30 MB），並核對檔案指紋。"""
    import hashlib
    exe = Path(folder) / ENGINE / "llama-server.exe"
    if exe.is_file():
        return exe
    Path(folder).mkdir(parents=True, exist_ok=True)
    with net.urlopen(ENGINE_URL, timeout=120) as r:
        progress = bar(total=int(r.headers.get("Content-Length") or 0)) if bar else None
        data = bytearray()
        while chunk := r.read(1 << 18):
            data += chunk
            if progress:
                progress.update(len(chunk))
    if hashlib.sha256(data).hexdigest() != ENGINE_SHA:
        raise RuntimeError("下載的斷句程式和原版不一樣")
    import io
    import shutil
    tmp = exe.parent.with_name(ENGINE + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(tmp)
    os.replace(tmp, exe.parent)
    return exe


def _die_with_us(proc):
    """字幕產生器關掉（或當掉）時，斷句程式也要跟著結束，不能留在背景占用顯示卡。"""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                    ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    info = Extended()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k32.AssignProcessToJobObject(job, int(proc._handle))
    return job  # 握著它；我們結束時 Windows 會自動關掉整個工作


class Reader:
    def __init__(self, root=None, engine_dir=".", model=None, should_stop=None):
        model = model or _fetch(LLM_REPO, LLM_FILE, LLM_REV, root)
        exe = _engine(engine_dir)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.key = secrets.token_urlsafe(24)
        self.url = f"http://127.0.0.1:{port}"
        self.proc = subprocess.Popen(
            [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), "-c", "4096", "-np", "1",
             "--reasoning", "off", "--no-webui"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "LLAMA_API_KEY": self.key}, creationflags=NO_WINDOW)
        self.job = _die_with_us(self.proc)
        if should_stop:
            threading.Thread(target=self._watch, args=(should_stop,), daemon=True).start()
        try:
            self._wait()
        except BaseException:
            self.close()
            raise

    def _watch(self, should_stop):
        """按了停止就直接關掉斷句程式，不用等它載入完、或想完這一段。"""
        while self.proc.poll() is None:
            if should_stop():
                self.proc.kill()
                return
            time.sleep(0.1)

    def _wait(self, timeout=180):
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError("斷句模型沒辦法啟動（可能是顯示卡記憶體不夠）")
            try:
                if self._call("/health", timeout=3).get("status") == "ok":
                    return
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("斷句模型啟動太久")

    def _open(self, path, body=None, timeout=180):
        return urllib.request.urlopen(urllib.request.Request(
            self.url + path, data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key}), timeout=timeout)

    def _call(self, path, body=None, timeout=180):
        with self._open(path, body, timeout) as r:
            return json.load(r)

    def _steps(self, body):
        """讓模型一邊寫一邊傳回來：每寫一小段就給一次（那一段的文字和機率），不用等它全部寫完。"""
        with self._open("/completion", {**body, "stream": True}) as r:
            for line in r:
                if line.startswith(b"data: {"):
                    yield from json.loads(line[6:]).get("completion_probabilities") or []

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)

    def breaks(self, tokens, on_progress=None, should_stop=None, on_sure=None):
        """
        tokens：[(文字, 前面有沒有空格), ...]，一個中文字或一個英文單字。
        回傳每個 token 後面「是一句話結尾」「是句子中的停頓」的機率 [(p, q), ...]。
        on_sure(a, 機率)：從第 a 個字開始的這幾個字已經確定了（最後一個字是一句話的結尾），不用等全部做完。
        """
        out, i, n = [(0.0, 0.0)] * len(tokens), 0, len(tokens)
        while i < n:
            if should_stop and should_stop():
                raise InterruptedError
            part = tokens[i:i + WINDOW]
            last, told, seen = i + len(part) >= n, 0, []
            limit = len(part) - (0 if last else AHEAD)  # 再後面的下一次還會重看，不算確定

            def token(p):
                nonlocal told
                seen.append(p)
                if p[0] >= 0.5 and len(seen) <= limit:
                    on_sure(i + told, seen[told:])
                    told = len(seen)

            got = self._ask(part, token if on_sure else None)
            if last:
                out[i:] = got
                if on_sure and told < len(got):
                    on_sure(i + told, got[told:])
                break
            # 下一次從這一段最後一個完整的句子後面開始
            safe = range(len(part) - AHEAD, len(part) // 2, -1)
            cut = (next((k for k in safe if got[k - 1][0] >= 0.5), None)
                   or max(safe, key=lambda k: sum(got[k - 1])))
            out[i:i + cut] = got[:cut]
            if on_sure and told < cut:
                on_sure(i + told, got[told:cut])
            i += cut
            if on_progress:
                on_progress(i / n)
        if on_progress:
            on_progress(1.0)
        return out

    def _ask(self, part, on_token=None):
        """on_token(機率)：每決定好一個字就呼叫一次，照順序。"""
        quote = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731
        source = "".join((" " if sp and k else "") + t for k, (t, sp) in enumerate(part))
        # 文法：照順序輸出原本的每一個字，字和字之間可以加一個標點
        rule = " ".join((quote(" ") + " " if sp and k else "") + quote(t) + " p" for k, (t, sp) in enumerate(part))
        prompt = self._call("/apply-template", {
            "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": source}],
            "chat_template_kwargs": {"enable_thinking": False}})["prompt"]
        steps = self._steps({
            "prompt": prompt, "grammar": f"root ::= {rule}\np ::= [{SOFT}{HARD}]?", "temperature": 0,
            "n_predict": len(source) * 3 + 50, "n_probs": 12, "cache_prompt": True})
        ends, pos = {}, 0  # 第幾個字（不算空格）是哪個 token 的結尾
        for k, (t, _) in enumerate(part):
            pos += len(t)
            ends[pos] = k
        import codecs
        decode = codecs.getincrementaldecoder("utf-8")("ignore").decode  # 少見的字會被拆成好幾個 token
        out, pos, marked, told = [(0.0, 0.0)] * len(part), 0, False, 0
        for step in steps:
            if pos in ends and not marked:
                p = q = 0.0
                for c in step["top_logprobs"]:
                    head = c["token"][:1]
                    if head and head in HARD:
                        p += math.exp(c["logprob"])
                    elif head and head in SOFT:
                        q += math.exp(c["logprob"])
                while on_token and told < ends[pos]:  # 同一個字可能會算兩次（後面有空格），往下一個字走了才算數
                    on_token(out[told])
                    told += 1
                out[ends[pos]] = (p, q)
            text = decode(bytes(step["bytes"]) if step.get("bytes") else step["token"].encode("utf-8"))
            marked = text.strip()[-1:] in tuple(HARD + SOFT) or (marked and not text.strip())
            pos += sum(1 for ch in text if not ch.isspace() and ch not in HARD + SOFT)
        if pos != sum(len(t) for t, _ in part):
            raise RuntimeError("斷句模型的輸出不完整")
        while on_token and told < len(out):
            on_token(out[told])
            told += 1
        return out


# ---------------- 兩個合在一起 ----------------
class SmartBreaker:
    """
    辨識的同時，在背景用處理器聽聲音；辨識完再用顯示卡跑語意模型。
    用法：每辨識出一句就 hear()，全部辨識完後呼叫 finish()。
    """

    def __init__(self, audio, root=None, engine_dir="."):
        self.audio, self.root, self.engine_dir = audio, root, engine_dir
        self.heard, self.timed, self.error = [], [], None
        self.inbox, self.stop = queue.Queue(), threading.Event()
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()

    def hear(self, words):
        self.heard.append(words)
        self.inbox.put(words)

    def cancel(self):
        self.stop.set()
        self.inbox.put(None)

    def _listen(self):
        try:
            for s in Listener(self.root).retime(iter(self.inbox.get, None), self.audio):
                self.timed.append(s)
                if self.stop.is_set():
                    return
        except Exception as e:  # noqa: BLE001  交給 finish() 回報
            self.error = e

    def finish(self, tokens, report=lambda f: None, should_stop=lambda: False, on_sure=None):
        """on_sure：見 Reader.breaks。回傳 (時間重新對過的句子, 每個字後面的斷句機率)。被中止時丟出 InterruptedError。"""
        self.inbox.put(None)
        total, share = max(1, len(self.heard)), 0.0

        def tell(f):
            nonlocal share
            share = f
            report(0.5 * share + 0.5 * len(self.timed) / total)

        try:
            reader = Reader(self.root, self.engine_dir, should_stop=should_stop)
            try:
                breaks = reader.breaks(tokens, tell, should_stop, on_sure)
            finally:
                reader.close()
            while self.thread.is_alive():
                if should_stop():
                    raise InterruptedError
                self.thread.join(0.3)
                tell(1.0)
        finally:
            self.cancel()
        if self.error:
            raise self.error
        if len(self.timed) != total:
            raise RuntimeError("聽聲音的模型沒有聽完")
        return self.timed, breaks


def left(root=None, engine_dir="."):
    """還有多少要下載（大約幾個位元組）；0 = 都下載好了。第一次使用大約是 3.4 GB。"""
    files = [(ALIGN_REPO, f, ALIGN_REV) for f in ALIGN_FILES] + [(LLM_REPO, LLM_FILE, LLM_REV)]
    size = sum(SIZES.get(name, 1) for repo, name, rev in files if not _here(repo, name, rev, root))
    return size + (0 if (Path(engine_dir) / ENGINE / "llama-server.exe").is_file() else 30_000_000)


def download(root=None, engine_dir=".", bar=None):
    for f in ALIGN_FILES:
        _fetch(ALIGN_REPO, f, ALIGN_REV, root, bar)
    _fetch(LLM_REPO, LLM_FILE, LLM_REV, root, bar)
    _engine(engine_dir, bar)
