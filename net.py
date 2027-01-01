"""
連到網路下載東西（更新、字型、斷句程式）。

偶爾會遇到「憑證過期」：電腦時間不對，或是防毒軟體、公司網路、VPN 插在中間。
這時候改用 Windows 自己的方式再驗證一次（和瀏覽器一樣，會自己補上缺的憑證），還是不行才說明原因。
不會略過驗證：不然下載到被掉包的檔案也不知道。
"""

import email.utils
import ssl
import time
import urllib.error
import urllib.request

CLOCK = "http://www.msftconnecttest.com/connecttest.txt"  # Windows 測試網路用的網頁，不用憑證就能看到現在的時間


def _bad_certificate(e):
    return isinstance(e, ssl.SSLCertVerificationError) or isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError)


def _windows():
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001  沒有這個元件就照原本的方式再試一次
        return None


def _clock_off():
    """電腦時間和網路上的差幾秒，不知道是 0。"""
    try:
        with urllib.request.urlopen(CLOCK, timeout=5) as r:
            return time.time() - email.utils.parsedate_to_datetime(r.headers["Date"]).timestamp()
    except Exception:  # noqa: BLE001
        return 0


def urlopen(req, timeout=60):
    """和 urllib.request.urlopen 一樣，多了憑證出問題時的處理。"""
    for n in range(3):
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=_windows() if n else None)
        except (urllib.error.URLError, ssl.SSLError) as e:
            if not _bad_certificate(e):
                raise
            if n < 2:
                time.sleep(n)
    if abs(_clock_off()) > 3600:
        raise RuntimeError("電腦的時間不對，所以沒辦法安全連線。請到 Windows 設定的「時間與語言 → 日期和時間」按「立即同步」，再試一次")
    raise RuntimeError("沒辦法確認連線是安全的，所以先停下來。可能是 VPN、防毒軟體或目前的網路造成的，請晚點再試，或換一個網路")
