# 小米體脂秤 4 Pro

用於小米體脂秤 4 Pro（`xiaomi.scales.s401` / `MJTZC05YM`）的 Home Assistant 自訂整合。

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## 硬體規格

- 型號：`MJTZC05YM`（`xiaomi.scales.s401`）
- BLE Product ID：`0x8C98`（`35992`）

## 功能模組

- **被動 BLE（`0xFE95`）**：解密 MiBeacon v5（`0x6E16`）廣播，解析體重、心率與雙頻阻抗（`50 kHz` / `250 kHz`），未啟用 GATT 時於本地計算體脂指標。
- **主動 BLE GATT（`0010`/`0019`、`001A`/`001B`）**：提供 `0.01 kg` 即時體重、秤端 32 欄位官方體脂、唯讀離線回填，以及滿 160 筆分級清理（每次刪除最舊 8 筆訪客記錄，無訪客時刪最舊 8 筆登記記錄）。
- **家庭成員（`ConfigSubentry`）**：預設訪客模式。支援最多 16 個成員子項目與三級識別路由（秤端 `profile_id` -> 體重/阻抗二維距離 -> 訪客）。
- **三階段狀態機**：依 `stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed` 順序推進。
- **趨勢與流水日誌**：提供較上次變化、7 天均值、30 天變化、趨勢方向、稱重時間戳記（`last_weigh_in`）、摘要文字及全域日誌（`sensor.weigh_in_log`）。
- **硬體控制**：顯示單位（`kg` / `斤` / `lb`，陸版韌體將 `lb` 對應為 `kg`）、工作模式、心率開關、快速回連、主動 GATT 開關及 5 分鐘讓出藍牙按鈕。
- **可選小米雲端同步**：支援掃碼授權、擷取雲端槽位、1 對 1 使用者綁定、即時槽位校驗及疊加/覆寫雙向同步（`HAOS <= 16` / `米家 <= 6`）。

## 安裝

### 方式一：從 GitHub 連結新增（HAOS 市集 / HACS）

1. 開啟 **設定 -> 裝置與服務 -> 新增整合**（或 **HACS -> 自訂儲存庫**）。
2. 選擇 **從 GitHub 連結新增**，填入 `https://github.com/Ra1nify/ha-xiaomi-scale-4pro`（類別：`Integration`）。
3. 下載後重新啟動 Home Assistant。
4. 於 **設定 -> 裝置與服務** 新增 **小米體脂秤 4 Pro**。

### 方式二：手動安裝

1. 將 `custom_components/xiaomi_scale_4pro` 複製到 `config/custom_components/`。
2. 重新啟動 Home Assistant 並新增整合。

## 設定

- **MAC 位址**：體脂秤藍牙 MAC（`AA:BB:CC:DD:EE:FF`）。
- **BLE Bindkey**：32 位十六進位金鑰，用於被動廣播解密。
- **BLE Token**（選填）：24 位十六進位金鑰，用於主動 GATT 連線。
- **家庭成員**：在整合卡片下直接新增、編輯或刪除成員子項目。
- **雲端同步**（可選）：於 **設定 -> 雲端掃碼授權** 中完成授權。

## 金鑰取得

- **推薦方式**：透過 [Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor) 取得 `beaconkey`（BLE Bindkey）與 `token`（BLE Token）。
- **Root Android**：從 `/data/data/com.xiaomi.smarthome/databases/miio.db` 讀取裝置記錄。

## 服務、事件與協議

- `xiaomi_scale_4pro.assign_record`：將日誌記錄歸檔至指定成員或 `guest`。
- `xiaomi_scale_4pro.get_history`：查詢成員目前狀態、趨勢及歷史記錄。
- `xiaomi_scale_4pro.cloud_sync`：執行雲端同步（`both` / `mi_to_ha` / `ha_to_mi`，`merge` / `overwrite`）。
- 事件：`xiaomi_scale_4pro_weigh_in`、`xiaomi_scale_4pro_small_object`、`xiaomi_scale_4pro_pet_weight`、`xiaomi_scale_4pro_baby_weight`、`xiaomi_scale_4pro_balance_result`。
- [協議文件 (en-US)](PROTOCOL.md)
