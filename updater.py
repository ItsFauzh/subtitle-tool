"""安裝版的自動更新：從 GitHub 下載最新的程式檔，換掉舊的。

installed.json（安裝程式寫的）記著：從哪個儲存庫、哪個分支更新，以及目前是哪個版本（commit）。
私人儲存庫要有權限才能下載，所以會透過這台電腦上已經登入的 GitHub CLI（gh）；
沒有 gh 的話就直接連 GitHub（只有公開的儲存庫可以）。
使用者資料放在別的資料夾（見 paths.py），更新不會動到。
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import net
from appname import FILE_NAME, NAME, OLD_NAME
from paths import APP_DIR, INSTALL_INFO

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
OFFLINE = "連不上 GitHub，請檢查網路後再試一次"
KEEP = {"installed.json"}                        # 更新時不能覆蓋的檔案
KEEP_DIRS = {"runtime", "python", "tools", ".git"}  # 安裝程式放的執行環境
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                 r"\{5B1C7E2A-8D4F-4C1B-9A3E-2F6D8B0C4E71}_is1")  # 和 setup.iss 的 AppId 一樣


def info():
    try:
        return json.loads(INSTALL_INFO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save_info(d):
    tmp = INSTALL_INFO.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, INSTALL_INFO)


def just_updated():
    """剛更新完第一次開啟：回傳 True 一次（介面會顯示「已更新」）。"""
    d = info()
    if d and d.pop("just_updated", False):
        _save_info(d)
        return True
    return False


def _shell_folder(number):
    import ctypes
    path = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, number, None, 0, path)
    return Path(path.value) if path.value else None


def use_new_name():
    """
    軟體改過名字，但捷徑是安裝時建立的，更新不會換：把桌面和開始功能表的捷徑、
    Windows「已安裝的應用程式」裡的名稱改成現在的。已經改過、或使用者自己取的名字就不動。
    """
    if not info():
        return
    try:
        import ctypes
        import winreg
        notify = ctypes.windll.shell32.SHChangeNotify
        notify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p]
        for number in (0x02, 0x10):  # 開始功能表的「程式集」、桌面
            folder = _shell_folder(number)
            if not folder:
                continue
            old, new = folder / f"{OLD_NAME}.lnk", folder / f"{FILE_NAME}.lnk"
            try:
                # 只改安裝程式建立的那一個（裡面有這個軟體的代號）
                if old.is_file() and not new.exists() and "SubtitleTool.App".encode("utf-16-le") in old.read_bytes():
                    old.rename(new)
                    notify(0x1, 0x1005, str(old), str(new))  # 告訴 Windows 這個捷徑改名了
            except OSError:
                pass  # 下次開啟再試
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            if winreg.QueryValueEx(key, "DisplayName")[0] == OLD_NAME:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, NAME)
    except Exception:  # noqa: BLE001
        pass  # 只是名稱，失敗也不影響使用


def refresh_icon():
    """更新後圖示可能換了，但 Windows 會一直用記住的舊圖：請它重新讀一次（工作列、開始功能表）。"""
    try:
        import ctypes
        notify = ctypes.windll.shell32.SHChangeNotify
        notify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p]
        link = _shell_folder(0x02) / f"{FILE_NAME}.lnk"
        if link.is_file():
            os.utime(link)
            notify(0x2000, 0x1005, str(link), None)  # 這個捷徑有變
        notify(0x08000000, 0x1000, None, None)  # 圖示重新讀取
    except Exception:
        pass  # 只是圖示，失敗也不影響使用


def _gh():
    for p in (shutil.which("gh"), r"C:\Program Files\GitHub CLI\gh.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\GitHub CLI\gh.exe")):
        if p and Path(p).is_file():
            return p
    return None


def _get(path):
    """呼叫 GitHub API（path 像 repos/擁有者/名稱/commits/main），回傳內容（bytes）。"""
    gh = _gh()
    if gh:
        proc = subprocess.run([gh, "api", path], capture_output=True, timeout=300, creationflags=NO_WINDOW)
        if proc.returncode == 0:
            return proc.stdout
        err = proc.stderr.decode("utf-8", "replace").strip()
        if not re.search("auth|401|x509|certificate|tls|rate limit", err, re.I):  # 沒登入、憑證有問題、問太多次：改用下面的方法
            if re.search("error connecting|dial tcp|no such host|timeout", err, re.I):
                raise RuntimeError(OFFLINE)
            raise RuntimeError(err.splitlines()[-1] if err else "GitHub 回應錯誤")
    req = urllib.request.Request("https://api.github.com/" + path,
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "subtitle-tool"})
    try:
        with net.urlopen(req, timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError("沒有權限讀取更新（私人儲存庫需要先登入 GitHub CLI：gh auth login）") from None
        if e.code in (403, 429):
            raise RuntimeError("剛剛檢查太多次了，GitHub 要你等一下，大約一小時後再試") from None
        raise
    except OSError as e:  # 沒有網路、連線逾時
        raise RuntimeError(OFFLINE) from e


def check():
    d = info()
    if not d:
        return {"installed": False}
    c = json.loads(_get(f"repos/{d['repo']}/commits/{d.get('branch', 'main')}"))
    latest = c["sha"]
    return {"installed": True, "current": d.get("sha", "")[:7], "latest": latest[:7], "latest_full": latest,
            "available": latest != d.get("sha"),
            "message": c["commit"]["message"].splitlines()[0], "date": c["commit"]["committer"]["date"]}


class Updater:
    def __init__(self):
        self.thread = None
        self.status, self.message = "idle", ""

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, sha):
        if self.running():
            return
        self.status, self.message = "running", "正在下載新版本…"
        self.thread = threading.Thread(target=self._run, args=(sha,), daemon=True)
        self.thread.start()

    def _run(self, sha):
        try:
            d = info()
            data = _get(f"repos/{d['repo']}/zipball/{sha}")
            self.message = "正在安裝新版本…"
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if not n.endswith("/")]
                root = names[0].split("/", 1)[0] + "/"
                files = {}
                for n in names:
                    rel = n[len(root):]
                    parts = Path(rel).parts
                    if not rel or ".." in parts or Path(rel).is_absolute():
                        continue
                    if rel in KEEP or parts[0] in KEEP_DIRS:
                        continue
                    files[rel] = z.read(n)
            if "app.py" not in files:
                raise RuntimeError("下載的檔案不完整")
            replace_files(files, before=self._components)
            # 新版已經沒有的舊檔案刪掉
            for rel in set(d.get("files", [])) - set(files):
                p = APP_DIR / rel
                if p.is_file():
                    p.unlink()
            d.update({"sha": sha, "files": sorted(files), "just_updated": True})
            _save_info(d)
            self.status, self.message = "done", "更新完成"
        except Exception as e:  # noqa: BLE001
            self.status, self.message = "error", str(e)


    def _components(self, requirements):
        """新版要用的元件不一樣的話先裝好。這時候程式還沒換，裝不起來也照樣能用舊版。"""
        old = APP_DIR / "requirements.txt"
        if requirements.read_bytes() != (old.read_bytes() if old.is_file() else b""):
            self.message = "正在更新元件（可能要幾分鐘）…"
            install_requirements(requirements)
            self.message = "正在安裝新版本…"


def replace_files(files, before=lambda requirements: None):
    """
    換掉程式檔。files：{檔名: 內容}。先全部寫成暫存檔，都成功了才換上去；
    換到一半失敗（例如檔案被防毒軟體鎖住）就全部換回舊的，不會新舊混在一起打不開。before(新的 requirements.txt)：換之前先做的事。
    """
    staged, done = [], []
    try:
        for rel, content in files.items():
            dst = APP_DIR / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".new")
            staged.append((tmp, dst))
            tmp.write_bytes(content)
        if "requirements.txt" in files:
            before(APP_DIR / "requirements.txt.new")
        for tmp, dst in staged:
            old = dst.read_bytes() if dst.is_file() else None
            for left in (3, 2, 1, 0):
                try:
                    os.replace(tmp, dst)
                    break
                except PermissionError:
                    if not left:
                        raise
                    time.sleep(0.3)
            done.append((dst, old))
    except Exception:
        for dst, old in reversed(done):
            try:
                dst.unlink() if old is None else dst.write_bytes(old)
            except OSError:
                pass
        raise
    finally:
        for tmp, _ in staged:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def install_requirements(file):
    uv = APP_DIR / "tools" / "uv.exe"
    py = APP_DIR / "runtime" / "Scripts" / "python.exe"
    if uv.is_file() and py.is_file():
        cmd = [str(uv), "pip", "install", "-r", str(file), "--python", str(py)]
    else:
        cmd = [sys.executable.replace("pythonw.exe", "python.exe"), "-m", "pip", "install", "-r", str(file)]
    proc = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError("更新元件失敗：" + proc.stderr.decode("utf-8", "replace")[-300:])


def restart():
    """開一個新的視窗（會先等目前這個關掉），然後結束目前的程式。"""
    exe = sys.executable
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen([exe, str(APP_DIR / "app.py"), "--after-update", str(os.getpid())],
                     creationflags=flags, close_fds=True, cwd=str(APP_DIR))
