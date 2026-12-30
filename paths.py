"""程式檔和使用者資料放在哪裡。

- 程式檔（APP_DIR）：這個資料夾。安裝版更新時會被新版覆蓋。
- 使用者資料（DATA_DIR）：專案清單、詞庫、介面設定、波形快取。
  安裝版放在 %APPDATA%\\SubtitleTool，更新、解除安裝都不會動到；
  直接從原始碼資料夾執行時，就放在原始碼資料夾裡（和以前一樣）。
"""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
INSTALL_INFO = APP_DIR / "installed.json"  # 只有安裝版才有這個檔案（安裝程式寫入）


def _data_dir():
    env = os.environ.get("SUBTITLE_TOOL_DATA")
    if env:
        return Path(env)
    if INSTALL_INFO.is_file():
        return Path(os.environ.get("APPDATA") or Path.home()) / "SubtitleTool"
    return APP_DIR


DATA_DIR = _data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _model_dir():
    """辨識模型（約 6.3 GB）放哪裡：安裝時選的資料夾；沒選就用 Hugging Face 預設的位置。"""
    env = os.environ.get("SUBTITLE_TOOL_MODELS")
    if env:
        return env
    try:
        import json
        d = json.loads(INSTALL_INFO.read_text(encoding="utf-8")).get("model_dir")
        return d or None
    except (OSError, ValueError):
        return None


MODEL_DIR = _model_dir()
