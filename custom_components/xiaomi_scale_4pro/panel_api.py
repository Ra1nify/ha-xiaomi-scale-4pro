"""Websocket API for the Xiaomi Scale data panel.

Read commands are available to any authenticated user.  Mutations require
a valid PIN (when PIN protection is enabled): normal operations need a PIN
unlock token, destructive operations additionally require an admin user.
"""

from __future__ import annotations

from typing import Any

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant

from .const import (
    CONF_BIRTHDATE,
    CONF_HEIGHT,
    CONF_MEMBER_NAME,
    CONF_PROFILE_ID,
    CONF_SEX,
    DOMAIN,
    PIN_TOKEN_TTL_SECONDS,
)
from .coordinator import Scale4ProCoordinator, pick_coordinator
from .security import mutation_error_key
from .texts import (
    device_title,
    language_of,
    merge_error_key,
    panel_title,
    service_error,
    trend_title,
)


def _error(
    connection: websocket_api.ActiveConnection, msg_id: Any, coordinator: Any, key: str, **kw: Any
) -> None:
    """Send a localized websocket error for the given texts key."""
    language = coordinator.language if coordinator is not None else "en"
    connection.send_error(msg_id, "invalid_params", service_error(language, key, **kw))


def _authorize(
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    coordinator: Scale4ProCoordinator,
    destructive: bool = False,
) -> str | None:
    """Return an error message when the caller may not mutate, else None."""
    pin = msg.get("pin")
    token = msg.get("pin_token")
    error_key = mutation_error_key(
        pin_enabled=coordinator.pin_enabled,
        has_pin=bool(token or pin),
        pin_valid=coordinator.validate_panel_token(token)
        or coordinator.check_pin(pin),
        is_admin=bool(connection.user.is_admin),
        destructive=destructive,
    )
    if error_key is None:
        return None
    return service_error(coordinator.language, error_key)


@websocket_api.websocket_command({"type": "xiaomi_scale_4pro/scales"})
@websocket_api.async_response
async def _ws_scales(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """List configured scales for the panel switcher."""
    language = language_of(hass)
    coordinators: dict[str, Scale4ProCoordinator] = hass.data.get(DOMAIN, {})
    scales = [
        {
            "mac": coord.mac,
            "title": f"{device_title(language)} {coord.mac[-5:].replace(':', '')}",
            "pin_enabled": coord.pin_enabled,
        }
        for coord in coordinators.values()
    ]
    connection.send_result(msg["id"], {"scales": scales})


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/pin_status",
        vol.Optional("mac"): str,
    }
)
@websocket_api.async_response
async def _ws_pin_status(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Report whether PIN protection is enabled for a scale."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    connection.send_result(
        msg["id"], {"pin_enabled": bool(coordinator and coordinator.pin_enabled)}
    )


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/unlock",
        vol.Optional("mac"): str,
        vol.Required("pin"): str,
    }
)
@websocket_api.async_response
async def _ws_unlock(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Verify a PIN and issue a short-lived panel unlock token."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if not coordinator.pin_enabled:
        connection.send_result(
            msg["id"], {"pin_enabled": False, "token": None, "expires_in": 0}
        )
        return
    token = coordinator.issue_panel_token(msg.get("pin"))
    if token is None:
        _error(connection, msg["id"], coordinator, "pin_incorrect")
        return
    connection.send_result(
        msg["id"],
        {
            "pin_enabled": True,
            "token": token,
            "expires_in": PIN_TOKEN_TTL_SECONDS,
        },
    )


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/logcat",
        vol.Optional("mac"): str,
        vol.Optional("member"): str,
        vol.Optional("ambiguous_only", default=False): bool,
        vol.Optional("start_time"): int,
        vol.Optional("end_time"): int,
        vol.Optional("offset", default=0): int,
        vol.Optional("limit", default=50): int,
    }
)
@websocket_api.async_response
async def _ws_logcat(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Return filtered logcat entries for the panel table."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    try:
        result = coordinator.query_logcat(
            member=msg.get("member"),
            ambiguous_only=bool(msg.get("ambiguous_only", False)),
            start_time=msg.get("start_time"),
            end_time=msg.get("end_time"),
            offset=msg.get("offset", 0),
            limit=msg.get("limit", 50),
        )
    except ValueError:
        _error(
            connection,
            msg["id"],
            coordinator,
            "unknown_member",
            member=msg.get("member") or "",
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/members",
        vol.Optional("mac"): str,
    }
)
@websocket_api.async_response
async def _ws_members(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Return members with record counts and slot occupancy for the panel."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    members = []
    for member in coordinator.members:
        state = coordinator.member_states.get(member.member_id)
        members.append(
            {
                "id": member.member_id,
                "name": member.name,
                "profile_id": member.profile_id,
                "height": member.height,
                "sex": member.sex,
                "birthdate": member.birthdate.isoformat() if member.birthdate else None,
                "records": state.trends.total_records if state else 0,
            }
        )
    slots = [
        {
            "slot": m.profile_id,
            "member_id": m.member_id,
            "name": m.name,
        }
        for m in coordinator.members
        if m.profile_id
    ]
    connection.send_result(msg["id"], {"members": members, "slots": slots})


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/assign",
        vol.Optional("mac"): str,
        vol.Required("target"): str,
        vol.Optional("log_id"): int,
        vol.Optional("log_ids"): [int],
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_assign(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Assign one or more logcat records to a member/guest/small_object."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    try:
        log_ids = msg.get("log_ids") or (
            [msg["log_id"]] if msg.get("log_id") is not None else []
        )
        results = await coordinator.async_assign_records(
            target=msg["target"], log_ids=[int(x) for x in log_ids]
        )
    except ValueError:
        _error(
            connection,
            msg["id"],
            coordinator,
            "unknown_member",
            member=msg.get("target") or "",
        )
        return
    connection.send_result(msg["id"], {"assigned": len(results), "results": results})


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/delete",
        vol.Optional("mac"): str,
        vol.Optional("log_ids"): [int],
        vol.Required("pin_token", default=""): str,
        vol.Optional("pin"): str,
    }
)
@websocket_api.async_response
async def _ws_delete(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Delete logcat records by id (destructive: admin + PIN)."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator, destructive=True)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    deleted = 0
    for log_id in msg.get("log_ids") or []:
        if await coordinator.async_delete_record(log_id=int(log_id)) is not None:
            deleted += 1
    connection.send_result(msg["id"], {"deleted": deleted})


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/clear",
        vol.Optional("mac"): str,
        vol.Required("member"): str,
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_clear(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Clear one member/guest history (destructive: admin + PIN)."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator, destructive=True)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    try:
        result = await coordinator.async_clear_history(member=msg["member"])
    except ValueError:
        _error(
            connection,
            msg["id"],
            coordinator,
            "unknown_member",
            member=msg.get("member") or "",
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/merge",
        vol.Optional("mac"): str,
        vol.Required("sources"): [str],
        vol.Required("name"): str,
        vol.Required("height"): vol.Coerce(float),
        vol.Required("sex"): vol.In(["male", "female"]),
        vol.Required("birthdate"): str,
        vol.Optional("profile_id", default=0): int,
        vol.Optional("delete_sources", default=True): bool,
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_merge(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Merge members into a new member (destructive: admin + PIN)."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator, destructive=True)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    new_profile = {
        CONF_MEMBER_NAME: msg["name"],
        CONF_HEIGHT: msg["height"],
        CONF_SEX: msg["sex"],
        CONF_BIRTHDATE: msg["birthdate"],
        CONF_PROFILE_ID: msg.get("profile_id", 0),
    }
    try:
        result = await coordinator.async_merge_members(
            source_ids=list(msg.get("sources") or []),
            new_profile=new_profile,
            delete_sources=bool(msg.get("delete_sources", True)),
        )
    except ValueError as err:
        error_key, placeholders = merge_error_key(err)
        _error(connection, msg["id"], coordinator, error_key, **placeholders)
        return
    connection.send_result(msg["id"], result)


def _member_error(
    connection: websocket_api.ActiveConnection,
    msg_id: Any,
    coordinator: Any,
    err: ValueError,
) -> None:
    """Map a member-CRUD ValueError code to a localized panel error."""
    code = str(err)
    if code == "profile_id_taken":
        _error(connection, msg_id, coordinator, "slot_taken")
    elif code == "max_members_reached":
        _error(connection, msg_id, coordinator, "max_members_reached")
    elif code.startswith("Unknown member:"):
        _error(
            connection,
            msg_id,
            coordinator,
            "unknown_member",
            member=code.split(":", 1)[1].strip(),
        )
    else:
        _error(connection, msg_id, coordinator, "member_invalid")


def _member_profile_from_msg(msg: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_MEMBER_NAME: msg["name"],
        CONF_HEIGHT: msg["height"],
        CONF_SEX: msg["sex"],
        CONF_BIRTHDATE: msg["birthdate"],
        CONF_PROFILE_ID: msg.get("profile_id", 0),
    }


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/member_create",
        vol.Optional("mac"): str,
        vol.Required("name"): str,
        vol.Required("height"): vol.Coerce(float),
        vol.Required("sex"): vol.In(["male", "female"]),
        vol.Required("birthdate"): str,
        vol.Optional("profile_id", default=0): int,
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_member_create(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Create a household member (normal mutation: PIN unlock required)."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    try:
        result = await coordinator.async_create_member(
            _member_profile_from_msg(msg)
        )
    except ValueError as err:
        _member_error(connection, msg["id"], coordinator, err)
        return
    coordinator._reload_member_profiles()
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/member_update",
        vol.Optional("mac"): str,
        vol.Required("member_id"): str,
        vol.Required("name"): str,
        vol.Required("height"): vol.Coerce(float),
        vol.Required("sex"): vol.In(["male", "female"]),
        vol.Required("birthdate"): str,
        vol.Optional("profile_id", default=0): int,
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_member_update(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Update a household member profile (normal mutation)."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    try:
        result = await coordinator.async_update_member(
            msg["member_id"], _member_profile_from_msg(msg)
        )
    except ValueError as err:
        _member_error(connection, msg["id"], coordinator, err)
        return
    coordinator._reload_member_profiles()
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/member_delete",
        vol.Optional("mac"): str,
        vol.Required("member_id"): str,
        vol.Optional("pin"): str,
        vol.Optional("pin_token"): str,
    }
)
@websocket_api.async_response
async def _ws_member_delete(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Delete a member profile (destructive: admin + PIN). Records stay."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    if (err := _authorize(connection, msg, coordinator, destructive=True)) is not None:
        connection.send_error(msg["id"], "unauthorized", err)
        return
    try:
        result = await coordinator.async_delete_member(msg["member_id"])
    except ValueError as err:
        _member_error(connection, msg["id"], coordinator, err)
        return
    coordinator._reload_member_profiles()
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        "type": "xiaomi_scale_4pro/export_history",
        vol.Optional("mac"): str,
        vol.Required("member"): str,
        vol.Optional("limit", default=200): int,
    }
)
@websocket_api.async_response
async def _ws_export_history(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Export one member's records as CSV text for the panel download."""
    coordinator = pick_coordinator(hass, msg.get("mac"))
    if coordinator is None:
        _error(connection, msg["id"], None, "no_devices")
        return
    try:
        result = coordinator.export_member_history(
            member=msg["member"], fmt="csv", limit=int(msg.get("limit", 200))
        )
    except ValueError:
        _error(
            connection,
            msg["id"],
            coordinator,
            "unknown_member",
            member=msg.get("member") or "",
        )
        return
    connection.send_result(msg["id"], result)


def async_register_panel_api(hass: HomeAssistant) -> None:
    """Register all panel websocket commands (idempotent overwrite)."""
    websocket_api.async_register_command(hass, _ws_scales)
    websocket_api.async_register_command(hass, _ws_pin_status)
    websocket_api.async_register_command(hass, _ws_unlock)
    websocket_api.async_register_command(hass, _ws_logcat)
    websocket_api.async_register_command(hass, _ws_members)
    websocket_api.async_register_command(hass, _ws_assign)
    websocket_api.async_register_command(hass, _ws_delete)
    websocket_api.async_register_command(hass, _ws_clear)
    websocket_api.async_register_command(hass, _ws_merge)
    websocket_api.async_register_command(hass, _ws_member_create)
    websocket_api.async_register_command(hass, _ws_member_update)
    websocket_api.async_register_command(hass, _ws_member_delete)
    websocket_api.async_register_command(hass, _ws_export_history)

_LOGGER = logging.getLogger(__name__)


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Register the sidebar data panel once per HA run (best effort)."""
    flag = f"{DOMAIN}_panel_registered"
    if hass.data.get(flag):
        return
    hass.data[flag] = True
    try:
        from homeassistant.components import panel_custom

        panel_js = Path(__file__).parent / "panel.js"
        trend_js = Path(__file__).parent / "trend.js"
        if hasattr(hass.http, "async_register_static_paths"):
            try:
                from homeassistant.components.http import StaticPathConfig
            except ImportError:
                from homeassistant.components.http.server import StaticPathConfig

            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        url_path="/xiaomi-scale-4pro-panel/panel.js",
                        path=str(panel_js),
                        cache_headers=False,
                    ),
                    StaticPathConfig(
                        url_path="/xiaomi-scale-4pro-trend/trend.js",
                        path=str(trend_js),
                        cache_headers=False,
                    ),
                ]
            )
        else:  # older Home Assistant versions
            hass.http.register_static_path(
                "/xiaomi-scale-4pro-panel/panel.js",
                str(panel_js),
                cache_headers=False,
            )
            hass.http.register_static_path(
                "/xiaomi-scale-4pro-trend/trend.js",
                str(trend_js),
                cache_headers=False,
            )
        await panel_custom.async_register_panel(
            hass,
            # No leading slash: the frontend prefixes its own "/" when
            # building the sidebar link, and "//host" would be treated
            # as a protocol-relative URL by the browser.
            frontend_url_path="xiaomi-scale-4pro-panel",
            webcomponent_name="xiaomi-scale-4pro-panel",
            sidebar_title=panel_title(language_of(hass)),
            sidebar_icon="mdi:scale-bathroom",
            module_url="/xiaomi-scale-4pro-panel/panel.js",
            config={"domain": DOMAIN},
            require_admin=False,
            # No config_panel_domain: that would replace the integration's
            # Configure entry with this panel in the integrations list.
        )
        try:
            await panel_custom.async_register_panel(
                hass,
                frontend_url_path="xiaomi-scale-4pro-trend",
                webcomponent_name="xiaomi-scale-4pro-trend",
                sidebar_title=trend_title(language_of(hass)),
                sidebar_icon="mdi:chart-line",
                module_url="/xiaomi-scale-4pro-trend/trend.js",
                config={"domain": DOMAIN},
                require_admin=False,
            )
        except Exception:  # noqa: BLE001 - trend panel is optional too
            _LOGGER.exception("Failed to register the Xiaomi Scale trend panel")
    except Exception:  # noqa: BLE001
        # The panel is an optional UI surface; never block the integration.
        hass.data.pop(flag, None)
        _LOGGER.exception("Failed to register the Xiaomi Scale data panel")


def schedule_panel_registration(hass: HomeAssistant, entry: Any) -> None:
    """Register the sidebar panel now or once HA has started.

    The HTTP server must be accepting routes before the panel static file
    and sidebar entry can be registered; defer until HA has started when
    called during bootstrap.
    """

    async def _register_on_started(event: Any) -> None:
        await _async_register_panel(hass)

    if hass.is_running:
        hass.async_create_task(_async_register_panel(hass))
    else:
        entry.async_on_unload(
            hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, _register_on_started
            )
        )
