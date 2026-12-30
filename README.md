# 字幕產生器

把影片或音訊自動轉成**繁體中文 SRT 字幕**的桌面程式，針對台灣國語、中英夾雜的遊戲實況（特別是 Minecraft）調整過。辨識、編輯、上樣式、匯出都在同一個視窗裡完成，全部在自己的電腦上執行，不用上傳影片。

## 功能

- **語音辨識**：預設使用 [Breeze ASR 25](https://huggingface.co/SoybeanMilk/faster-whisper-Breeze-ASR-25)（台灣國語、中英夾雜效果好），也可以切換 Whisper large-v3 / medium / small。有 NVIDIA 顯示卡會自動用 GPU 加速。
- **智慧斷句**：辨識完再用兩個本機模型決定斷在哪裡，只選位置、不會改字。[Qwen3-ForcedAligner](https://huggingface.co/flache/Qwen3-ForcedAligner-0.6B-ONNX-INT8) 對準每個字的時間，[Qwen3.5 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF)（用 [llama.cpp](https://github.com/ggml-org/llama.cpp) 執行）判斷哪裡是一句話的結尾。不能用的時候會自動改用規則斷句（jieba 斷詞、停頓、語氣詞）。
- **我的詞庫**：
  - 常用詞彙（頻道名稱、人名…）會提示給辨識模型
  - 自動修正（例如「終界王 → 終界龍」），數量不限
  - 在編輯器裡改錯字時，程式會問要不要記住這個修正
  - 內建 70 個 Minecraft 詞彙
- **字幕編輯器**：波形時間軸、影片預覽、拖曳字幕移動位置和調整長度（可以開關自動吸附）、分割／合併、搜尋取代、標出語助詞、復原／重做、自動儲存。
- **我的專案**：開過的影片會記下來，下次直接從首頁繼續，不用重新載入。
- **字幕樣式**：白字 + 彩色外框 + 立體陰影，可以選顏色、字型、大小、邊框粗細；直接在影片上拖曳字幕改位置、拖右下角改大小。
- **匯出**：
  - SRT 字幕檔
  - 透明背景字幕影片（.mov，QuickTime Animation），放在剪輯軟體的影片上面一軌
  - 直接燒進影片（.mp4，有 NVIDIA 顯示卡會用 NVENC 加速）

## 系統需求

- Windows 10 / 11
- Python 3.12、ffmpeg（`install.bat` 會自動用 winget 安裝）
- 建議有 NVIDIA 顯示卡（沒有也能用，只是辨識比較慢）
- 字幕樣式預設字型是[源泉圓體](https://github.com/ButTaiwan/gensen-font)，沒有安裝會改用微軟正黑體

## 安裝與使用

### 用安裝檔（建議）

1. 到 [Releases](https://github.com/ItsFauzh/subtitle-tool/releases) 下載最新的安裝檔，執行它（約 13 MB，不需要系統管理員權限）
2. 選安裝位置和辨識模型的位置（模型約 3 GB，可以放在空間比較大的磁碟）
3. 安裝時會自動下載 Python 和辨識元件（約 2 GB，需要幾分鐘）
4. 從桌面或開始選單開啟「字幕產生器」
5. 把影片拖進視窗 → 按「產生字幕」→ 編輯 →「匯出」

第一次產生字幕時會自動下載辨識模型（約 3 GB）和智慧斷句的模型（約 3.7 GB）。

**自動更新**：每次開啟時會檢查 GitHub 上有沒有新版本，有的話會跳出「立即更新」，按一下就好（只下載改過的程式檔，幾 MB）。也可以按最上面的「檢查更新」手動檢查。私人儲存庫需要電腦上已經登入 GitHub CLI（`gh auth login`）。

資料存在 `%APPDATA%\SubtitleTool`，更新或解除安裝都不會刪掉。

建安裝檔：`powershell -ExecutionPolicy Bypass -File installer\build.ps1`（需要 [Inno Setup 6](https://jrsoftware.org/isinfo.php)），產出在 `dist\`。

### 調整版面

字幕清單、預覽畫面、時間軸的交界處都可以拖曳調整大小，點兩下恢復預設。

### 音軌

- 影片裡有幾條聲軌，時間軸就顯示幾條，播放時全部聽得到
- 把聲音檔拖進視窗（或按「＋ 加入音軌」）就會多一條音軌，可以左右拖曳對齊
- 每條音軌左邊可以勾選要不要辨識，還有靜音（M）、獨奏（S）、隱藏；點名字可以改名稱和顏色
- 每條音軌分開辨識。只重新辨識其中一條時，其他音軌的字幕會保留
- 匯出 SRT 可以合成一個，也可以每個人各一個；燒進影片時會把聽得到的音軌混在一起

音訊檔要從**剪輯好的時間軸**匯出，直接用剪輯前的原始錄音時間會對不上。

### 從原始碼執行

1. 下載這個專案（Code → Download ZIP，或 `git clone`）
2. 雙擊 **`install.bat`**，等它裝好
3. 雙擊 **`start.bat`** 開啟字幕產生器

### 指令版

```
.venv\Scripts\python make_srt.py 影片.mp4
.venv\Scripts\python make_srt.py 影片.mp4 --model large-v3 --max-chars 12 --vocab "麥塊、終界龍"
```

## 檔案說明

| 檔案 | 用途 |
|---|---|
| `app.py` | 主程式：本機伺服器 + 桌面視窗 |
| `web/index.html` | 整個操作介面 |
| `make_srt.py` | 語音辨識引擎（也可以單獨用指令執行） |
| `smart_break.py` | 智慧斷句（刪掉這個檔案就會變回規則斷句） |
| `segmenter.py` | 斷句 |
| `lexicon.py`、`presets/` | 我的詞庫、內建詞彙 |
| `projects.py` | 我的專案 |
| `render.py` | 輸出有樣式的字幕影片 |
| `srt_io.py` | 讀寫 SRT |
| `aligner.py` | 用實際的聲音校正每個字的時間，字幕才不會太早或太晚切 |
| `tracks.py` | 音軌：列出、播放、判斷有沒有人講話、解成辨識用的聲音 |
| `paths.py` | 程式檔和使用者資料的位置 |
| `updater.py` | 安裝版的自動更新 |
| `installer/` | 安裝檔：啟動程式、安裝設定、下載元件的腳本 |

自己的資料（`projects.json` 專案清單、`lexicon.json` 詞庫、`.webdata/` 介面設定、`.cache/` 波形與縮圖）只存在自己的電腦，不會上傳到 GitHub。

## 授權

程式碼採用 [MIT 授權](LICENSE)。辨識模型、字型和其他套件各自有自己的授權，請參考它們的網頁。
