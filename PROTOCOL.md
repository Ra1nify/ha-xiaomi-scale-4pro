# Xiaomi Body Composition Scale 4 Pro (`xiaomi.scales.s401`) BLE Protocol

## 1. Device Identity

| Field | Value |
| :--- | :--- |
| Product Name | Xiaomi Body Composition Scale 4 Pro |
| MIoT Model | `xiaomi.scales.s401` |
| MIoT Spec URN | `urn:miot-spec-v2:device:scale:0000A07D:xiaomi-s401:1` |
| Hardware Model | `MJTZC05YM` |
| BLE Product ID | `0x8C98` (`35992`, little-endian: `98 8C`) |
| Observed Firmware | BLE `2.1.1_0052` / MCU `0042` |
| Official Plugin | `yunmai.scales.s400` (`StandardType = 1`) |

---

## 2. Passive BLE Advertising (MiBeacon v5, `0xFE95`)

Byte-compatible with Xiaomi Scale S400 (`MJTZC01YM`), differing only in Product ID (`0x8C98`).

### 2.1 Frame Structure

- Service UUID: `0000FE95-0000-1000-8000-00805F9B34FB`
- Unencrypted wakeup/idle frame: `frame_ctrl = 0x5910` (v5, `has_mac=1`, `is_encrypted=0`, `has_obj=0`)
- Encrypted measurement frame: `frame_ctrl = 0x5948` (v5, `has_mac=0`, `is_encrypted=1`, `has_obj=1`)
- Cipher: **AES-128-CCM** (16-byte `beaconkey`, 4-byte MIC, AAD = `0x11`)
  - `Nonce (12B) = MAC_reversed (6B) + ProductID_LE (2B: 98 8C) + FrameCnt (1B) + ExtCnt (3B)`

### 2.2 Decrypted Object (`0x6E16`, 9-byte payload)

A barefoot dual-frequency weigh-in emits **2** encrypted `0x6E16` packets sharing the same Unix timestamp:

| Field | Offset | Size | Endianness | Description |
| :--- | :--- | :--- | :--- | :--- |
| `obj_id` | 0 | 2B | LE | `0x6E16` (`16 6E`) |
| `obj_len` | 2 | 1B | - | `0x09` |
| `profile_id` | 3 | 1B | uint8 | Scale user profile slot |
| `packed_data` | 4 | 4B | uint32 LE | Bit-packed mass, heart rate, impedance |
| `timestamp` | 8 | 4B | uint32 LE | Unix timestamp (seconds) |

#### `packed_data` Bitfields:

- **Bits `[0..10]` (11 bits)**: `mass_raw = packed_data & 0x7FF`
  - Weight = `mass_raw / 10.0` kg (`0` indicates secondary impedance packet)
- **Bits `[11..17]` (7 bits)**: `hr_raw = (packed_data >> 11) & 0x7F`
  - If `0 < hr_raw < 127`, heart rate = `hr_raw + 50` bpm
- **Bits `[18..31]` (14 bits)**: `imp_raw = packed_data >> 18`
  - Impedance = `imp_raw / 10.0` Ω
  - **Packet 1 (`mass_raw != 0`)**: weight + heart rate + 50 kHz low-frequency impedance
  - **Packet 2 (`mass_raw == 0`)**: 250 kHz high-frequency impedance

---

## 3. Active BLE GATT Protocol

- **Authentication**: Xiaomi Standard BLE Auth (`authType: 4`, Mi Home v2 `LOGIN` over `0010`/`0019`, 12-byte BLE `token`)
- **Service**: `0000FE95-0000-1000-8000-00805F9B34FB`
- **Characteristics**: `001A` (App -> Scale encrypted write) / `001B` (Scale -> App encrypted notify, CMTP reassembly)
- **MIoT-Spec-over-BLE OpCodes**: `0x00` SetProperty, `0x01` SetPropertyResp, `0x02` GetProperty, `0x03` GetPropertyResp, `0x04` PropertyChanged, `0x05` DoAction, `0x06` DoActionResp, `0x07` EventOccurred.

### 3.1 Key Differences vs S400 (`MJTZC01YM`)

1. **0.01 kg Weight Precision**: `event.8.1` (MeasureRealtime), `event.8.2` (MeasureComplete), and `event.9.1` (OfflineUpload) encode weight as `weight * 100` (vs `weight * 10` on S400).
2. **`event.8.2` (32 fields) Direct Dual-Frequency Body Composition**: Matches `event.9.1` (33 fields) minus leading `index`:
   - `[1]` `profile_id`, `[3]` `weight_x100`, `[4]` `heart_rate`, `[5]` `data_status`, `[6]` `timestamp`
   - `[7]` `body_fat_x10`, `[8]` `muscle_x10`, `[9]` `water_x10`, `[10]` `bone_x10`, `[11]` `visceral_fat`, `[12]` `protein_x10`
   - `[14]` `bmi_x10`, `[15]` `ideal_weight_x10`, `[16]` `fat_control_x10`, `[17]` `weight_control_x10`, `[18]` `muscle_control_x10`
   - `[20]` `bmr`, `[21]` `body_type`, `[22]` `metabolic_age`, `[23]` `body_score`, `[27]` `lean_body_mass_x10`
3. **Trailing Impedance Order**: `f[-2]` = 50 kHz (`x10`), `f[-1]` = 250 kHz (`x10`).
4. **`event.8.1` Status**: `"<weight_x100>,<MeasureStatus>"` (`0` measuring, `1` weight locked, `2` heart rate, `3` overweight, `4` timeout, `5` small object).

### 3.2 MIoT Properties, Actions & Events

| Type | Address | Description |
| :--- | :--- | :--- |
| Device Info | `siid=1, piid=4/5` | Firmware version / serial number |
| Display Unit | `siid=2, piid=1` (Uint8) | `1=kg`, `2=lb` (CN firmware maps `lb` to `kg`), `3=jin` |
| Heart Rate Switch | `siid=2, piid=2` (Bool) | Enable/disable Stage 3 heart rate measurement |
| Offline Records | `siid=9, aiid=1/2`, `event.9.1/9.2` | Fetch offline records (`max=160`); `aiid=2` deletes comma-separated `idx` list |
| Work Mode | `siid=10, piid=1` (Uint8) | `0=regular`, `1=baby`, `2=balance`, `3=visitor`, `4=once`, `5=pet_hold` |
| Special Events | `event.10.1 / 10.2 / 10.3` | Baby / balance / pet-hold measurement results |
| Fast Reconnection | `siid=10, piid=5` (Bool) | Keep BLE active / disable standby sleep |
| Battery | `siid=13, piid=10`, `event.15.1001` | `0=Full`, `1=Low`, `2=Empty` |
