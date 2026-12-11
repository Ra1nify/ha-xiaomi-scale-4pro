"""Backend-localized user-visible texts (summaries, labels, device title).

Home Assistant serves entity/config-flow translations from the JSON files in
``translations/`` following the frontend language. Strings generated in
Python (sensor states, event payloads, device names, flow option labels)
cannot use that channel, so they are localized here against the instance
language (``hass.config.language``). Values that are never shown to users
(log lines, internal codes, state attributes) stay English (en-US) by
convention; every function in this module is for user-visible text only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .history import TrendMetrics

SUPPORTED_LANGUAGES = ("en", "zh-Hans", "zh-Hant", "fr", "ja", "ko", "es")


def normalize_language(raw: str | None) -> str:
    """Map an HA language code onto a supported backend language."""
    if not raw:
        return "en"
    code = raw.strip().lower()
    if code in ("zh-hant", "zh-tw", "zh-hk", "zh-mo"):
        return "zh-Hant"
    if code.startswith("zh"):
        return "zh-Hans"
    if code.startswith("fr"):
        return "fr"
    if code.startswith("ja"):
        return "ja"
    if code.startswith("ko"):
        return "ko"
    if code.startswith("es"):
        return "es"
    return "en"


def language_of(hass: Any) -> str:
    """Return the normalized instance language for a Home Assistant object."""
    return normalize_language(getattr(getattr(hass, "config", None), "language", None))


_DEVICE_TITLES = {
    "en": "Xiaomi Body Composition Scale 4 Pro",
    "zh-Hans": "小米体脂秤 4 Pro",
    "zh-Hant": "小米體脂秤 4 Pro",
    "fr": "Xiaomi Body Composition Scale 4 Pro",
    "ja": "Xiaomi 体組成計 4 Pro",
    "ko": "샤오미 체지방 체중계 4 Pro",
    "es": "Xiaomi Body Composition Scale 4 Pro",
}


def device_title(language: str) -> str:
    """Return the localized product name used for device titles."""
    return _DEVICE_TITLES.get(language, _DEVICE_TITLES["en"])


_PANEL_TITLES = {
    "en": "Scale data",
    "zh-Hans": "体脂秤数据",
    "zh-Hant": "體脂秤資料",
    "fr": "Données de la balance",
    "ja": "体組成計データ",
    "ko": "체중계 데이터",
    "es": "Datos de la báscula",
}


def panel_title(language: str) -> str:
    """Return the localized sidebar title for the data panel."""
    return _PANEL_TITLES.get(language, _PANEL_TITLES["en"])


_TREND_TITLES = {
    "en": "Scale trend",
    "zh-Hans": "体脂秤趋势",
    "zh-Hant": "體脂秤趨勢",
    "fr": "Tendances de la balance",
    "ja": "体組成計の推移",
    "ko": "체중계 추세",
    "es": "Tendencias de la báscula",
}


def trend_title(language: str) -> str:
    """Return the localized sidebar title for the trend panel."""
    return _TREND_TITLES.get(language, _TREND_TITLES["en"])


_FIRMWARE_LABELS = {
    "en": "Firmware",
    "zh-Hans": "固件",
    "zh-Hant": "韌體",
    "fr": "Firmware",
    "ja": "ファームウェア",
    "ko": "펌웨어",
    "es": "Firmware",
}


def firmware_label(language: str) -> str:
    """Return the localized firmware entity name prefix."""
    return _FIRMWARE_LABELS.get(language, _FIRMWARE_LABELS["en"])


_FIRMWARE_UPDATE_SUFFIXES = {
    "en": " (update available)",
    "zh-Hans": "（有更新）",
    "zh-Hant": "（有更新）",
    "fr": " (mise à jour disponible)",
    "ja": "（更新あり）",
    "ko": " (업데이트 있음)",
    "es": " (actualización disponible)",
}


def firmware_update_suffix(language: str) -> str:
    """Return the localized suffix shown when a newer firmware is known.

    HA cannot query Xiaomi for the latest build, so callers only append
    this when a genuinely newer version string is known to differ.
    """
    return _FIRMWARE_UPDATE_SUFFIXES.get(
        language, _FIRMWARE_UPDATE_SUFFIXES["en"]
    )


_PERSON_LABELS = {
    "guest": {
        "en": "Guest",
        "zh-Hans": "访客",
        "zh-Hant": "訪客",
        "fr": "Invité",
        "ja": "ゲスト",
        "ko": "게스트",
        "es": "Invitado",
    },
    "small_object": {
        "en": "Small Object",
        "zh-Hans": "小物件",
        "zh-Hant": "小物件",
        "fr": "Petit objet",
        "ja": "小物",
        "ko": "작은 물체",
        "es": "Objeto pequeño",
    },
}


def person_label(language: str, token: str) -> str:
    """Return the display label for a synthetic person token (guest/small_object)."""
    labels = _PERSON_LABELS[token]
    return labels.get(language, labels["en"])


_SEX_LABELS = {
    "en": {"male": "Male", "female": "Female"},
    "zh-Hans": {"male": "男", "female": "女"},
    "zh-Hant": {"male": "男", "female": "女"},
    "fr": {"male": "Homme", "female": "Femme"},
    "ja": {"male": "男性", "female": "女性"},
    "ko": {"male": "남성", "female": "여성"},
    "es": {"male": "Hombre", "female": "Mujer"},
}


def sex_labels(language: str) -> dict[str, str]:
    """Return localized male/female option labels keyed by storage value."""
    return dict(_SEX_LABELS.get(language, _SEX_LABELS["en"]))


_REGION_LABELS = {
    "en": {
        "cn": "China (cn)",
        "sg": "Singapore (sg)",
        "de": "Germany (de)",
        "us": "United States (us)",
        "ru": "Russia (ru)",
        "i2": "India (i2)",
    },
    "zh-Hans": {
        "cn": "中国大陆 (cn)",
        "sg": "新加坡 (sg)",
        "de": "德国 (de)",
        "us": "美国 (us)",
        "ru": "俄罗斯 (ru)",
        "i2": "印度 (i2)",
    },
    "zh-Hant": {
        "cn": "中國大陸 (cn)",
        "sg": "新加坡 (sg)",
        "de": "德國 (de)",
        "us": "美國 (us)",
        "ru": "俄羅斯 (ru)",
        "i2": "印度 (i2)",
    },
    "fr": {
        "cn": "Chine (cn)",
        "sg": "Singapour (sg)",
        "de": "Allemagne (de)",
        "us": "États-Unis (us)",
        "ru": "Russie (ru)",
        "i2": "Inde (i2)",
    },
    "ja": {
        "cn": "中国本土 (cn)",
        "sg": "シンガポール (sg)",
        "de": "ドイツ (de)",
        "us": "アメリカ (us)",
        "ru": "ロシア (ru)",
        "i2": "インド (i2)",
    },
    "ko": {
        "cn": "중국 본토 (cn)",
        "sg": "싱가포르 (sg)",
        "de": "독일 (de)",
        "us": "미국 (us)",
        "ru": "러시아 (ru)",
        "i2": "인도 (i2)",
    },
    "es": {
        "cn": "China (cn)",
        "sg": "Singapur (sg)",
        "de": "Alemania (de)",
        "us": "Estados Unidos (us)",
        "ru": "Rusia (ru)",
        "i2": "India (i2)",
    },
}


def region_labels(language: str) -> dict[str, str]:
    """Return localized Xiaomi Cloud region option labels keyed by region code."""
    return dict(_REGION_LABELS.get(language, _REGION_LABELS["en"]))


_MANUAL_MAC_LABELS = {
    "en": "Manual MAC address...",
    "zh-Hans": "手动输入 MAC 地址...",
    "zh-Hant": "手動輸入 MAC 位址...",
    "fr": "Adresse MAC manuelle...",
    "ja": "MAC アドレスを手動入力...",
    "ko": "MAC 주소 직접 입력...",
    "es": "Dirección MAC manual...",
}


def manual_mac_label(language: str) -> str:
    """Return the label of the manual-MAC choice in the device picker."""
    return _MANUAL_MAC_LABELS.get(language, _MANUAL_MAC_LABELS["en"])


_CREDENTIAL_METHOD_LABELS = {
    "en": {
        "manual": "Enter bindkey/token manually",
        "cloud": "Fetch from Xiaomi Cloud by QR scan",
    },
    "zh-Hans": {
        "manual": "手动填写 bindkey/token",
        "cloud": "扫码从小米云端获取",
    },
    "zh-Hant": {
        "manual": "手動填寫 bindkey/token",
        "cloud": "掃碼從小米雲端取得",
    },
    "fr": {
        "manual": "Saisir la bindkey/le token manuellement",
        "cloud": "Récupérer via Xiaomi Cloud (QR)",
    },
    "ja": {
        "manual": "bindkey/token を手動入力",
        "cloud": "QR スキャンで Xiaomi Cloud から取得",
    },
    "ko": {
        "manual": "bindkey/token 수동 입력",
        "cloud": "QR 스캔으로 Xiaomi Cloud에서 가져오기",
    },
    "es": {
        "manual": "Ingresar bindkey/token manualmente",
        "cloud": "Obtener desde Xiaomi Cloud por QR",
    },
}


def credential_method_labels(language: str) -> dict[str, str]:
    """Return localized credential-source option labels keyed by storage value."""
    return dict(_CREDENTIAL_METHOD_LABELS.get(language, _CREDENTIAL_METHOD_LABELS["en"]))


_EMPTY_LOG_LABELS = {
    "en": "empty",
    "zh-Hans": "空",
    "zh-Hant": "空",
    "fr": "vide",
    "ja": "空",
    "ko": "비어 있음",
    "es": "vacío",
}


def empty_log_label(language: str) -> str:
    """Return the logcat sensor state shown before the first weigh-in."""
    return _EMPTY_LOG_LABELS.get(language, _EMPTY_LOG_LABELS["en"])


_SERVICE_ERRORS = {
    "no_devices": {
        "en": "No Xiaomi Scale 4 Pro devices configured.",
        "zh-Hans": "尚未配置小米体脂秤 4 Pro 设备。",
        "zh-Hant": "尚未設定小米體脂秤 4 Pro 裝置。",
        "fr": "Aucun pèse-personne Xiaomi Scale 4 Pro configuré.",
        "ja": "Xiaomi Body Composition Scale 4 Pro が設定されていません。",
        "ko": "설정된 Xiaomi 체지방 체중계 4 Pro가 없습니다.",
    },
    "scale_not_found": {
        "en": "Scale with MAC {mac} not found.",
        "zh-Hans": "未找到 MAC 为 {mac} 的体脂秤。",
        "zh-Hant": "找不到 MAC 為 {mac} 的體脂秤。",
        "fr": "Pèse-personne avec l'adresse MAC {mac} introuvable.",
        "ja": "MAC {mac} の体組成計が見つかりません。",
        "ko": "MAC {mac}인 체중계를 찾을 수 없습니다.",
    },
    "record_not_found": {
        "en": "Weigh-in log entry {log_id} not found.",
        "zh-Hans": "未找到日志记录 {log_id}。",
        "zh-Hant": "找不到日誌記錄 {log_id}。",
        "fr": "Entrée de journal {log_id} introuvable.",
        "ja": "ログエントリ {log_id} が見つかりません。",
        "ko": "로그 항목 {log_id}을 찾을 수 없습니다.",
    },
    "unknown_member": {
        "en": "Unknown member: {member}",
        "zh-Hans": "未知成员：{member}",
        "zh-Hant": "未知成員：{member}",
        "fr": "Membre inconnu : {member}",
        "ja": "不明なメンバー：{member}",
        "ko": "알 수 없는 멤버: {member}",
    },
    "invalid_delete_params": {
        "en": "Provide log_id, or member together with timestamp.",
        "zh-Hans": "请提供 log_id，或同时提供 member 与 timestamp。",
        "zh-Hant": "請提供 log_id，或同時提供 member 與 timestamp。",
        "fr": "Fournissez log_id, ou member avec timestamp.",
        "ja": "log_id、または member と timestamp を指定してください。",
        "ko": "log_id를 제공하거나 member와 timestamp를 함께 제공하세요.",
    },
    "cloud_not_enabled": {
        "en": "Xiaomi Cloud sync is not enabled or not authorized.",
        "zh-Hans": "小米云端同步未启用或未授权。",
        "zh-Hant": "小米雲端同步未啟用或未授權。",
        "fr": "La synchronisation Xiaomi Cloud n'est pas activée ou autorisée.",
        "ja": "Xiaomi クラウド同期が有効化されていないか、認証されていません。",
        "ko": "Xiaomi 클라우드 동기화가 활성화되지 않았거나 인증되지 않았습니다.",
    },
    "cloud_scale_not_found": {
        "en": "Scale {mac} not found in Xiaomi Cloud account.",
        "zh-Hans": "在小米云端账户中未找到体脂秤 {mac}。",
        "zh-Hant": "在小米雲端帳戶中找不到體脂秤 {mac}。",
        "fr": "Pèse-personne {mac} introuvable dans le compte Xiaomi Cloud.",
        "ja": "Xiaomi クラウド アカウントに体組成計 {mac} が見つかりません。",
        "ko": "Xiaomi 클라우드 계정에서 체중계 {mac}를 찾을 수 없습니다.",
    },
    "cloud_sync_failed": {
        "en": "Xiaomi Cloud sync failed.",
        "zh-Hans": "小米云端同步失败。",
        "zh-Hant": "小米雲端同步失敗。",
        "fr": "Échec de la synchronisation Xiaomi Cloud.",
        "ja": "Xiaomi クラウド同期に失敗しました。",
        "ko": "Xiaomi 클라우드 동기화에 실패했습니다.",
    },
    "pin_required": {
        "en": "A PIN is required for this operation.",
        "zh-Hans": "此操作需要输入 PIN。",
        "zh-Hant": "此操作需要輸入 PIN。",
        "fr": "Un code PIN est requis pour cette opération.",
        "ja": "この操作には PIN が必要です。",
        "ko": "이 작업에는 PIN이 필요합니다.",
    },
    "pin_incorrect": {
        "en": "Incorrect PIN.",
        "zh-Hans": "PIN 不正确。",
        "zh-Hant": "PIN 不正確。",
        "fr": "Code PIN incorrect.",
        "ja": "PIN が違います。",
        "ko": "PIN이 잘못되었습니다.",
    },
    "slot_taken": {
        "en": "This scale profile slot is already in use.",
        "zh-Hans": "该秤端档案槽位已被占用。",
        "zh-Hant": "該秤端檔案槽位已被佔用。",
        "fr": "Cet emplacement de profil est déjà occupé.",
        "ja": "このプロファイルスロットは使用中です。",
        "ko": "이 프로필 슬롯은 이미 사용 중입니다.",
    },
    "merge_invalid": {
        "en": "Invalid merge parameters.",
        "zh-Hans": "合并参数无效。",
        "zh-Hant": "合併參數無效。",
        "fr": "Paramètres de fusion invalides.",
        "ja": "統合パラメータが無効です。",
        "ko": "병합 매개변수가 잘못되었습니다.",
    },
    "admin_required": {
        "en": "Administrator privileges are required for this operation.",
        "zh-Hans": "此操作需要管理员权限。",
        "zh-Hant": "此操作需要管理員權限。",
        "fr": "Des privilèges administrateur sont requis pour cette opération.",
        "ja": "この操作には管理者権限が必要です。",
        "ko": "이 작업에는 관리자 권한이 필요합니다.",
    },
    "record_not_found_generic": {
        "en": "The record to delete was not found.",
        "zh-Hans": "未找到要删除的记录。",
        "zh-Hant": "找不到要刪除的記錄。",
        "fr": "L'enregistrement à supprimer est introuvable.",
        "ja": "削除対象のレコードが見つかりません。",
        "ko": "삭제할 기록을 찾을 수 없습니다.",
    },
    "member_invalid": {
        "en": "Invalid member profile.",
        "zh-Hans": "成员档案无效。",
        "zh-Hant": "成員檔案無效。",
        "fr": "Profil de membre invalide.",
        "ja": "メンバー情報が無効です。",
        "ko": "구성원 프로필이 잘못되었습니다.",
    },
    "max_members_reached": {
        "en": "Maximum number of members reached.",
        "zh-Hans": "已达到最大成员数。",
        "zh-Hant": "已達到最大成員數。",
        "fr": "Nombre maximal de membres atteint.",
        "ja": "メンバーの最大数に達しました。",
        "ko": "최대 구성원 수에 도달했습니다.",
    },
}


_SERVICE_ERRORS_ES = {
    "no_devices": "No hay ningún pèse-personne Xiaomi Scale 4 Pro configurado.",
    "scale_not_found": "Pèse-personne con MAC {mac} no encontrado.",
    "record_not_found": "Entrada de registro {log_id} no encontrada.",
    "unknown_member": "Miembro desconocido: {member}",
    "invalid_delete_params": "Proporciona log_id, o member junto con timestamp.",
    "record_not_found_generic": "No se encontró el registro a eliminar.",
    "cloud_not_enabled": "La sincronización Xiaomi Cloud no está activada o autorizada.",
    "cloud_scale_not_found": "Báscula {mac} no encontrada en la cuenta Xiaomi Cloud.",
    "cloud_sync_failed": "Error en la sincronización Xiaomi Cloud.",
    "pin_required": "Se requiere un PIN para esta operación.",
    "pin_incorrect": "PIN incorrecto.",
    "admin_required": "Se requieren privilegios de administrador para esta operación.",
    "slot_taken": "Este espacio de perfil ya está en uso.",
    "merge_invalid": "Parámetros de fusión no válidos.",
    "member_invalid": "Perfil de miembro no válido.",
    "max_members_reached": "Se alcanzó el número máximo de miembros.",
}
for _error_key, _error_text in _SERVICE_ERRORS_ES.items():
    _SERVICE_ERRORS[_error_key]["es"] = _error_text


_SLOT_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "auto": "0 · Automatic",
        "free": "{slot} · (available)",
        "taken": "{slot} · {name} (taken)",
        "current": "{slot} · {name} (current)",
    },
    "zh-Hans": {
        "auto": "0 · 自动",
        "free": "{slot} · （可选）",
        "taken": "{slot} · {name}（已被占用）",
        "current": "{slot} · {name}（当前）",
    },
    "zh-Hant": {
        "auto": "0 · 自動",
        "free": "{slot} · （可選）",
        "taken": "{slot} · {name}（已被佔用）",
        "current": "{slot} · {name}（目前）",
    },
    "fr": {
        "auto": "0 · Automatique",
        "free": "{slot} · (libre)",
        "taken": "{slot} · {name} (occupé)",
        "current": "{slot} · {name} (actuel)",
    },
    "ja": {
        "auto": "0 · 自動",
        "free": "{slot} · （空き）",
        "taken": "{slot} · {name}（使用中）",
        "current": "{slot} · {name}（現在）",
    },
    "ko": {
        "auto": "0 · 자동",
        "free": "{slot} · (비어 있음)",
        "taken": "{slot} · {name} (사용 중)",
        "current": "{slot} · {name} (현재)",
    },
    "es": {
        "auto": "0 · Automático",
        "free": "{slot} · (libre)",
        "taken": "{slot} · {name} (ocupado)",
        "current": "{slot} · {name} (actual)",
    },
}


def slot_options(
    language: str,
    occupied: dict[int, str],
    current_slot: int = 0,
    current_name: str | None = None,
    max_slots: int = 16,
) -> list[dict[str, str]]:
    """Build scale profile slot options (0 = auto, 1..max_slots).

    ``occupied`` maps slot numbers to the display name of the member holding
    the slot.  The current member's own slot (when editing) is labeled with
    the current marker instead of taken.
    """
    labels = _SLOT_LABELS.get(language, _SLOT_LABELS["en"])
    options = [{"value": "0", "label": labels["auto"]}]
    for slot in range(1, max_slots + 1):
        if slot == current_slot and current_slot != 0:
            label = labels["current"].format(slot=slot, name=current_name or "")
        elif slot in occupied:
            label = labels["taken"].format(slot=slot, name=occupied[slot])
        else:
            label = labels["free"].format(slot=slot)
        options.append({"value": str(slot), "label": label})
    return options


def merge_error_key(err: ValueError) -> tuple[str, dict[str, Any]]:
    """Map a merge ValueError code to a (texts key, placeholders) pair."""
    code = str(err)
    if code == "profile_id_taken":
        return "slot_taken", {}
    if code in ("merge_sources_required", "merge_profile_invalid", "max_members_reached"):
        return "merge_invalid", {}
    if code.startswith("Unknown member:"):
        return "unknown_member", {"member": code.split(":", 1)[1].strip()}
    return "merge_invalid", {}


def service_error(language: str, key: str, **placeholders: Any) -> str:
    """Return a localized service error message for the given stable key."""
    table = _SERVICE_ERRORS[key]
    template = table.get(language, table["en"])
    return template.format(**placeholders) if placeholders else template


def format_local_time(timestamp: int) -> str:
    """Format a Unix timestamp in the instance local timezone."""
    return (
        datetime.fromtimestamp(timestamp, tz=timezone.utc)
        .astimezone()
        .strftime("%Y-%m-%d %H:%M:%S")
    )


# Per-language sentence fragments for the weigh-in summary. ``{value}`` style
# fragments keep word order translatable; numeric formatting stays in code.
_SUMMARY_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "avg_7d": "7-day average {value:.2f} kg",
        "up_30d": "30-day change +{value:.2f} kg",
        "down_30d": "30-day change {value:.2f} kg",
        "flat_30d": "30-day change 0.00 kg",
        "trend": "recent trend {direction}",
        "dir_up": "rising",
        "dir_down": "falling",
        "dir_stable": "stable",
        "delta_up": ", up {value:.2f} kg vs last weigh-in",
        "delta_down": ", down {value:.2f} kg vs last weigh-in",
        "delta_flat": ", unchanged vs last weigh-in",
        "fat": ", body fat {value:.1f}%",
        "sentence": "{name} weighed {weight:.2f} kg at {time}{delta}{fat} ({trend})",
        "guest": "{name} weighed {weight:.2f} kg at {time}",
        "joiner": ", ",
    },
    "zh-Hans": {
        "avg_7d": "7天均值 {value:.2f} kg",
        "up_30d": "30天上升 {value:.2f} kg",
        "down_30d": "30天降低 {value:.2f} kg",
        "flat_30d": "30天持平",
        "trend": "近期趋势{direction}",
        "dir_up": "上升",
        "dir_down": "下降",
        "dir_stable": "平稳",
        "delta_up": "，较上次增加 {value:.2f} kg",
        "delta_down": "，较上次减少 {value:.2f} kg",
        "delta_flat": "，与上次持平",
        "fat": "，体脂 {value:.1f}%",
        "sentence": "{name} 于 {time} 称重 {weight:.2f} kg{delta}{fat}（{trend}）",
        "guest": "{name} 于 {time} 称重 {weight:.2f} kg",
        "joiner": "，",
    },
    "zh-Hant": {
        "avg_7d": "7 天平均 {value:.2f} kg",
        "up_30d": "30 天上升 {value:.2f} kg",
        "down_30d": "30 天降低 {value:.2f} kg",
        "flat_30d": "30 天持平",
        "trend": "近期趨勢{direction}",
        "dir_up": "上升",
        "dir_down": "下降",
        "dir_stable": "平穩",
        "delta_up": "，較上次增加 {value:.2f} kg",
        "delta_down": "，較上次減少 {value:.2f} kg",
        "delta_flat": "，與上次持平",
        "fat": "，體脂 {value:.1f}%",
        "sentence": "{name} 於 {time} 稱重 {weight:.2f} kg{delta}{fat}（{trend}）",
        "guest": "{name} 於 {time} 稱重 {weight:.2f} kg",
        "joiner": "，",
    },
    "fr": {
        "avg_7d": "Moyenne 7 jours {value:.2f} kg",
        "up_30d": "Variation 30 jours +{value:.2f} kg",
        "down_30d": "Variation 30 jours {value:.2f} kg",
        "flat_30d": "Variation 30 jours 0,00 kg",
        "trend": "tendance récente : {direction}",
        "dir_up": "en hausse",
        "dir_down": "en baisse",
        "dir_stable": "stable",
        "delta_up": ", +{value:.2f} kg par rapport à la pesée précédente",
        "delta_down": ", {value:.2f} kg par rapport à la pesée précédente",
        "delta_flat": ", inchangé par rapport à la pesée précédente",
        "fat": ", masse grasse {value:.1f} %",
        "sentence": "{name} : pesée de {weight:.2f} kg à {time}{delta}{fat} ({trend})",
        "guest": "{name} : pesée de {weight:.2f} kg à {time}",
        "joiner": ", ",
    },
    "ja": {
        "avg_7d": "7日平均 {value:.2f} kg",
        "up_30d": "30日で +{value:.2f} kg",
        "down_30d": "30日で {value:.2f} kg",
        "flat_30d": "30日で変化なし",
        "trend": "最近の傾向は{direction}",
        "dir_up": "上昇傾向",
        "dir_down": "下降傾向",
        "dir_stable": "安定",
        "delta_up": "、前回から {value:.2f} kg 増加",
        "delta_down": "、前回から {value:.2f} kg 減少",
        "delta_flat": "、前回から変化なし",
        "fat": "、体脂肪率 {value:.1f}%",
        "sentence": "{name} は {time} に {weight:.2f} kg を測定{delta}{fat}（{trend}）",
        "guest": "{name} は {time} に {weight:.2f} kg を測定",
        "joiner": "，",
    },
    "ko": {
        "avg_7d": "7일 평균 {value:.2f} kg",
        "up_30d": "30일 변화 +{value:.2f} kg",
        "down_30d": "30일 변화 {value:.2f} kg",
        "flat_30d": "30일 변화 없음",
        "trend": "최근 추세 {direction}",
        "dir_up": "상승",
        "dir_down": "하강",
        "dir_stable": "안정",
        "delta_up": ", 지난 측정보다 {value:.2f} kg 증가",
        "delta_down": ", 지난 측정보다 {value:.2f} kg 감소",
        "delta_flat": ", 지난 측정과 동일",
        "fat": ", 체지방률 {value:.1f}%",
        "sentence": "{name} 님이 {time}에 {weight:.2f} kg을 측정{delta}{fat} ({trend})",
        "guest": "{name} 님이 {time}에 {weight:.2f} kg을 측정",
        "joiner": ", ",
    },
    "es": {
        "avg_7d": "Media de 7 días {value:.2f} kg",
        "up_30d": "Cambio en 30 días +{value:.2f} kg",
        "down_30d": "Cambio en 30 días {value:.2f} kg",
        "flat_30d": "Cambio en 30 días 0,00 kg",
        "trend": "tendencia reciente: {direction}",
        "dir_up": "en aumento",
        "dir_down": "en descenso",
        "dir_stable": "estable",
        "delta_up": ", +{value:.2f} kg respecto a la pesada anterior",
        "delta_down": ", {value:.2f} kg respecto a la pesada anterior",
        "delta_flat": ", sin cambios respecto a la pesada anterior",
        "fat": ", grasa corporal {value:.1f}%",
        "sentence": "{name}: pesada de {weight:.2f} kg a las {time}{delta}{fat} ({trend})",
        "guest": "{name}: pesada de {weight:.2f} kg a las {time}",
        "joiner": ", ",
    },
}


def _summary_strings(language: str) -> dict[str, str]:
    return _SUMMARY_TEXTS.get(language, _SUMMARY_TEXTS["en"])


def build_trend_summary(trends: TrendMetrics, language: str = "en") -> str:
    """Build the localized one-line trend summary for a member."""
    s = _summary_strings(language)
    parts: list[str] = []
    if trends.weight_7d_avg is not None:
        parts.append(s["avg_7d"].format(value=trends.weight_7d_avg))
    if trends.weight_30d_change is not None:
        if trends.weight_30d_change > 0:
            parts.append(s["up_30d"].format(value=trends.weight_30d_change))
        elif trends.weight_30d_change < 0:
            parts.append(s["down_30d"].format(value=trends.weight_30d_change))
        else:
            parts.append(s["flat_30d"])
    direction_key = {
        "up": "dir_up",
        "down": "dir_down",
        "stable": "dir_stable",
    }.get(trends.trend_direction, "dir_stable")
    parts.append(s["trend"].format(direction=s[direction_key]))
    return s["joiner"].join(parts)


def build_member_summary(
    name: str,
    weight_kg: float,
    timestamp: int,
    body_fat: float | None,
    trends: TrendMetrics,
    language: str = "en",
) -> tuple[str, str, str]:
    """Return (weigh_in_time_str, trend_summary, full_summary_text)."""
    s = _summary_strings(language)
    time_str = format_local_time(timestamp)
    delta_txt = ""
    if trends.weight_change is not None:
        if trends.weight_change > 0:
            delta_txt = s["delta_up"].format(value=trends.weight_change)
        elif trends.weight_change < 0:
            delta_txt = s["delta_down"].format(value=abs(trends.weight_change))
        else:
            delta_txt = s["delta_flat"]
    fat_txt = s["fat"].format(value=body_fat) if body_fat is not None else ""
    trend_summary = build_trend_summary(trends, language)
    summary_text = s["sentence"].format(
        name=name,
        time=time_str,
        weight=weight_kg,
        delta=delta_txt,
        fat=fat_txt,
        trend=trend_summary,
    )
    return time_str, trend_summary, summary_text


def build_guest_summary(weight_kg: float, timestamp: int, language: str = "en") -> str:
    """Build the localized one-line summary for a guest weigh-in."""
    s = _summary_strings(language)
    return s["guest"].format(
        name=person_label(language, "guest"),
        time=format_local_time(timestamp),
        weight=weight_kg,
    )


def weigh_in_log_value(language: str, latest: Any) -> str:
    """Format the logcat sensor state from the latest log entry (or empty)."""
    if latest is None:
        return empty_log_label(language)
    fat_str = f" ({latest.body_fat}%)" if latest.body_fat is not None else ""
    return f"#{latest.log_id} {latest.weight}kg -> {latest.assigned_name}{fat_str}"
