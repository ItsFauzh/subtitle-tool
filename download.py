"""下載模型時的進度：下載了多少、大約還要多久、是不是卡住了。

第一次使用要下載大約 6.3 GB，沒有進度的話看起來像當掉。
真正的下載由 huggingface_hub 執行，它會把進度交給 Meter.bar() 做的類別（取代它原本印在黑色視窗的進度條）。
"""
import threading
import time
from collections import deque
from contextlib import contextmanager

GB = 1024 ** 3  # 和 Windows 顯示的大小一樣
RECENT = 30      # 用最近幾秒的速度，估計剩下的時間
SMALL = 50_000_000  # 比這個小的（設定檔之類的）一下就好，不顯示大小
STALLED = 60     # 幾秒完全沒有收到東西，就提醒檢查網路


def _remaining(seconds):
    minutes = round(seconds / 60)
    if minutes < 1:
        return "剩不到 1 分鐘"
    if minutes < 60:
        return f"大約還要 {minutes} 分鐘"
    hours, minutes = divmod(minutes, 60)
    return f"大約還要 {hours} 小時" + (f" {minutes} 分鐘" if minutes else "")


@contextmanager
def stoppable(stop):
    """這段時間裡按了停止（stop 是 threading.Event），就中斷正在進行的下載。"""
    done = threading.Event()

    def watch():
        while not done.wait(0.2):
            if stop.is_set():  # 可能剛好還沒真的開始下載，所以一直試到結束為止
                try:
                    from huggingface_hub.utils._xet import abort_xet_session
                    abort_xet_session()
                except Exception:  # noqa: BLE001  這個版本沒有這個功能：收到下一批資料時，Meter 會中斷它
                    pass

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()


class Meter:
    """
    一段下載的進度，可以包含好幾個檔案。total：全部有多大，不知道就填 0（開始下載後才會知道）。
    should_stop()：使用者按了停止。是的話，下一次回報進度時丟出 InterruptedError，下載就會中斷。
    """

    def __init__(self, label, total=0, clock=time.monotonic, should_stop=lambda: False):
        self.label, self.total, self.clock, self.should_stop = label, total, clock, should_stop
        self.lock = threading.Lock()
        self.finished = self.current = 0  # 前面的檔案、目前這個檔案，各下載了多少
        self.moved = clock()              # 上次收到東西是什麼時候
        self.marks = deque([(self.moved, 0)])

    def _set(self, current, size):
        with self.lock:
            now = self.clock()
            if current != self.current:
                self.moved = now
            self.current = current
            self.total = max(self.total, self.finished + size)
            if now - self.marks[-1][0] >= 0.5:
                self.marks.append((now, self.finished + current))
                while now - self.marks[0][0] > RECENT and len(self.marks) > 2:
                    self.marks.popleft()

    def bar(self):
        """給下載工具用的進度條類別。每個檔案會建立一個。"""
        meter = self

        class Bar:
            def __init__(self, *args, total=None, initial=0, **kwargs):
                self.total, self.n, self.received = total or 0, initial or 0, 0
                with meter.lock:
                    meter.finished += meter.current
                    meter.current = 0
                self._tell()

            def _tell(self):
                if meter.should_stop():
                    raise InterruptedError("已停止下載")
                # 收到的會先放在記憶體，過一下才寫進檔案；看比較多的那個，網路慢的時候才不會好像沒在動
                done = max(self.n, self.received)
                meter._set(min(done, self.total) if self.total else done, self.total)

            def update(self, n=1):
                self.n += n
                self._tell()

            def update_transfer(self, n):
                self.received += n
                self._tell()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def __getattr__(self, name):  # 其他和顯示有關的功能都用不到
                if name.startswith("__"):
                    raise AttributeError(name)
                return lambda *args, **kwargs: None

        return Bar

    def share(self):
        """下載了幾成（0～1）；還不知道總共多大（或很小）的話是 None。"""
        with self.lock:
            return min(1.0, (self.finished + self.current) / self.total) if self.total > SMALL else None

    def text(self):
        """「正在下載 Breeze：1.2／2.9 GB（41%），大約還要 6 分鐘」"""
        with self.lock:
            now, done = self.clock(), self.finished + self.current
            since, before = self.marks[0]
            speed = (done - before) / (now - since) if now - since >= 5 else 0
            total, stalled = self.total, now - self.moved >= STALLED
        name = f" {self.label}" if self.label[:1].isascii() else self.label  # 英文名稱前面空一格
        if total and done >= total:
            tail = ""  # 都收到了，正在寫進硬碟
        elif stalled:
            tail = "，沒有進度，請檢查網路"
        elif speed > 0 and total:
            tail = "，" + _remaining((total - done) / speed)
        else:
            tail = ""
        if total <= SMALL:
            return f"正在準備下載{name}{tail or '…'}"
        share = "" if stalled and done < total else f"（{min(99 if done < total else 100, int(done / total * 100))}%）"
        return f"正在下載{name}：{done / GB:.1f}／{total / GB:.1f} GB{share}{tail}"
