# Xiaomi 体組成計 4 Pro

Xiaomi 体組成計 4 Pro（`xiaomi.scales.s401` / `MJTZC05YM`）向け Home Assistant カスタム統合。

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## ハードウェア

- モデル：`MJTZC05YM`（`xiaomi.scales.s401`）
- BLE Product ID：`0x8C98`（`35992`）

## 機能

- **パッシブ BLE（`0xFE95`）**：MiBeacon v5（`0x6E16`）を復号し、体重・心拍数・2周波インピーダンス（`50 kHz` / `250 kHz`）を取得。GATT 無効時はローカル BIA で体組成を算出。
- **アクティブ BLE GATT（`0010`/`0019`、`001A`/`001B`）**：`0.01 kg` リアルタイム体重、本体算出32フィールド体組成、非破壊オフライン同期、160件到達時の段階的削除（ゲスト最古8件優先、次に登録ユーザー最古8件）を実行。
- **メンバー管理（`ConfigSubentry`）**：初期状態はゲストモード。最大16メンバーと3段階ルーティング（`profile_id` -> 体重/インピーダンス距離 -> ゲスト）に対応。
- **測定ステートマシン**：`stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed` の順で遷移。
- **トレンド・ログ**：前回差・7日平均・30日変化・トレンド方向・測定時刻（`last_weigh_in`）・サマリー文字列・全体ログ（`sensor.weigh_in_log`）を提供。
- **本体制御**：表示単位（`kg` / `斤` / `lb`、中国版ファームでは `lb` は `kg` 扱い）、動作モード、心拍測定、高速再接続、アクティブ GATT、5分間 Bluetooth 解放。
- **Xiaomi クラウド同期（任意）**：QR 認証、クラウド枠取得、1対1紐付け、ライブ枠検証、追記/上書き双方向同期（`HAOS <= 16` / `Mi Home <= 6`）。

## インストール

### 方法 1：GitHub リンクから追加（HAOS Marketplace / HACS）

1. **設定 -> デバイスとサービス -> 統合を追加**（または **HACS -> カスタムリポジトリ**）を開く。
2. **GitHub リンクから追加** を選択し、`https://github.com/Ra1nify/ha-xiaomi-scale-4pro`（カテゴリ：`Integration`）を入力。
3. ダウンロード後、Home Assistant を再起動。
4. **設定 -> デバイスとサービス** から **Xiaomi 体組成計 4 Pro** を追加。

### 方法 2：手動

1. `custom_components/xiaomi_scale_4pro` を `config/custom_components/` へコピー。
2. Home Assistant を再起動し、統合を追加。

## 設定

- **MAC アドレス**：体組成計の Bluetooth MAC（`AA:BB:CC:DD:EE:FF`）。
- **BLE Bindkey**：パッシブ復号用 32桁16進キー。
- **BLE Token**（任意）：アクティブ GATT 用 24桁16進トークン。
- **メンバー**：統合カード上から直接追加・編集・削除。
- **クラウド同期**（任意）：**設定 -> クラウド QR 認証** から認証。

## 認証キーの取得

- **推奨**：[Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor) を使用して `beaconkey`（BLE Bindkey）と `token`（BLE Token）を取得。
- **Root 済み Android**：`/data/data/com.xiaomi.smarthome/databases/miio.db` からデバイスレコードを参照。

## サービス・イベント・プロトコル

- `xiaomi_scale_4pro.assign_record`：ログエントリをメンバーまたは `guest` に割り当て。
- `xiaomi_scale_4pro.get_history`：メンバーの現在値・トレンド・履歴を取得。
- `xiaomi_scale_4pro.cloud_sync`：クラウド同期を実行（`both` / `mi_to_ha` / `ha_to_mi`、`merge` / `overwrite`）。
- イベント：`xiaomi_scale_4pro_weigh_in`、`xiaomi_scale_4pro_small_object`、`xiaomi_scale_4pro_pet_weight`、`xiaomi_scale_4pro_baby_weight`、`xiaomi_scale_4pro_balance_result`。
- [プロトコル仕様 (en-US)](PROTOCOL.md)
