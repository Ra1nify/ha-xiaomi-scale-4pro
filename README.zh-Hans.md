# 小米体脂秤 4 Pro

用于小米体脂秤 4 Pro（`xiaomi.scales.s401` / `MJTZC05YM`）的 Home Assistant 自定义集成。

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## 硬件规格

- 型号：`MJTZC05YM`（`xiaomi.scales.s401`）
- BLE Product ID：`0x8C98`（`35992`）

## 功能模块

- **被动 BLE（`0xFE95`）**：解密 MiBeacon v5（`0x6E16`）广播，解析体重、心率与双频阻抗（`50 kHz` / `250 kHz`），未启用 GATT 时本地计算体脂指标。
- **主动 BLE GATT（`0010`/`0019`、`001A`/`001B`）**：提供 `0.01 kg` 实时体重、秤端 32 字段官方体脂、只读离线回填，以及满 160 条分级清理（每次删除最旧 8 条访客记录，无访客时删最旧 8 条登记记录）。
- **家庭成员（`ConfigSubentry`）**：默认访客模式。支持最多 16 个成员子条目与三级识别路由（秤端 `profile_id` -> 体重/阻抗二维距离 -> 访客）。
- **三阶段状态机**：按 `stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed` 顺序推进。
- **趋势与流水日志**：提供较上次变化、7 天均值、30 天变化、趋势方向、称重时间戳（`last_weigh_in`）、摘要文本及全局日志（`sensor.weigh_in_log`）。
- **硬件控制**：显示单位（`kg` / `斤` / `lb`，国行固件将 `lb` 映射为 `kg`）、工作模式、心率开关、快速回连、主动 GATT 开关及 5 分钟让出蓝牙按钮。
- **可选小米云端同步**：支持扫码授权、抓取云端槽位、1 对 1 用户绑定、实时槽位校验及叠加/覆写双向同步（`HAOS <= 16` / `米家 <= 6`）。

## 安装

### 方式一：从 GitHub 链接添加（HAOS 应用市场 / HACS）

1. 打开 **设置 -> 设备与服务 -> 添加集成**（或 **HACS -> 自定义仓库**）。
2. 选择 **从 GitHub 链接添加**，填入 `https://github.com/Ra1nify/ha-xiaomi-scale-4pro`（类别：`Integration`）。
3. 下载后重启 Home Assistant。
4. 在 **设置 -> 设备与服务** 中添加 **小米体脂秤 4 Pro**。

### 方式二：手动安装

1. 将 `custom_components/xiaomi_scale_4pro` 复制到 `config/custom_components/`。
2. 重启 Home Assistant 并添加集成。

## 配置

- **MAC 地址**：体脂秤蓝牙 MAC（`AA:BB:CC:DD:EE:FF`）。
- **BLE Bindkey**：32 位十六进制密钥，用于被动广播解密。
- **BLE Token**（选填）：24 位十六进制密钥，用于主动 GATT 连接。
- **家庭成员**：在集成卡片下直接添加、编辑或删除成员子条目。
- **云端同步**（可选）：在 **配置 -> 云端扫码授权** 中完成授权。

## 密钥获取

- **推荐方式**：通过 [Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor) 获取 `beaconkey`（BLE Bindkey）与 `token`（BLE Token）。
- **Root Android**：从 `/data/data/com.xiaomi.smarthome/databases/miio.db` 读取设备记录。

## 服务、事件与协议

- `xiaomi_scale_4pro.assign_record`：将日志记录归档到指定成员或 `guest`。
- `xiaomi_scale_4pro.get_history`：查询成员当前状态、趋势及历史记录。
- `xiaomi_scale_4pro.cloud_sync`：执行云端同步（`both` / `mi_to_ha` / `ha_to_mi`，`merge` / `overwrite`）。
- 事件：`xiaomi_scale_4pro_weigh_in`、`xiaomi_scale_4pro_small_object`、`xiaomi_scale_4pro_pet_weight`、`xiaomi_scale_4pro_baby_weight`、`xiaomi_scale_4pro_balance_result`。
- [协议文档 (en-US)](PROTOCOL.md)
