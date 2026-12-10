"""Shared DeviceInfo construction for scale entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import (
    CONNECTION_BLUETOOTH,
    DeviceEntryType,
    DeviceInfo,
)

from .const import DOMAIN, MANUFACTURER, MODEL_ID
from .identifier import MemberProfile
from .texts import device_title


def main_device_info(mac: str, language: str = "en") -> DeviceInfo:
    """DeviceInfo for the main scale device."""
    suffix = mac[-5:].replace(":", "")
    return DeviceInfo(
        identifiers={(DOMAIN, mac)},
        connections={(CONNECTION_BLUETOOTH, mac)},
        manufacturer=MANUFACTURER,
        model=MODEL_ID,
        name=f"{device_title(language)} {suffix}",
    )


def member_device_info(
    mac: str, member: MemberProfile, language: str = "en"
) -> DeviceInfo:
    """DeviceInfo for a member's ConfigSubentry device."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{mac}_{member.member_id}")},
        via_device=(DOMAIN, mac),
        manufacturer=MANUFACTURER,
        model=f"{device_title(language)} ({member.name})",
        name=member.name,
        entry_type=DeviceEntryType.SERVICE,
    )
