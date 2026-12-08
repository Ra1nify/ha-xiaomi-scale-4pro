# 샤오미 체지방 체중계 4 Pro

샤오미 체지방 체중계 4 Pro(`xiaomi.scales.s401` / `MJTZC05YM`)용 Home Assistant 사용자 지정 통합.

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## 하드웨어

- 모델: `MJTZC05YM` (`xiaomi.scales.s401`)
- BLE Product ID: `0x8C98` (`35992`)

## 기능

- **패시브 BLE (`0xFE95`)**: MiBeacon v5 (`0x6E16`) 패킷을 복호화하여 체중, 심박수, 이중 주파수 임피던스(`50 kHz` / `250 kHz`)를 수집. GATT 비활성 시 로컬 BIA로 체성분 계산.
- **액티브 BLE GATT (`0010`/`0019`, `001A`/`001B`)**: `0.01 kg` 실시간 체중, 체중계 산출 32개 체성분 필드, 비파괴 오프라인 백필 및 160건 도달 시 단계적 정리(게스트 최구 8건 우선 삭제 후 등록 사용자 최구 8건 삭제) 수행.
- **구성원 (`ConfigSubentry`)**: 기본 게스트 모드. 최대 16명 구성원 및 3단계 식별(`profile_id` -> 체중/임피던스 거리 -> 게스트) 지원.
- **측정 상태 머신**: `stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed` 순서로 전이.
- **추세 및 로그**: 이전 대비 변화, 7일 평균, 30일 변화, 추세 방향, 측정 시각(`last_weigh_in`), 요약 텍스트, 전체 로그(`sensor.weigh_in_log`) 제공.
- **하드웨어 제어**: 표시 단위(`kg` / `진` / `lb`; 중국 내수 펌웨어는 `lb`를 `kg`로 매핑), 작동 모드, 심박 측정, 빠른 재연결, 활성 GATT, 5분 블루투스 해제.
- **샤오미 클라우드 동기화(선택)**: QR 로그인, 클라우드 슬롯 조회, 1:1 사용자 연결, 실시간 슬롯 검증 및 병합/덮어쓰기 양방향 동기화(`HAOS <= 16` / `Mi Home <= 6`).

## 설치

### 방법 1: GitHub 링크로 추가 (HAOS 마켓플레이스 / HACS)

1. **설정 -> 기기 및 서비스 -> 통합 구성 요소 추가**(또는 **HACS -> 사용자 지정 저장소**) 열기.
2. **GitHub 링크에서 추가**를 선택하고 `https://github.com/Ra1nify/ha-xiaomi-scale-4pro` 입력(범주: `Integration`).
3. 다운로드 후 Home Assistant 재시작.
4. **설정 -> 기기 및 서비스**에서 **샤오미 체지방 체중계 4 Pro** 추가.

### 방법 2: 수동 설치

1. `custom_components/xiaomi_scale_4pro`를 `config/custom_components/`에 복사.
2. Home Assistant 재시작 후 통합 추가.

## 구성

- **MAC 주소**: 체중계 블루투스 MAC (`AA:BB:CC:DD:EE:FF`).
- **BLE Bindkey**: 패시브 복호화용 32자 16진수 키.
- **BLE Token**(선택): 액티브 GATT용 24자 16진수 토큰.
- **구성원**: 통합 카드에서 직접 추가, 편집 또는 삭제.
- **클라우드 동기화**(선택): **구성 -> 클라우드 QR 인증**에서 인증.

## 키 추출

- **권장**: [Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor)로 `beaconkey`(BLE Bindkey) 및 `token`(BLE Token) 추출.
- **루팅된 Android**: `/data/data/com.xiaomi.smarthome/databases/miio.db`에서 기기 레코드 조회.

## 서비스, 이벤트 및 프로토콜

- `xiaomi_scale_4pro.assign_record`: 로그 항목을 구성원 또는 `guest`에 할당.
- `xiaomi_scale_4pro.get_history`: 구성원의 현재 상태, 추세 및 기록 조회.
- `xiaomi_scale_4pro.cloud_sync`: 클라우드 동기화 실행(`both` / `mi_to_ha` / `ha_to_mi`, `merge` / `overwrite`).
- 이벤트: `xiaomi_scale_4pro_weigh_in`, `xiaomi_scale_4pro_small_object`, `xiaomi_scale_4pro_pet_weight`, `xiaomi_scale_4pro_baby_weight`, `xiaomi_scale_4pro_balance_result`.
- [프로토콜 명세 (en-US)](PROTOCOL.md)
