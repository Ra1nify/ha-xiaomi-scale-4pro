"""Member profile construction from config data (decoupled from coordinator)."""

from __future__ import annotations

from typing import Any

from .const import (
    CONF_AGE,
    CONF_BIRTHDATE,
    CONF_HEIGHT,
    CONF_MEMBER_ID,
    CONF_MEMBER_NAME,
    CONF_MEMBERS,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    DEFAULT_AGE,
    DEFAULT_HEIGHT,
    DEFAULT_MEMBER_NAME,
    DEFAULT_PROFILE_ID,
    DEFAULT_SEX,
    SUBENTRY_TYPE_MEMBER,
)
from .identifier import (
    MemberProfile,
    age_from_birthdate,
    birthdate_from_age,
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
    """Build one MemberProfile from a stored member dict.

    New records carry ``birthdate``; legacy records with only ``age`` are
    normalized to a Jan 1 birthdate so age derivation stays stable.
    """
    birthdate = parse_birthdate(item.get(CONF_BIRTHDATE))
    age_value = item.get(CONF_AGE)
    try:
        legacy_age = int(age_value) if age_value not in (None, "") else None
    except (TypeError, ValueError):
        legacy_age = None
    if birthdate is None and legacy_age is not None:
        birthdate = birthdate_from_age(legacy_age)
    if birthdate is not None:
        age = age_from_birthdate(birthdate)
    elif legacy_age is not None:
        age = legacy_age
    else:
        age = DEFAULT_AGE
    return MemberProfile(
        member_id=member_id,
        name=str(item.get(CONF_MEMBER_NAME) or fallback_name),
        height=float(item.get(CONF_HEIGHT, DEFAULT_HEIGHT)),
        age=age,
        sex=str(item.get(CONF_SEX, DEFAULT_SEX)),
        profile_id=int(item.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
        reference_weight=_optional_float(item, CONF_REF_WEIGHT),
        reference_impedance=_optional_float(item, CONF_REF_IMPEDANCE),
        birthdate=birthdate,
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


def build_members_from_config(cfg: dict[str, Any]) -> list[MemberProfile]:
    """Build MemberProfile list from config entry data (0 members = pure Guest mode)."""
    if CONF_MEMBERS in cfg and isinstance(cfg[CONF_MEMBERS], list):
        return [
            profile_from_item(
                str(item.get(CONF_MEMBER_ID) or f"member_{idx + 1}"),
                item,
                f"Member {idx + 1}",
            )
            for idx, item in enumerate(cfg[CONF_MEMBERS])
            if isinstance(item, dict)
        ]

    # Legacy V1/V2 config migration only if old single-user height key exists
    if CONF_HEIGHT in cfg:
        return [profile_from_item("primary", cfg, DEFAULT_MEMBER_NAME)]
    return []


def build_members_from_entry(entry: Any) -> list[MemberProfile]:
    """Build MemberProfile list from ConfigSubentries (or legacy options fallback)."""
    subentries = getattr(entry, "subentries", None)
    if subentries:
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
        if profiles:
            return profiles
    return build_members_from_config({**entry.data, **entry.options})
