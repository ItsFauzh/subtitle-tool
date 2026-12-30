# 字幕產生器

**把影片拖進來，自動變成繁體中文字幕。**

這是一個 Windows 桌面程式，會聽影片裡的人在講什麼，打成字幕、對好時間，再讓你在同一個視窗裡修改和匯出。它是為台灣的 YouTuber 和剪輯師做的，特別適合台灣口音、中英夾雜的遊戲實況。

- **免費、不用註冊帳號**
- **影片不會上傳**：全部在自己的電腦上處理
- **聽得懂台灣國語**：使用聯發科針對台灣口音訓練的語音模型
- **會判斷一句話在哪裡結束**，不是湊滿字數就硬切

**[介紹網站](https://itsfauzh.github.io/subtitle-tool/)**｜**[下載](https://github.com/ItsFauzh/subtitle-tool/releases/latest)**

![字幕產生器的編輯畫面：左邊是字幕清單，右邊是影片預覽，下面是時間軸](docs/editor.png)

<sub>編輯畫面（圖中是示範用的影片和字幕）</sub>

## 怎麼用

1. **拖進影片**：把影片或錄音檔拖進視窗。
2. **按「產生字幕」**：等它聽完，字幕會一句一句出現。
3. **檢查和修改**：改錯字、拖曳字幕對時間、換顏色和字型。
4. **按「匯出」**：選你要的格式。

| 匯出格式 | 適合什麼時候用 |
|---|---|
| **SRT 字幕檔** | 匯入 Premiere 等剪輯軟體，或上傳到 YouTube，之後還能改字 |
| **透明背景字幕影片**（.mov） | 想保留字幕的顏色和樣式，直接疊在剪輯軟體的影片上面 |
| **燒進影片**（.mp4） | 直接做出一支已經有字幕的影片 |

## 可以做到什麼

- **多人分開上字幕**：每個人的聲音是分開的音軌時，可以各自辨識，每個人有自己的字幕顏色。
- **我的詞庫**：先加入頻道名稱、人名、遊戲名詞，辨識會更準。改過的錯字也可以記住，下次自動修正。內建約 70 個 Minecraft 詞彙。
- **時間軸編輯**：看著波形拖曳字幕、拉長或縮短、分割、合併，都可以復原。
- **字幕樣式**：顏色、字型、大小、邊框粗細都能調，也可以直接在影片上拖曳字幕的位置。
- **清理語助詞**：找出「嗯、呃、欸」，可以一次刪除。
- **我的專案**：自動儲存，下次打開從上次的地方繼續。

## 運作原理

```mermaid
flowchart LR
    A["影片的聲音"] --> B["① 聽寫<br>聲音變成文字"]
    B --> C["② 對時間<br>每個字是幾秒講的"]
    C --> D["③ 斷句<br>切成一句一句"]
    D --> E["④ 修字<br>轉繁體、套用詞庫"]
    E --> F["你檢查、修改<br>然後匯出"]
```

**① 聽寫。** 先跳過沒有人講話的地方，再由語音辨識模型把聲音變成文字。你的詞庫會在這時候給模型參考，所以比較不會把專有名詞聽錯。

**② 對時間。** 辨識模型給的時間常常會差一點點。程式會重新比對實際的聲音，找出每個字真正開始和結束的時間，字幕才不會太早或太晚出現。

**③ 斷句。** 講話的人常常一口氣講完好幾句，只看停頓會切錯。所以程式會用另一個語言模型讀過整段話，判斷哪裡是一句話的結尾，再搭配停頓和每行字數，選出最適合的切法。例如：

> 哈囉大家好今天要來蓋一棟新的房子先去森林砍一點木頭
>
> ↓
>
> 哈囉大家好<br>
> 今天要來蓋一棟新的房子<br>
> 先去森林砍一點木頭

這個語言模型只能決定「斷在哪裡」。程式限制它只能在字和字之間加標點，**不能增加、刪除或改掉任何一個字**。

**④ 修字。** 最後轉成台灣的繁體字，並套用你在詞庫設定的自動修正。

辨識不會百分之百正確，匯出前請自己看過一遍。

## 安裝

**需要準備**

- Windows 10 或 11
- 大約 9 GB 的硬碟空間（程式 2.3 GB，模型 6.3 GB）
- 建議有 NVIDIA 顯示卡，記憶體 8 GB 以上比較夠用。沒有也能用，但會慢很多

**步驟**

1. 到 [Releases](https://github.com/ItsFauzh/subtitle-tool/releases/latest) 下載 `SubtitleTool-Setup` 開頭的安裝檔（約 13 MB）。
2. 執行安裝檔，選擇安裝位置。不需要系統管理員權限，需要的元件會自動下載（約 2 GB），要等幾分鐘。
3. 從桌面或開始選單打開「字幕產生器」。

如果 Windows 跳出「已保護您的電腦」，是因為這個安裝檔沒有購買數位簽章。確認檔案是從這個頁面下載的，再按「其他資訊」→「仍要執行」。

第一次產生字幕時會下載模型（約 6.3 GB），所以會等比較久，之後就不用再下載。

有新版本時，程式打開後會提示，按「立即更新」就好。

## 常見問題

**我的影片會被傳到網路上嗎？**<br>
不會。辨識、斷句、匯出都在你的電腦上執行。程式只有在下載模型、元件和檢查更新時才會連網路。

**產生字幕要多久？**<br>
看你的顯示卡。開發時用一張 NVIDIA 顯示卡測試，5 分鐘的影片大約花了 74 秒。

**名字或專有名詞一直聽錯怎麼辦？**<br>
按右上角的「我的詞庫」，把正確的詞加進「常用詞彙」。固定會錯的字可以加到「自動修正」，例如「終界王 → 終界龍」。

**字幕檔存在哪裡？**<br>
和影片放在同一個資料夾，檔名也一樣，副檔名是 `.srt`。

**錄音檔的字幕時間和影片對不上？**<br>
請用剪輯好之後匯出的聲音。剪輯前的原始錄音長度不同，時間就會對不上。

**只能用在 Minecraft 影片嗎？**<br>
不是，只要是講中文的影片都可以用，Minecraft 只是有內建詞彙。

**更新或解除安裝，我的資料會不見嗎？**<br>
不會。專案清單、詞庫和設定存在 `%APPDATA%\SubtitleTool`，更新和解除安裝都不會刪掉。

## 給開發者

<details>
<summary><b>使用的技術</b></summary>

| 步驟 | 使用的工具 |
|---|---|
| 語音辨識 | [Breeze ASR 25](https://huggingface.co/SoybeanMilk/faster-whisper-Breeze-ASR-25)，用 [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 執行；也可以改用 Whisper large-v3、medium、small |
| 對時間 | [Qwen3-ForcedAligner](https://huggingface.co/flache/Qwen3-ForcedAligner-0.6B-ONNX-INT8)（在 CPU 執行），加上語音活動偵測校正 |
| 判斷句尾 | [Qwen3.5 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF)，用 [llama.cpp](https://github.com/ggml-org/llama.cpp) 的 Vulkan 版執行，並用文法規則限制輸出 |
| 選擇斷點 | [jieba](https://github.com/fxsjy/jieba) 斷詞，加上動態規劃 |
| 繁體轉換 | [OpenCC](https://github.com/BYVoid/OpenCC) |
| 匯出影片 | [FFmpeg](https://ffmpeg.org/)，有 NVIDIA 顯示卡時用 NVENC 加速 |
| 視窗和介面 | [pywebview](https://pywebview.flowrl.com/)，介面是一個 HTML 檔 |

辨識時會先顯示用規則切出來的字幕，智慧斷句完成後再整批換掉。如果智慧斷句沒辦法執行，就保留規則斷句的結果。

</details>

<details>
<summary><b>從原始碼執行</b></summary>

1. 下載這個專案（Code → Download ZIP，或 `git clone`）。
2. 執行 `install.bat`，會用 winget 安裝 Python 3.12 和 ffmpeg，再安裝其他元件。
3. 執行 `start.bat` 開啟程式。

也可以只用指令產生字幕：

```
.venv\Scripts\python make_srt.py 影片.mp4
.venv\Scripts\python make_srt.py 影片.mp4 --model large-v3 --max-chars 12 --vocab "麥塊、終界龍"
```

建立安裝檔需要 [Inno Setup 6](https://jrsoftware.org/isinfo.php)，完成後會在 `dist\`：

```
powershell -ExecutionPolicy Bypass -File installer\build.ps1
```

</details>

<details>
<summary><b>檔案說明</b></summary>

| 檔案 | 用途 |
|---|---|
| `app.py` | 主程式：本機伺服器和桌面視窗 |
| `web/index.html` | 整個操作介面 |
| `make_srt.py` | 語音辨識，也可以單獨用指令執行 |
| `aligner.py` | 用實際的聲音校正每個字的時間 |
| `smart_break.py` | 智慧斷句（刪掉這個檔案就會只用規則斷句） |
| `segmenter.py` | 規則斷句，以及選出最後的斷點 |
| `lexicon.py`、`presets/` | 我的詞庫、內建詞彙 |
| `tracks.py` | 音軌 |
| `projects.py` | 我的專案 |
| `render.py` | 匯出有樣式的字幕影片 |
| `srt_io.py` | 讀寫 SRT |
| `paths.py` | 程式和使用者資料的位置 |
| `updater.py` | 自動更新 |
| `installer/` | 安裝檔 |

</details>

## 授權

程式碼採用 [MIT 授權](LICENSE)，可以自由使用和修改。語音模型、語言模型、字型和其他套件各有自己的授權，請參考它們的頁面。
