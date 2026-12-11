"""Constants for the Xiaomi Body Composition Scale 4 Pro integration."""

DOMAIN = "xiaomi_scale_4pro"

MANUFACTURER = "Xiaomi"
MODEL_NAME = "Body Composition Scale 4 Pro"
MODEL_ID = "MJTZC05YM"
MIOT_MODEL = "xiaomi.scales.s401"

FE95_SERVICE_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"
PRODUCT_ID_S401 = 0x8C98  # 35992

CONF_MAC = "mac"
CONF_BINDKEY = "bindkey"
CONF_BLE_TOKEN = "ble_token"
CONF_ENABLE_GATT = "enable_gatt"
CONF_HEIGHT = "height"
CONF_BIRTHDATE = "birthdate"
CONF_SEX = "sex"
CONF_PROFILE_ID = "profile_id"

CONF_MEMBER_ID = "id"
CONF_MEMBER_NAME = "name"
CONF_REF_WEIGHT = "reference_weight"
CONF_REF_IMPEDANCE = "reference_impedance"

SEX_MALE = "male"
SEX_FEMALE = "female"

DEFAULT_HEIGHT = 170
DEFAULT_AGE = 30
DEFAULT_SEX = SEX_MALE
DEFAULT_PROFILE_ID = 0
DEFAULT_ENABLE_GATT = True
DEFAULT_MEMBER_NAME = "Primary"
MAX_MEMBERS = 16
MAX_SCALE_SLOTS = 16  # scale-side profile slots are numbered 1..16 (0 = auto)
MAX_MIHOME_MEMBERS = 6
OFFLINE_CLEANUP_THRESHOLD = 160
OFFLINE_CLEANUP_BATCH = 8
SUBENTRY_TYPE_MEMBER = "member"

CONF_PIN_ENABLED = "pin_enabled"
CONF_PIN_HASH = "pin_hash"
CONF_PIN_SALT = "pin_salt"
PIN_TOKEN_TTL_SECONDS = 300

CONF_CLOUD_ENABLED = "cloud_enabled"
CONF_CLOUD_USER_ID = "cloud_user_id"
CONF_CLOUD_SERVICE_TOKEN = "cloud_service_token"
CONF_CLOUD_SSECURITY = "cloud_ssecurity"
CONF_CLOUD_DID = "cloud_did"
CONF_CLOUD_REGION = "cloud_region"
CONF_CLOUD_SYNC_MODE = "cloud_sync_mode"
CONF_CLOUD_BINDINGS = "cloud_bindings"
CLOUD_SYNC_MERGE = "merge"
CLOUD_SYNC_OVERWRITE = "overwrite"

# Hardware enums from official xiaomi.scales.s401 plugin (mod_10031.js)
WORK_MODE_TO_CODE: dict[str, int] = {
    "regular": 0,
    "baby": 1,
    "balance": 2,
    "visitor": 3,
    "pet_hold": 5,
}
CODE_TO_WORK_MODE: dict[int, str] = {v: k for k, v in WORK_MODE_TO_CODE.items()}

# Verified from official s401 plugin mod_10652.js: UNIT_KG=1, UNIT_LB=2, UNIT_JIN=3
UNIT_TO_CODE: dict[str, int] = {
    "kg": 1,
    "lb": 2,
    "jin": 3,
}
CODE_TO_UNIT: dict[int, str] = {v: k for k, v in UNIT_TO_CODE.items()}

MEASURE_STATUS_MAP: dict[int, str] = {
    -1: "prepare",
    0: "measuring",
    1: "locked",
    2: "heart_rate",
    3: "overweight",
    4: "timeout",
    5: "small_object",
}

BATTERY_STATUS_MAP: dict[int, str] = {
    0: "full",
    1: "low",
    2: "empty",
}


def battery_status_name(raw: object) -> str | None:
    """Map a raw battery value to full/low/empty.

    Firmware normally reports the 0/1/2 enum above; some builds report a
    0-100 percentage instead, which is bucketed here (values outside both
    schemes yield None and leave the previous state untouched).
    """
    try:
        value = int(float(raw)) if isinstance(raw, str) else int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if value in BATTERY_STATUS_MAP:
        return BATTERY_STATUS_MAP[value]
    if 0 <= value <= 100:  # percentage-style report
        if value >= 40:
            return BATTERY_STATUS_MAP[0]
        if value >= 15:
            return BATTERY_STATUS_MAP[1]
        return BATTERY_STATUS_MAP[2]
    return None

WEIGHT_DATA_STATUS_SUCCESS = 0
WEIGHT_DATA_STATUS_ONLY_WEIGHT = 1
WEIGHT_DATA_STATUS_UNMATCH = 2
WEIGHT_DATA_STATUS_USERINFO_ERROR = 3
WEIGHT_DATA_STATUS_MATCH_MORE = 4
WEIGHT_DATA_STATUS_OVERWEIGHT = 7

EVENT_WEIGH_IN = f"{DOMAIN}_weigh_in"
EVENT_SMALL_OBJECT = f"{DOMAIN}_small_object"
EVENT_PET_WEIGHT = f"{DOMAIN}_pet_weight"
EVENT_BABY_WEIGHT = f"{DOMAIN}_baby_weight"
EVENT_BALANCE_RESULT = f"{DOMAIN}_balance_result"
