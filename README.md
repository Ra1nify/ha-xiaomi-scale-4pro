# Xiaomi Body Composition Scale 4 Pro

Home Assistant custom integration for Xiaomi Body Composition Scale 4 Pro (`xiaomi.scales.s401` / `MJTZC05YM`).

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## Preview
<img width="1491" height="797" alt="image" src="https://github.com/user-attachments/assets/1bfb4119-de42-4305-aa59-c42696fb6717" />

## Hardware

- Model: `MJTZC05YM` (`xiaomi.scales.s401`)
- BLE Product ID: `0x8C98` (`35992`)

## Capabilities

- **Passive BLE (`0xFE95`)**: Decrypts MiBeacon v5 (`0x6E16`) frames for weight, heart rate, and dual-frequency impedance (`50 kHz` / `250 kHz`). Computes body composition locally via BIA when GATT is disabled.
- **Active BLE GATT (`0010`/`0019`, `001A`/`001B`)**: Provides `0.01 kg` live weight, scale-computed 32-field body composition, non-destructive offline backfill, and tiered cleanup (`>= 160` records prunes 8 oldest Guest records first, then 8 oldest registered records).
- **Household Members (`ConfigSubentry`)**: Defaults to Guest mode. Supports up to 16 independent member subentries with 3-tier routing (scale `profile_id` -> multi-dimensional weight/impedance distance over recent-record medians -> Guest). Member profiles store a birthdate (age is derived locally).
- **Weigh-In State Machine**: Enforces `stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed`.
- **Trends & Logcat**: Tracks deltas, 7-day average, 30-day change, direction, timestamp (`last_weigh_in`), summary text, and global logcat (`sensor.weigh_in_log`).
- **Hardware Controls**: Display unit (`kg` / `jin` / `lb`; CN firmware maps `lb` to `kg`), work mode, heart rate toggle, fast reconnection, and active GATT toggle (turn it off to yield Bluetooth to Mi Home).
- **Optional Xiaomi Cloud Sync**: Opt-in QR login, cloud slot fetch, 1-to-1 user binding, live slot validation, and merge/overwrite sync (`HAOS <= 16` / `Mi Home <= 6`).

## Installation

### Method 1: GitHub Link (HAOS Marketplace / HACS)

1. Open **Settings -> Devices & Services -> Add Integration** (or **HACS -> Custom repositories**).
2. Select **Add from GitHub link** and enter `https://github.com/Ra1nify/ha-xiaomi-scale-4pro` (Category: `Integration`).
3. Download and restart Home Assistant.
4. Add **Xiaomi Body Composition Scale 4 Pro** in **Settings -> Devices & Services**.

### Method 2: Manual

1. Copy `custom_components/xiaomi_scale_4pro` into Home Assistant `config/custom_components/`.
2. Restart Home Assistant and add the integration.

## Configuration

- **MAC Address**: Scale Bluetooth MAC (`AA:BB:CC:DD:EE:FF`).
- **BLE Bindkey**: 32-hex key for passive `0xFE95` decryption.
- **BLE Token** (optional): 24-hex token for active GATT connection.
- **Members**: Add, edit, or delete member subentries directly on the integration card.
- **Cloud Sync** (optional): Authorize via QR during add-device, or later in **Configure -> Cloud QR Auth**.

## Credentials

- **Recommended**: During add-device, select *Fetch from Xiaomi Cloud by QR scan* to pull the BLE token and bindkey (and optionally import Mi Home members) automatically.
- **Alternative**: Extract `beaconkey` (BLE Bindkey) and `token` (BLE Token) using [Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor).
- **Rooted Android**: Read device records from `/data/data/com.xiaomi.smarthome/databases/miio.db`.

## Services, Events & Protocol

- `xiaomi_scale_4pro.assign_record`: Reassign a logcat record to a member or `guest`.
- `xiaomi_scale_4pro.get_logcat`: Query the unified weigh-in log with filters and pagination.
- `xiaomi_scale_4pro.delete_record`: Delete one record by `log_id`, or by `member` + `timestamp`.
- `xiaomi_scale_4pro.clear_history`: Permanently clear one member's history (or the `guest` log).
- `xiaomi_scale_4pro.merge_members`: Merge two or more members into a new member (local records only; source profiles removed, cloud bindings dropped).
- **Data panel**: The sidebar "Scale data" panel lists all weigh-ins in a table (filter by member/ambiguity/time), allows inline reassignment, batch assign/delete, CSV export, member management (create/edit/delete with trend sparklines), and a guided merge wizard with scale-slot selection. Optional PIN protection (Configure -> PIN protection) gates panel/service mutations: destructive operations additionally require an administrator.
- **Diagnostics**: Download a redacted diagnostics bundle from the device page; diagnostic sensors report the last record time/path and last GATT outcome.
- `xiaomi_scale_4pro.cloud_sync`: Execute cloud sync (`both` / `mi_to_ha` / `ha_to_mi`, `merge` / `overwrite`).
- Events: `xiaomi_scale_4pro_weigh_in`, `xiaomi_scale_4pro_small_object`, `xiaomi_scale_4pro_pet_weight`, `xiaomi_scale_4pro_baby_weight`, `xiaomi_scale_4pro_balance_result`.
- [Protocol Specification](PROTOCOL.md)
