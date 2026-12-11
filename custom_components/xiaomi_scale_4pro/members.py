"""Member profile construction from config data (decoupled from coordinator)."""

from __future__ import annotations

from typing import Any

from .const import (
    CONF_BIRTHDATE,
    CONF_HEIGHT,
    CONF_MEMBER_NAME,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    DEFAULT_HEIGHT,
    DEFAULT_PROFILE_ID,
    DEFAULT_SEX,
    SUBENTRY_TYPE_MEMBER,
)
from .identifier import (
    MemberProfile,
    parse_birthdate,
)


def _optional_float(item: dict[str, Any], key: str) -> float | None:
    """Return a positive float config value, treating 0/empty as unset."""
    value = item.get(key)
    if value in (None, "", 0):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def profile_from_item(
    member_id: str, item: dict[str, Any], fallback_name: str
) -> MemberProfile:
    """Build one MemberProfile from a stored member subentry dict."""
    return MemberProfile(
        member_id=member_id,
        name=str(item.get(CONF_MEMBER_NAME) or fallback_name),
        height=float(item.get(CONF_HEIGHT, DEFAULT_HEIGHT)),
        sex=str(item.get(CONF_SEX, DEFAULT_SEX)),
        profile_id=int(item.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
        reference_weight=_optional_float(item, CONF_REF_WEIGHT),
        reference_impedance=_optional_float(item, CONF_REF_IMPEDANCE),
        birthdate=parse_birthdate(item.get(CONF_BIRTHDATE)),
    )


def slot_owner(
    members: list[MemberProfile],
    profile_id: int,
    exclude_ids: frozenset[str] = frozenset(),
) -> MemberProfile | None:
    """Return the member holding a scale profile slot, ignoring exclusions.

    Slot 0 means automatic and is never owned.  ``exclude_ids`` supports the
    merge exemption (slots of members being merged away may be reused).
    """
    if not profile_id:
        return None
    for member in members:
        if member.member_id in exclude_ids:
            continue
        if member.profile_id == profile_id:
            return member
    return None


def build_members_from_entry(entry: Any) -> list[MemberProfile]:
    """Build MemberProfile list from ConfigSubentries (0 members = Guest mode)."""
    subentries = getattr(entry, "subentries", None)
    if not subentries:
        return []
    profiles: list[MemberProfile] = []
    for idx, subentry in enumerate(subentries.values()):
        if subentry.subentry_type != SUBENTRY_TYPE_MEMBER:
            continue
        profiles.append(
            profile_from_item(
                subentry.subentry_id,
                dict(subentry.data),
                subentry.title or f"Member {idx + 1}",
            )
        )
    return profiles
