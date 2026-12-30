"""可以在字幕樣式裡直接下載的免費字型（都是開放授權，影片和商業用途都可以用）。

下載後放在使用者資料夾的 fonts 裡，只有這個軟體會用到，不會裝進 Windows。
"""
import hashlib
import os
import threading
import urllib.request

from paths import DATA_DIR

GOOGLE = "https://raw.githubusercontent.com/google/fonts/d50d12f162efc7bde4ce60f64b03949c56c9f317/ofl/"
CUBIC = "https://raw.githubusercontent.com/ACh-K/Cubic-11/4c566f7d6cc5c05ee360fe9cff56b5da1fcafd4d/fonts/ttf/"
GENSEN = "https://raw.githubusercontent.com/ButTaiwan/gensen-font/d347d3fffcb45e08857052433a0b432ed4f7ace8/otf/TW/"
FONTS = {  # id：(網址, 大小, 檔案指紋)
    "gensen2-h": (GENSEN + "GenSenRounded2TW-H.otf", 15684388,
                  "1088f309fbc3d10d40b2b0e6ef3b965a881066c021f341fd8afd4eb751564ad6"),
    "gensen2-b": (GENSEN + "GenSenRounded2TW-B.otf", 15807568,
                  "050f9ebf394faab3c0ba59092ae3e4b6686b349eadb3018d76d385c5829a1267"),
    "huninn": (GOOGLE + "huninn/Huninn-Regular.ttf", 4683972,
               "1bd770a5ffc0c06723b567686f8b5db5abf9ab54227f3bbc4e6fd648f4698805"),
    "noto-black": (GOOGLE + "notosanstc/NotoSansTC%5Bwght%5D.ttf", 11941968,
                   "864727d210d54f2537bbe23b3a839436c3992af72de9322af5270897246bd44f"),
    "wenkai-b": (GOOGLE + "lxgwwenkaitc/LXGWWenKaiTC-Bold.ttf", 12881104,
                 "5c9feadfd928f3ae3860e7d001ad3d0d0c55b0157fff08cd4d51b51aca677f23"),
    "cubic11": (CUBIC + "Cubic_11.ttf", 2773732,
                "0193f5f033612496df6b45ee92ac3b335bc6a5a24ff95da55ca87b33e57dcf62"),
    "iansui": (GOOGLE + "iansui/Iansui-Regular.ttf", 9420560,
               "6e6340d80d618a42b48ade9370c34fa37a8210750c6fbc8efe65f23716538a2b"),
    "marker": (GOOGLE + "lxgwmarkergothic/LXGWMarkerGothic-Regular.ttf", 3187360,
               "e6a55cfd5f18dc393f92670a164397a69242cb4eabe1d3feb5dc22fc4947a8ba"),
    "lubrifont": (GOOGLE + "wdxllubrifonttc/WDXLLubrifontTC-Regular.ttf", 10345168,
                  "acae31588d34ba66a51a6271209bdcbb6105962f0f77a74729e69e3938f96775"),
    "chocolate": (GOOGLE + "chocolateclassicalsans/ChocolateClassicalSans-Regular.ttf", 12183000,
                  "e6345f3d92c7a9b7044c31a87d9b61f50220b08c0f1dcc2736e94c2aa587ce03"),
    "serif-black": (GOOGLE + "notoseriftc/NotoSerifTC%5Bwght%5D.ttf", 16851596,
                    "0077e18f57c6908f4a000969880940bdb0dad057c0e8d98b49dc364c3d1b09c6"),
}
DIR = DATA_DIR / "fonts"
_lock = threading.Lock()
_state = {}  # id：{"progress": 0~1} 下載中；{"error": 原因} 失敗


def path(fid):
    """下載好的字型檔；沒有就是 None。"""
    if fid not in FONTS:
        return None
    p = DIR / fid
    return p if p.is_file() and p.stat().st_size == FONTS[fid][1] else None


def state():
    with _lock:
        return {"have": [f for f in FONTS if path(f)], "sizes": {f: v[1] for f, v in FONTS.items()},
                "busy": {f: dict(s) for f, s in _state.items()}}


def download(fid):
    """在背景下載；進度看 state()。"""
    if fid not in FONTS:
        raise ValueError("沒有這個字型")
    with _lock:
        if path(fid) or "progress" in _state.get(fid, {}):
            return
        _state[fid] = {"progress": 0.0}
    threading.Thread(target=_fetch, args=(fid,), daemon=True).start()


def _fetch(fid):
    url, size, sha = FONTS[fid]
    tmp = DIR / (fid + ".part")
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        got, digest = 0, hashlib.sha256()
        req = urllib.request.Request(url, headers={"User-Agent": "subtitle-tool"})
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 18):
                f.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                if got > size:
                    break
                with _lock:
                    _state[fid] = {"progress": got / size}
        if digest.hexdigest() != sha:
            raise ValueError("下載的檔案不完整，請再試一次")
        os.replace(tmp, DIR / fid)
        with _lock:
            _state.pop(fid, None)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        msg = str(e) if isinstance(e, ValueError) else "下載失敗，請確認網路後再試一次"
        with _lock:
            _state[fid] = {"error": msg}
