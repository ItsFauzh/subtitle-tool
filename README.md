# 字幕產生器

把影片或音訊自動轉成**繁體中文 SRT 字幕**的桌面程式，針對台灣國語、中英夾雜的遊戲實況（特別是 Minecraft）調整過。辨識、編輯、上樣式、匯出都在同一個視窗裡完成，全部在自己的電腦上執行，不用上傳影片。

## 功能

- **語音辨識**：預設使用 [Breeze ASR 25](https://huggingface.co/SoybeanMilk/faster-whisper-Breeze-ASR-25)（台灣國語、中英夾雜效果好），也可以切換 Whisper large-v3 / medium / small。有 NVIDIA 顯示卡會自動用 GPU 加速。
- **自然的斷句**：用 jieba 斷詞，依照停頓、標點和語氣詞切行，不會把一個詞切成兩半。
- **我的詞庫**：
  - 常用詞彙（頻道名稱、人名…）會提示給辨識模型
  - 自動修正（例如「終界王 → 終界龍」），數量不限
  - 在編輯器裡改錯字時，程式會問要不要記住這個修正
  - 內建 70 個 Minecraft 詞彙
- **字幕編輯器**：波形時間軸、影片預覽、拖曳調整時間、分割／合併、搜尋取代、標出語助詞、復原／重做、自動儲存。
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

1. 下載這個專案（Code → Download ZIP，或 `git clone`）
2. 雙擊 **`install.bat`**，等它裝好
3. 雙擊 **`start.bat`** 開啟字幕產生器
4. 把影片拖進視窗 → 按「產生字幕」→ 編輯 →「匯出」

第一次產生字幕時會自動下載辨識模型（約 3 GB）。

想要桌面捷徑：在 `start.bat` 上按右鍵 →「傳送到」→「桌面（建立捷徑）」，再到捷徑的「內容」→「變更圖示」選 `icon.ico`。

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
| `segmenter.py` | 斷句 |
| `lexicon.py`、`presets/` | 我的詞庫、內建詞彙 |
| `projects.py` | 我的專案 |
| `render.py` | 輸出有樣式的字幕影片 |
| `srt_io.py` | 讀寫 SRT |

自己的資料（`projects.json` 專案清單、`lexicon.json` 詞庫、`.webdata/` 介面設定、`.cache/` 波形與縮圖）只存在自己的電腦，不會上傳到 GitHub。

## 授權

程式碼採用 [MIT 授權](LICENSE)。辨識模型、字型和其他套件各自有自己的授權，請參考它們的網頁。
