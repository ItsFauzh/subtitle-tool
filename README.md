# 你說啥？

**讓觀眾不用再問：你說啥？**

Windows 上的自動字幕產生器，做給台灣的 YouTuber 和剪輯師，特別適合台灣口音、中英夾雜的遊戲實況。

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/editor.png">
  <img src="docs/readme/demo.webp" width="100%" alt="把影片拖進來，自動變成繁體中文字幕。示範：影片拖進視窗，字幕一句一句出現，然後跟著影片播放">
</picture>

<p>
  <a href="https://github.com/ItsFauzh/subtitle-tool/releases/latest">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/readme/dl-dark.webp">
      <img src="docs/readme/dl-light.webp" height="48" alt="下載 Windows 版">
    </picture>
  </a>
  &nbsp;
  <a href="https://discord.gg/GPDdX3FaFK">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/readme/dc-dark.webp">
      <img src="docs/readme/dc-light.webp" height="48" alt="加入 Discord 群組">
    </picture>
  </a>
</p>

完全免費，不用註冊。如果你是花錢買到的，就是被騙了，請從[官方網站](https://whatusay.fauzh.com/)或這個 GitHub 頁面免費下載。

每個功能實際動起來的樣子，可以看[介紹網站](https://whatusay.fauzh.com/)。

- **影片不會上傳**：辨識、編輯、匯出都在你自己的電腦上執行
- **超精準識別**：除了名詞和專有名詞，幾乎都能識別正確。常用的名詞加進詞庫，會更準
- **知道一句話在哪裡結束**：會看整段話的意思來斷句，不是湊滿字數就硬切

## 怎麼用

1. **拖進影片**：把影片或錄音檔拖進視窗
2. **按「產生字幕」**：等它聽完，字幕會一句一句出現
3. **檢查和修改**：改錯字、拖曳字幕對時間、換顏色和字型
4. **按「匯出」**：選你要的格式

| 匯出格式 | 適合什麼時候用 |
|---|---|
| **SRT 字幕檔** | 匯入 Premiere 等剪輯軟體，或上傳到 YouTube，之後還能改字 |
| **透明背景字幕影片**（.mov） | 想保留字幕的顏色和樣式，直接疊在剪輯軟體的影片上面 |
| **燒進影片**（.mp4） | 直接做出一支已經有字幕的影片 |

## 產生字幕，每一步都看得到

<img src="docs/readme/gen.webp" width="100%" alt="產生字幕的視窗：顯示聽到影片的哪裡、剛聽到哪一句，還有大約還要多久">

- **進度**：會顯示聽到影片的哪裡、剛聽到哪一句，還有大約還要多久。做好會響一聲，並寫出一共花了多久、每一步各花多久。
- **兩種斷句方式**：「一口氣一句」把連著講的短句放在同一行，中間用空格隔開（哇 這棟房子好大）。「語助詞分開」讓句首的哇、欸、OK 自己一句。
- **我的詞庫**：先加入頻道名稱、人名、遊戲名詞，辨識會更準。改過的錯字也可以記住，下次自動修正。
- **麥塊詞彙優化**：內建約 2,000 個麥塊名詞，聽錯會自動換成正確的詞（甘草捆 → 乾草捆）。換過的句子會標出來，點一下就能改回去。不是麥塊影片可以關掉。
- **多人分開上字幕**：每個人的聲音是分開的音軌時，可以各自辨識，每個人有自己的字幕顏色。音軌的順序可以拖曳調整。
- **英文大寫**：全部大寫、每個字開頭大寫，或不改。
- **重複的話**：「這裡 這裡 這裡」可以照講的寫，也可以合成一條「這裡」。
- **簡體字幕**：打開「字幕轉成簡體字」，做好的字幕和 SRT 就是簡體。只換字，不換說法。

## 改字幕，也在同一個視窗裡

<img src="docs/editor.png" width="100%" alt="編輯畫面：左邊是影片預覽，右邊是字幕清單，下面是時間軸">

- **看著波形修改**：拖曳字幕、拉長或縮短、分割、合併，都可以復原。拖一個框可以一次選好幾句，用「剃刀」點一下就切開，按住 Ctrl 可以一起拉兩句的交界。
- **對齊剪接點**：用 Premiere 剪好、匯出的影片，畫面換掉的那一格，字幕也會一起換。影片裡沒有剪接紀錄的話，可以自己選這支影片的專案檔，Premiere（.prproj）和威力導演（.pds）都可以。以前做好的字幕，按「對齊剪接」也能對齊。
- **匯入 SRT**：已經有字幕檔的話，按「匯入字幕」或直接拖進視窗就能接著改。影片原本就有字幕時，會先問你要換掉，還是加進去一起用。
- **清理語助詞**：找出嗯、呃、欸，可以一次刪除。
- **自訂快捷鍵**：每個功能的按鍵都可以換成你習慣的，重複了會用紅色提醒。
- **我的專案**：自動儲存，下次打開從上次的地方繼續。

## 字幕長什麼樣，你決定

<img src="docs/readme/style.webp" width="100%" alt="字幕樣式：左邊是影片預覽，右邊有 8 種常見樣式、顏色、大小和彈跳動畫">

- **8 種常見樣式**：白字黑邊、半透明黑底、雙層外框、漸層字、發光等等，點一下就套用，另外還有內建推薦的樣式。
- **每個細節都能調**：顏色、漸層、兩層外框、立體、陰影、發光、底色條、字距，調好可以存成我的樣式。位置直接在影片上拖曳。
- **單獨改一句**：關掉「套用到全部字幕」，就只會改選到的那幾句，例如把一句放大。
- **匯入 Premiere 的文字樣式**：支援 .prtextstyle。
- **彈跳動畫**：「出現動畫」選「彈跳」，每句字幕出現時會彈一下。
- **字型**：自動列出電腦裡適合繁體中文的字型，另外有 11 種免費字型可以直接在軟體裡下載，包含像素風的俐方體 11 號。

## 聲音變成字幕，中間做了四件事

1. **聽寫**：先跳過沒有人講話的地方，再由語音辨識模型把聲音變成文字。你的詞庫會在這時候給模型參考，所以比較不會把專有名詞聽錯。開著「麥塊詞彙優化」時，聽起來像麥塊名詞的地方會再重聽一次，確認後才換成正確的詞。
2. **對時間**：辨識模型給的時間常常會差一點點。程式會重新比對實際的聲音，找出每個字真正開始和結束的時間，字幕才不會太早或太晚出現。
3. **斷句**：講話的人常常一口氣講完好幾句，只看停頓會切錯。所以程式會用另一個語言模型讀過整段話，判斷哪裡是一句話的結尾，再搭配停頓和每行字數，選出最適合的切法。它只能決定斷在哪裡，**不能增加、刪除或改掉任何一個字**。
4. **修字**：最後轉成台灣的繁體字，並套用你在詞庫設定的自動修正。選了簡體的話，這時候才換成簡體字。

| 聽到的 | 斷句之後 |
|---|---|
| 哈囉大家好今天要來蓋一棟新的房子先去森林砍一點木頭 | 哈囉大家好<br>今天要來蓋一棟新的房子<br>先去森林砍一點木頭 |

辨識不會百分之百正確，匯出前請自己看過一遍。

## 安裝

| 需要準備 | |
|---|---|
| 系統 | Windows 10 或 11 |
| 硬碟空間 | 大約 9 GB（程式 2.3 GB，模型 6.3 GB） |
| 顯示卡 | 建議有 NVIDIA 顯示卡，記憶體 8 GB 以上比較夠用。沒有也能用，但會慢很多 |

1. 到 [Releases](https://github.com/ItsFauzh/subtitle-tool/releases/latest) 下載 `SubtitleTool-Setup` 開頭的安裝檔（約 13 MB）。
2. 執行安裝檔，選擇安裝位置。不需要系統管理員權限，需要的元件會自動下載（約 2 GB），要等幾分鐘。
3. 從桌面或開始選單打開「你說啥」。

> 如果 Windows 跳出「已保護您的電腦」，是因為這個安裝檔沒有購買數位簽章。確認檔案是從這個頁面下載的，再按「其他資訊」→「仍要執行」。

第一次產生字幕時會下載模型（約 6.3 GB），所以會等比較久，畫面上會顯示下載了多少、大約還要多久。之後就不用再下載。

有新版本時，程式打開後會提示，按「立即更新」就好。

## 用起來怎麼樣？來群組聊聊

有問題、哪裡怪怪的、還想要什麼功能，都可以在 [Discord 群組](https://discord.gg/GPDdX3FaFK)直接說。

## 常見問題

<details>
<summary><b>我的影片會被傳到網路上嗎？</b></summary>

不會。辨識、斷句、匯出都在你的電腦上執行。程式只有在下載模型、元件、字型和檢查更新時才會連網路。

</details>

<details>
<summary><b>產生字幕要多久？</b></summary>

看你的顯示卡，越好的會越快。用 RTX 3060 Ti 測試，20 分鐘的影片大約 3 分 50 秒。

</details>

<details>
<summary><b>名字或專有名詞一直聽錯怎麼辦？</b></summary>

按右上角的「我的詞庫」，把正確的詞加進「常用詞彙」。固定會錯的字可以加到「自動修正」，例如「終界王 → 終界龍」。

</details>

<details>
<summary><b>字幕檔存在哪裡？</b></summary>

和影片放在同一個資料夾，檔名也一樣，副檔名是 `.srt`。如果那個資料夾不讓軟體存檔（例如被防毒軟體擋住），字幕會先存在軟體裡，下次打開同一支影片會自動出現，按「匯出」可以存到別的地方。

</details>

<details>
<summary><b>只有聲音檔，也可以產生字幕嗎？</b></summary>

可以，MP3、WAV、M4A 這些聲音檔直接拖進來就好。

</details>

<details>
<summary><b>錄音檔的字幕時間和影片對不上？</b></summary>

請用剪輯好之後匯出的聲音。剪輯前的原始錄音長度不同，時間就會對不上。

</details>

<details>
<summary><b>只能用在 Minecraft 影片嗎？</b></summary>

不是，只要是講中文的影片都可以用。不是麥塊影片的話，在「產生字幕」裡把「麥塊詞彙優化」關掉就好。

</details>

<details>
<summary><b>更新或解除安裝，我的資料會不見嗎？</b></summary>

不會。專案清單、詞庫和設定存在 `%APPDATA%\SubtitleTool`，更新和解除安裝都不會刪掉。

</details>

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
| `cutter.py` | 按「分割」時，聽聲音決定哪幾個字放前一句、哪幾個字放後一句 |
| `zh.py` | 把做好的字幕換成簡體字 |
| `lexicon.py`、`presets/` | 我的詞庫、內建詞彙 |
| `mcwords.py`、`minecraft/` | 麥塊詞彙優化 |
| `premiere.py` | 讓字幕對齊剪接點 |
| `prproj.py`、`pdproj.py` | 讀 Premiere 和威力導演的專案檔 |
| `prstyle.py` | 讀 Premiere 的文字樣式 |
| `download.py` | 下載模型時的進度 |
| `tracks.py` | 音軌 |
| `projects.py` | 我的專案 |
| `cleanup.py` | 刪除專案、清掉用不到的暫存 |
| `render.py` | 匯出有樣式的字幕影片 |
| `capfonts.py` | 下載免費字型 |
| `pcfonts.py` | 找出電腦裡適合繁體中文的字型 |
| `web/fontnames.json` | 免費字型的名稱預覽圖 |
| `srt_io.py` | 讀寫 SRT |
| `paths.py` | 程式和使用者資料的位置 |
| `updater.py` | 自動更新 |
| `winpos.py` | 記住視窗的大小和位置 |
| `appname.py` | 讓工作管理員顯示「你說啥？」，而不是 pythonw.exe |
| `installer/` | 安裝檔 |

</details>

## 授權

原始碼公開，可以免費使用、修改和分享，但**禁止販售**。完整條文在 [LICENSE](LICENSE)（MIT 加上 Commons Clause）。

- **可以**：用在有營利的影片、幫客戶上字幕或剪輯、自己改程式、免費分享給別人（要附上授權條文）
- **不可以**：把這個軟體或修改過的版本拿去賣，或是向別人收費來使用它的功能

1.4.2 和更早的版本當初用 MIT 授權發布，仍然照 MIT 授權。

語音模型、語言模型、字型和其他套件各有自己的授權，請參考它們的頁面。
