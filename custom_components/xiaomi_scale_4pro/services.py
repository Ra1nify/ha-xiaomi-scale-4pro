"""Service registration for Xiaomi Scale 4 Pro (extracted from __init__)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .const import (
    CLOUD_SYNC_MERGE,
    CLOUD_SYNC_OVERWRITE,
    CONF_BIRTHDATE,
    CONF_HEIGHT,
    CONF_MEMBER_NAME,
    CONF_PROFILE_ID,
    CONF_SEX,
    DOMAIN,
)
from .coordinator import Scale4ProCoordinator, pick_coordinator
from .security import mutation_error_key
from .texts import language_of, merge_error_key, service_error


SERVICE_ASSIGN_RECORD = "assign_record"
SERVICE_ASSIGN_SCHEMA = vol.Schema(
    {
        vol.Required("target"): str,
        vol.Optional("log_id"): vol.Coerce(int),
        vol.Optional("log_ids"): [vol.Coerce(int)],
        vol.Optional("pin"): str,
        vol.Optional("mac"): str,
    }
)

SERVICE_GET_LOGCAT = "get_logcat"
SERVICE_GET_LOGCAT_SCHEMA = vol.Schema(
    {
        vol.Optional("member"): str,
        vol.Optional("ambiguous_only", default=False): bool,
        vol.Optional("start_time"): vol.Coerce(int),
        vol.Optional("end_time"): vol.Coerce(int),
        vol.Optional("offset", default=0): vol.Coerce(int),
        vol.Optional("limit", default=50): vol.Coerce(int),
        vol.Optional("mac"): str,
    }
)

SERVICE_GET_HISTORY = "get_history"
SERVICE_GET_HISTORY_SCHEMA = vol.Schema(
    {
        vol.Required("member"): str,
        vol.Optional("start_time"): vol.Coerce(int),
        vol.Optional("end_time"): vol.Coerce(int),
        vol.Optional("index"): vol.Coerce(int),
        vol.Optional("limit", default=20): vol.Coerce(int),
        vol.Optional("format", default="json"): vol.In(["json", "csv"]),
        vol.Optional("mac"): str,
    }
)

SERVICE_DELETE_RECORD = "delete_record"
SERVICE_DELETE_SCHEMA = vol.Schema(
    {
        vol.Optional("log_id"): vol.Coerce(int),
        vol.Optional("member"): str,
        vol.Optional("timestamp"): vol.Coerce(int),
        vol.Optional("pin"): str,
        vol.Optional("mac"): str,
    }
)

SERVICE_CLEAR_HISTORY = "clear_history"
SERVICE_CLEAR_SCHEMA = vol.Schema(
    {
        vol.Required("member"): str,
        vol.Optional("pin"): str,
        vol.Optional("mac"): str,
    }
)

SERVICE_MERGE_MEMBERS = "merge_members"
SERVICE_MERGE_SCHEMA = vol.Schema(
    {
        vol.Required("sources"): [str],
        vol.Required("name"): str,
        vol.Required("height"): vol.Coerce(float),
        vol.Required("sex"): vol.In(["male", "female"]),
        vol.Required("birthdate"): str,
        vol.Optional("profile_id", default=0): vol.Coerce(int),
        vol.Optional("delete_sources", default=True): bool,
        vol.Optional("pin"): str,
        vol.Optional("mac"): str,
    }
)

SERVICE_CLOUD_SYNC = "cloud_sync"
SERVICE_CLOUD_SYNC_SCHEMA = vol.Schema(
    {
        vol.Optional("direction", default="both"): vol.In(["mi_to_ha", "ha_to_mi", "both"]),
        vol.Optional("write_mode", default=CLOUD_SYNC_MERGE): vol.In(
            [CLOUD_SYNC_MERGE, CLOUD_SYNC_OVERWRITE]
        ),
        vol.Optional("member"): str,
        vol.Optional("pin"): str,
        vol.Optional("mac"): str,
    }
)


def _pick_coordinator(hass: HomeAssistant, mac: str | None) -> Scale4ProCoordinator:
    """Resolve a coordinator or raise a localized HomeAssistantError."""
    language = language_of(hass)
    if not hass.data.get(DOMAIN):
        raise HomeAssistantError(service_error(language, "no_devices"))
    coordinator = pick_coordinator(hass, mac)
    if coordinator is None:
        raise HomeAssistantError(
            service_error(language, "scale_not_found", mac=mac or "")
        )
    return coordinator


async def _enforce_service_mutation(
    hass: HomeAssistant,
    coordinator: Scale4ProCoordinator,
    call: ServiceCall,
    pin: str | None,
    destructive: bool = False,
) -> None:
    """Enforce the shared mutation rules for service calls.

    Destructive calls made by a logged-in user require an administrator;
    automation/system calls (no user context) rely on the PIN check, which
    applies to every mutation while PIN protection is enabled.
    """
    is_admin: bool | None = None
    context = getattr(call, "context", None)
    user_id = getattr(context, "user_id", None) if context is not None else None
    users = getattr(hass, "users", None)
    if user_id and users is not None:
        try:
            user = await users.async_get_user(user_id)
        except Exception:  # noqa: BLE001
            user = None
        if user is not None:
            is_admin = bool(getattr(user, "is_admin", False))
    error_key = mutation_error_key(
        pin_enabled=coordinator.pin_enabled,
        has_pin=bool(pin),
        pin_valid=coordinator.check_pin(pin),
        is_admin=is_admin,
        destructive=destructive,
    )
    if error_key is not None:
        raise HomeAssistantError(
            service_error(language_of(hass), error_key)
        )


def register_services(hass: HomeAssistant) -> None:
    if not hass.services.has_service(DOMAIN, SERVICE_ASSIGN_RECORD):

        async def _handle_assign_record(call: ServiceCall) -> None:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            log_id: int | None = call.data.get("log_id")
            await _enforce_service_mutation(
                hass, chosen, call, call.data.get("pin")
            )
            try:
                log_ids = call.data.get("log_ids") or []
                if log_ids:
                    await chosen.async_assign_records(
                        target=call.data["target"], log_ids=list(log_ids)
                    )
                    return
                result = await chosen.async_assign_record(
                    target=call.data["target"], log_id=log_id
                )
            except ValueError as err:
                raise HomeAssistantError(
                    service_error(
                        language, "unknown_member", member=call.data["target"]
                    )
                ) from err
            if result is None:
                raise HomeAssistantError(
                    service_error(
                        language,
                        "record_not_found",
                        log_id=log_id if log_id is not None else "latest",
                    )
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_ASSIGN_RECORD,
            _handle_assign_record,
            schema=SERVICE_ASSIGN_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_HISTORY):

        async def _handle_get_history(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            try:
                if call.data.get("format", "json") == "csv":
                    return chosen.export_member_history(
                        member=call.data["member"],
                        fmt="csv",
                        start_time=call.data.get("start_time"),
                        end_time=call.data.get("end_time"),
                        limit=call.data.get("limit", 20),
                    )
                return chosen.query_member_history(
                    member=call.data["member"],
                    start_time=call.data.get("start_time"),
                    end_time=call.data.get("end_time"),
                    index=call.data.get("index"),
                    limit=call.data.get("limit", 20),
                )
            except ValueError as err:
                raise HomeAssistantError(
                    service_error(
                        language, "unknown_member", member=call.data["member"]
                    )
                ) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_HISTORY,
            _handle_get_history,
            schema=SERVICE_GET_HISTORY_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_LOGCAT):

        async def _handle_get_logcat(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            try:
                return chosen.query_logcat(
                    member=call.data.get("member"),
                    ambiguous_only=bool(call.data.get("ambiguous_only", False)),
                    start_time=call.data.get("start_time"),
                    end_time=call.data.get("end_time"),
                    offset=call.data.get("offset", 0),
                    limit=call.data.get("limit", 50),
                )
            except ValueError as err:
                raise HomeAssistantError(
                    service_error(
                        language,
                        "unknown_member",
                        member=call.data.get("member") or "",
                    )
                ) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_LOGCAT,
            _handle_get_logcat,
            schema=SERVICE_GET_LOGCAT_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_DELETE_RECORD):

        async def _handle_delete_record(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            log_id = call.data.get("log_id")
            member = call.data.get("member")
            timestamp = call.data.get("timestamp")
            if log_id is None and not (member and timestamp is not None):
                raise HomeAssistantError(
                    service_error(language, "invalid_delete_params")
                )
            await _enforce_service_mutation(
                hass, chosen, call, call.data.get("pin"), destructive=True
            )
            try:
                result = await chosen.async_delete_record(
                    log_id=log_id, member=member, timestamp=timestamp
                )
            except ValueError as err:
                raise HomeAssistantError(
                    service_error(language, "unknown_member", member=member or "")
                ) from err
            if result is None:
                raise HomeAssistantError(
                    service_error(language, "record_not_found_generic")
                )
            return result

        hass.services.async_register(
            DOMAIN,
            SERVICE_DELETE_RECORD,
            _handle_delete_record,
            schema=SERVICE_DELETE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CLEAR_HISTORY):

        async def _handle_clear_history(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            await _enforce_service_mutation(
                hass, chosen, call, call.data.get("pin"), destructive=True
            )
            try:
                return await chosen.async_clear_history(member=call.data["member"])
            except ValueError as err:
                raise HomeAssistantError(
                    service_error(
                        language, "unknown_member", member=call.data["member"]
                    )
                ) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_CLEAR_HISTORY,
            _handle_clear_history,
            schema=SERVICE_CLEAR_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_MERGE_MEMBERS):

        async def _handle_merge_members(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            language = language_of(hass)
            await _enforce_service_mutation(
                hass, chosen, call, call.data.get("pin"), destructive=True
            )
            new_profile = {
                CONF_MEMBER_NAME: call.data["name"],
                CONF_HEIGHT: call.data["height"],
                CONF_SEX: call.data["sex"],
                CONF_BIRTHDATE: call.data["birthdate"],
                CONF_PROFILE_ID: call.data.get("profile_id", 0),
            }
            try:
                return await chosen.async_merge_members(
                    source_ids=list(call.data.get("sources") or []),
                    new_profile=new_profile,
                    delete_sources=bool(call.data.get("delete_sources", True)),
                )
            except ValueError as err:
                error_key, placeholders = merge_error_key(err)
                raise HomeAssistantError(
                    service_error(language, error_key, **placeholders)
                ) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_MERGE_MEMBERS,
            _handle_merge_members,
            schema=SERVICE_MERGE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CLOUD_SYNC):

        async def _handle_cloud_sync(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            await _enforce_service_mutation(
                hass, chosen, call, call.data.get("pin"), destructive=True
            )
            try:
                return await chosen.async_cloud_sync(
                    direction=call.data.get("direction", "both"),
                    write_mode=call.data.get("write_mode", CLOUD_SYNC_MERGE),
                    member_target=call.data.get("member"),
                )
            except Exception as err:
                raise HomeAssistantError(str(err)) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_CLOUD_SYNC,
            _handle_cloud_sync,
            schema=SERVICE_CLOUD_SYNC_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )
