# WhisperAttack-AMD

[nikoelt/WhisperAttack](https://github.com/nikoelt/WhisperAttack) 的 AMD GPU 版本（在 RX 9070 XT 上測試）。
介面、VoiceAttack 外掛、`word_mappings.txt`、`fuzzy_words.txt`、socket 協定（7798 / 7799）沿用原版 v1.2.3，只把推論引擎從
faster-whisper（CTranslate2，只支援 CUDA）換成 **whisper.cpp 的 Vulkan 後端**。

## 為什麼選 Vulkan，不選 ROCm

| | Vulkan (whisper.cpp) | ROCm (PyTorch + transformers) |
|---|---|---|
| 需要安裝 | 只要 Adrenalin 驅動（已內建 Vulkan） | ROCm 10.x 的 PyTorch wheel（數 GB）、Windows 11 25H2、對應驅動版本 |
| 常駐 VRAM（small.en） | 約 0.7 GB | 數 GB（PyTorch + CUDA-like runtime） |
| 與 DCS 同時執行 | 輕量，適合 | 較重，VR 下容易搶資源 |
| 跨廠牌 | AMD / NVIDIA / Intel 都可 | 僅 AMD |
| 風險 | 低 | Windows 版 ROCm 仍有版本相依問題 |

faster-whisper / CTranslate2 兩個都不支援，所以無法只換 `device=`。

## 實測（RX 9070 XT，small.en，約 5 秒語音）

| 後端 | 時間 |
|---|---|
| CPU（whisper.cpp） | 2.3 秒 |
| **Vulkan（RX 9070 XT）** | **約 0.37 秒** |

## 安裝

```powershell
powershell -ExecutionPolicy Bypass -File tools\setup.ps1
```

腳本會建立 `.venv`（Python 3.12 即可，不再需要 PyTorch / 3.11）、安裝套件，並下載 whisper.cpp 的 Vulkan 版到 `vulkan\`（會核對 SHA256）。
模型第一次啟動時自動從 Hugging Face 下載到 `%LOCALAPPDATA%\WhisperAttack\models`。

啟動：雙擊 `WhisperAttack-AMD.bat`（或 `.venv\Scripts\python.exe whisper_attack.py`）。
視窗會顯示 `running on Vulkan (AMD Radeon RX 9070 XT ...)`；若顯示 `running on the CPU` 表示 Vulkan 沒成功，看
`%LOCALAPPDATA%\WhisperAttack\whisper-server.log`。

**注意：** 原版 `WhisperAttack.exe` 與本版共用 `%LOCALAPPDATA%\WhisperAttack`、port 7798 與單一實例鎖，請先關閉原版再啟動。

## VoiceAttack 外掛

本 repo 內附外掛原始碼（`VoiceAttackPlugin\WhisperAttack`，來自上游 v1.2.3，未修改）。
Server 與外掛的連線是 **7798**（外掛 → server：start / stop / shutdown）與 **7799**（server → 外掛：辨識文字）。
舊版外掛（v1.2.2 以前）寫死使用 65432 / 65433，和本版對不上，**必須更新外掛**。

```powershell
# 關閉 VoiceAttack 後執行；會自動備份舊的 DLL 為 WhisperAttackServerCommand.dll.bak
powershell -ExecutionPolicy Bypass -File tools\build-plugin.ps1 -Install
```

- 不需要 Visual Studio：腳本下載 NuGet 上的 Roslyn 編譯器，搭配 Windows 內建的 .NET Framework 4.x 編譯。
- 預設安裝到 `...\VoiceAttack 2\Apps\WhisperAttackServerCommand`，其他位置用 `-AppsDir` 指定。
- 外掛的 GUID 沒變，VoiceAttack 的 profile 不用改；profile 與 VAICOM 設定請參考
  [上游說明](https://github.com/nikoelt/WhisperAttack)。
- 需要不同 port 時，改 Apps 資料夾內的 `settings.cfg`（外掛）與 `%LOCALAPPDATA%\WhisperAttack\settings.cfg`（server）。
- 接回 VoiceAttack 後尚未用真的 VoiceAttack 測過；已用模擬的 VoiceAttack proxy 測過 start / stop / 辨識文字回傳 / shutdown。

## 致謝

基於 [nikoelt/WhisperAttack](https://github.com/nikoelt/WhisperAttack)（MIT），其源頭為 BojoteX/KneeboardWhisper。

## 設定（settings.cfg，可複製到 `%LOCALAPPDATA%\WhisperAttack` 覆寫）

| 項目 | 說明 |
|---|---|
| `whisper_model` | `tiny.en` … `small.en`（預設）、`medium.en`、`large-v3-turbo`（`turbo`）、`large-v3`；量化版如 `small.en-q5_1` |
| `whisper_device` | `GPU`（Vulkan）或 `CPU` |
| `whisper_gpu_device` | 有多張 Vulkan 裝置（例如 iGPU）時選哪一張，編號見 `whisper-server.log` |
| `whisper_beam_size` | 預設 5，1 最快 |
| `whisper_server_path` / `whisper_models_dir` | 自訂 `whisper-server.exe` 與模型資料夾 |

已移除只對 CUDA 有意義的 `whisper_compute_type`、`whisper_core_type`。
16 GB 的 9070 XT 可以試 `large-v3-turbo`（約 1.6 GB 模型），準確度比 small.en 高，但請自行在 DCS 內確認不會卡頓。

## 程式變更

- `whisper_cpp.py`（新）：啟動 / 管理 `whisper-server.exe`、下載模型、以 HTTP 送音檔。用 Windows Job Object 讓
  WhisperAttack 即使被強制結束，`whisper-server.exe` 也會一起被關掉，不會佔著 VRAM。
- `whisper_server.py`：移除 torch / faster-whisper；錄音改存 16-bit PCM；啟動後暖機一次；
  `(buzzing)`、`[BLANK_AUDIO]` 這類純音效標記視為無語音。
- `configuration.py`、`settings.cfg`、`requirements.txt`：對應調整。
- `tools/selftest.py`：不開介面，直接測載入與轉錄。
- `whisper_attack.py`：關閉時加 3 秒保險，避免 VoiceAttack 的 shutdown 之後程序偶爾卡住、佔著單一實例鎖。
- `tools/build-plugin.ps1`：編譯 / 安裝 VoiceAttack 外掛。

## 與原版的差異 / 已知限制

- whisper.cpp 沒有 faster-whisper 的 `suppress_tokens`；改用 `-sns`（抑制非語音 token）。
- whisper.cpp 的 initial prompt 上限約 224 個 token，原版 DCS prompt 較長時會取尾端部分。
- 偶爾遇到靜音 / 雜訊錄音，轉錄會多花到約 2 秒（溫度回退重試的可能性最大，尚未證實）；一般語音穩定。
  靜音時 whisper 仍可能幻聽出 `Thank you`，原版也有此行為。
- `whisper-server.exe` 是第三方 CI 編譯（[fahrim/whisper-vulkan-win](https://github.com/fahrim/whisper-vulkan-win)，未修改的 whisper.cpp v1.9.5）。
  SHA256 檢查只確認下載完整，不等於信任來源。想自己編譯：安裝 Visual Studio Build Tools、CMake、Vulkan SDK，
  `cmake -B build -DGGML_VULKAN=1 && cmake --build build -j --config Release --target whisper-server`，
  再把 `whisper-server.exe` 和同目錄 DLL 放進 `vulkan\`。
- 未做 PyInstaller 打包測試，目前以 Python 原始碼方式執行。
- 未實際在 DCS 遊戲中測試對幀數的影響。
