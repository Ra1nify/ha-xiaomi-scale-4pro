"""Unit tests for backend-localized user-visible texts and JSON parity."""

import json
import pathlib
import re

from conftest import load_module

texts = load_module("texts")
history = load_module("history")

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)


def _flatten(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        flat_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(_flatten(value, flat_key))
        else:
            out[flat_key] = value
    return out


def test_normalize_language_variants():
    assert texts.normalize_language(None) == "en"
    assert texts.normalize_language("en-US") == "en"
    assert texts.normalize_language("zh-Hans") == "zh-Hans"
    assert texts.normalize_language("zh") == "zh-Hans"
    assert texts.normalize_language("zh-CN") == "zh-Hans"
    assert texts.normalize_language("zh-TW") == "zh-Hant"
    assert texts.normalize_language("zh-Hant") == "zh-Hant"
    assert texts.normalize_language("fr-FR") == "fr"
    assert texts.normalize_language("ja-JP") == "ja"
    assert texts.normalize_language("ko-KR") == "ko"
    assert texts.normalize_language("es-ES") == "es"
    assert texts.normalize_language("de") == "en"


def test_member_summary_localized():
    trends = history.TrendMetrics(
        weight_change=-0.5,
        weight_7d_avg=70.2,
        weight_30d_change=-1.25,
        trend_direction="down",
        total_records=3,
    )
    _, trend_en, full_en = texts.build_member_summary(
        "Alice", 70.5, 1796648668, 22.4, trends, "en"
    )
    assert "Alice weighed 70.50 kg" in full_en
    assert "down 0.50 kg vs last weigh-in" in full_en
    assert "body fat 22.4%" in full_en
    assert "7-day average 70.20 kg" in trend_en

    _, trend_zh, full_zh = texts.build_member_summary(
        "Alice", 70.5, 1796648668, 22.4, trends, "zh-Hans"
    )
    assert full_zh.startswith("Alice 于 ")
    assert "称重 70.50 kg" in full_zh
    assert "较上次减少 0.50 kg" in full_zh
    assert "7天均值 70.20 kg" in trend_zh

    guest_zh = texts.build_guest_summary(55.2, 1796648668, "zh-Hans")
    assert guest_zh.startswith("访客 于 ")
    assert texts.person_label("fr", "guest") == "Invité"
    assert texts.person_label("en", "small_object") == "Small Object"
    assert texts.device_title("zh-Hans") == "小米体脂秤 4 Pro"
    assert texts.sex_labels("fr")["female"] == "Femme"
    assert texts.region_labels("zh-Hans")["cn"] == "中国大陆 (cn)"


def test_translation_files_are_aligned():
    """All six JSON files must share identical keys and placeholders."""

    def placeholders(value: str) -> set[str]:
        return set(re.findall(r"\{(\w+)", value))

    en = _flatten(
        json.loads((PKG_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    )
    strings = _flatten(
        json.loads((PKG_DIR / "strings.json").read_text(encoding="utf-8"))
    )
    assert en == strings
    for lang in ("zh-Hans", "zh-Hant", "fr", "ja", "ko", "es"):
        data = _flatten(
            json.loads(
                (PKG_DIR / "translations" / f"{lang}.json").read_text(
                    encoding="utf-8"
                )
            )
        )
        assert set(data) == set(en), lang
        for key in en:
            assert placeholders(data[key]) == placeholders(en[key]), (lang, key)


def test_enum_and_service_translations_present():
    en = _flatten(
        json.loads((PKG_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    )
    for key in (
        "entity.sensor.battery_status.state.full",
        "entity.sensor.measure_status.state.locked",
        "entity.sensor.measure_status.state.passive_only",
        "entity.sensor.measure_status.state.released_for_mi_home",
        "entity.sensor.body_type.state.invisibly_obese",
        "entity.sensor.trend_direction.state.up",
        "entity.select.scale_unit.state.jin",
        "entity.select.work_mode.state.pet_hold",
        "config_subentries.member.step.user.data.birthdate",
        "services.assign_record.name",
        "services.delete_record.fields.log_id.name",
        "services.clear_history.fields.member.name",
        "services.get_history.fields.format.name",
        "services.cloud_sync.fields.direction.name",
    ):
        assert key in en, key
    assert not any(key.endswith(".data.age") for key in en)
