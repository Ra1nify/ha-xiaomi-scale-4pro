"""Config and options flow for Xiaomi Body Composition Scale 4 Pro."""

from __future__ import annotations

import asyncio
import re
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .cloud import (
    CloudAuthError,
    CloudCredentials,
    CloudMember,
    CloudSlotLimitError,
    XiaomiScaleCloudClient,
    build_sync_pairs,
    poll_qr_login,
    start_qr_login,
)
from .const import (
    CONF_AGE,
    CONF_BINDKEY,
    CONF_BLE_TOKEN,
    CONF_CLOUD_BINDINGS,
    CONF_CLOUD_DID,
    CONF_CLOUD_ENABLED,
    CONF_CLOUD_REGION,
    CONF_CLOUD_SERVICE_TOKEN,
    CONF_CLOUD_SSECURITY,
    CONF_CLOUD_USER_ID,
    CONF_ENABLE_GATT,
    CONF_HEIGHT,
    CONF_MAC,
    CONF_MEMBER_ID,
    CONF_MEMBER_NAME,
    CONF_MEMBERS,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    DEFAULT_AGE,
    DEFAULT_ENABLE_GATT,
    DEFAULT_HEIGHT,
    DEFAULT_PROFILE_ID,
    DEFAULT_SEX,
    DOMAIN,
    FE95_SERVICE_UUID,
    MAX_MEMBERS,
    MODEL_NAME,
    SEX_FEMALE,
    SEX_MALE,
    SUBENTRY_TYPE_MEMBER,
)
from .parser import is_scale_4pro_packet

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
BINDKEY_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
BLE_TOKEN_RE = re.compile(r"^[0-9A-Fa-f]{24}$")

MANUAL_MAC_OPTION = "__manual__"

# Xiaomi QR login: every lp long-poll may block for up to this long, and a single
# QR code stays usable for the whole polling budget (~3 minutes).
QR_POLL_ATTEMPTS = 6
QR_POLL_TIMEOUT = 30.0


def _normalize_mac(mac: str) -> str:
    return mac.strip().upper().replace("-", ":")


def _validate_bindkey(bindkey: str) -> str | None:
    cleaned = bindkey.strip().lower()
    return cleaned if BINDKEY_RE.match(cleaned) else None


def _validate_ble_token(token: str) -> str | None:
    cleaned = token.strip().lower()
    if not cleaned:
        return ""
    return cleaned if BLE_TOKEN_RE.match(cleaned) else None


def _is_discovered_scale_4pro(info: BluetoothServiceInfoBleak) -> bool:
    raw = info.service_data.get(FE95_SERVICE_UUID)
    if raw and is_scale_4pro_packet(raw):
        return True
    name = (info.name or "").lower()
    return "scale 4 pro" in name or "s401" in name


def _member_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    return {
        vol.Required(
            CONF_MEMBER_NAME,
            default=defaults.get(CONF_MEMBER_NAME, ""),
        ): str,
        vol.Required(
            CONF_HEIGHT, default=defaults.get(CONF_HEIGHT, DEFAULT_HEIGHT)
        ): vol.All(vol.Coerce(int), vol.Range(min=50, max=250)),
        vol.Required(CONF_AGE, default=defaults.get(CONF_AGE, DEFAULT_AGE)): vol.All(
            vol.Coerce(int), vol.Range(min=5, max=120)
        ),
        vol.Required(CONF_SEX, default=defaults.get(CONF_SEX, DEFAULT_SEX)): vol.In(
            [SEX_MALE, SEX_FEMALE]
        ),
        vol.Optional(
            CONF_PROFILE_ID,
            default=defaults.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID),
        ): vol.All(vol.Coerce(int), vol.Range(min=0, max=36)),
        vol.Optional(
            CONF_REF_WEIGHT, default=defaults.get(CONF_REF_WEIGHT) or 0
        ): vol.All(vol.Coerce(float), vol.Range(min=0, max=250)),
        vol.Optional(
            CONF_REF_IMPEDANCE, default=defaults.get(CONF_REF_IMPEDANCE) or 0
        ): vol.All(vol.Coerce(float), vol.Range(min=0, max=2000)),
    }


def _make_member_dict(
    user_input: dict[str, Any], member_id: str | None = None
) -> dict[str, Any]:
    ref_w = float(user_input.get(CONF_REF_WEIGHT, 0) or 0)
    ref_imp = float(user_input.get(CONF_REF_IMPEDANCE, 0) or 0)
    name = str(user_input.get(CONF_MEMBER_NAME, "")).strip() or "Member"
    return {
        CONF_MEMBER_ID: member_id or uuid.uuid4().hex[:8],
        CONF_MEMBER_NAME: name,
        CONF_HEIGHT: int(user_input[CONF_HEIGHT]),
        CONF_AGE: int(user_input[CONF_AGE]),
        CONF_SEX: str(user_input[CONF_SEX]),
        CONF_PROFILE_ID: int(user_input.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
        CONF_REF_WEIGHT: ref_w if ref_w > 0 else None,
        CONF_REF_IMPEDANCE: ref_imp if ref_imp > 0 else None,
    }


class Scale4ProConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle OOBE discovery and manual setup (defaults to pure Guest mode)."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_mac: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle Bluetooth auto-discovery."""
        if not _is_discovered_scale_4pro(discovery_info):
            return self.async_abort(reason="not_supported")

        mac = _normalize_mac(discovery_info.address)
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()

        self._discovered_mac = mac
        self.context["title_placeholders"] = {
            "name": f"{MODEL_NAME} {mac[-5:].replace(':', '')}"
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm discovered scale: only BLE credentials required (0 members by default)."""
        assert self._discovered_mac is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            bindkey = _validate_bindkey(user_input[CONF_BINDKEY])
            ble_token = _validate_ble_token(user_input.get(CONF_BLE_TOKEN, ""))
            if not bindkey:
                errors[CONF_BINDKEY] = "invalid_bindkey"
            elif ble_token is None:
                errors[CONF_BLE_TOKEN] = "invalid_ble_token"
            else:
                suffix = self._discovered_mac[-5:].replace(":", "")
                return self.async_create_entry(
                    title=f"{MODEL_NAME} {suffix}",
                    data={
                        CONF_MAC: self._discovered_mac,
                        CONF_BINDKEY: bindkey,
                        CONF_BLE_TOKEN: ble_token,
                        CONF_ENABLE_GATT: bool(
                            user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                        ),
                        CONF_MEMBERS: [],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_BINDKEY): str,
                vol.Optional(CONF_BLE_TOKEN, default=""): str,
                vol.Optional(CONF_ENABLE_GATT, default=DEFAULT_ENABLE_GATT): bool,
            }
        )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"mac": self._discovered_mac},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Scan nearby Scale 4 Pro devices first, with fallback to manual MAC entry."""
        configured = {
            _normalize_mac(e.unique_id)
            for e in self._async_current_entries()
            if e.unique_id
        }
        discovered: dict[str, str] = {}
        for info in async_discovered_service_info(self.hass, connectable=False):
            mac = _normalize_mac(info.address)
            if mac in configured or mac in discovered:
                continue
            if _is_discovered_scale_4pro(info):
                label = f"{info.name or MODEL_NAME} ({mac})"
                discovered[mac] = label

        if user_input is not None:
            selected = user_input.get(CONF_MAC, "")
            if selected == MANUAL_MAC_OPTION:
                return await self.async_step_manual()
            mac = _normalize_mac(selected)
            if not MAC_RE.match(mac):
                return await self.async_step_manual()
            await self.async_set_unique_id(mac)
            self._abort_if_unique_id_configured()
            self._discovered_mac = mac
            return await self.async_step_bluetooth_confirm()

        if discovered:
            choices = {**discovered, MANUAL_MAC_OPTION: "Manual MAC address..."}
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({vol.Required(CONF_MAC): vol.In(choices)}),
            )

        return await self.async_step_manual()

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manual MAC + BLE credentials setup (0 members by default)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            mac = _normalize_mac(user_input[CONF_MAC])
            bindkey = _validate_bindkey(user_input[CONF_BINDKEY])
            ble_token = _validate_ble_token(user_input.get(CONF_BLE_TOKEN, ""))

            if not MAC_RE.match(mac):
                errors[CONF_MAC] = "invalid_mac"
            elif not bindkey:
                errors[CONF_BINDKEY] = "invalid_bindkey"
            elif ble_token is None:
                errors[CONF_BLE_TOKEN] = "invalid_ble_token"
            else:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured()
                suffix = mac[-5:].replace(":", "")
                return self.async_create_entry(
                    title=f"{MODEL_NAME} {suffix}",
                    data={
                        CONF_MAC: mac,
                        CONF_BINDKEY: bindkey,
                        CONF_BLE_TOKEN: ble_token,
                        CONF_ENABLE_GATT: bool(
                            user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                        ),
                        CONF_MEMBERS: [],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_MAC): str,
                vol.Required(CONF_BINDKEY): str,
                vol.Optional(CONF_BLE_TOKEN, default=""): str,
                vol.Optional(CONF_ENABLE_GATT, default=DEFAULT_ENABLE_GATT): bool,
            }
        )
        return self.async_show_form(
            step_id="manual",
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow (HA 2026 no-arg constructor)."""
        return Scale4ProOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return supported config subentry types (household members)."""
        return {SUBENTRY_TYPE_MEMBER: MemberSubentryFlow}


class MemberSubentryFlow(ConfigSubentryFlow):
    """Config subentry flow for adding and reconfiguring household members."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a new household member subentry (hard cap: 16)."""
        entry = self._get_entry()
        existing = [
            s
            for s in entry.subentries.values()
            if s.subentry_type == SUBENTRY_TYPE_MEMBER
        ]
        if len(existing) >= MAX_MEMBERS:
            return self.async_abort(reason="max_members_reached")

        if user_input is not None:
            member_data = _make_member_dict(user_input)
            return self.async_create_entry(
                title=member_data[CONF_MEMBER_NAME],
                data=member_data,
            )

        next_idx = len(existing) + 1
        schema = vol.Schema(
            _member_schema(
                {
                    CONF_MEMBER_NAME: f"Member {next_idx}",
                    CONF_PROFILE_ID: next_idx,
                }
            )
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Reconfigure an existing household member subentry."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()

        if user_input is not None:
            updated = _make_member_dict(user_input, member_id=subentry.subentry_id)
            return self.async_update_reload_and_abort(
                entry,
                subentry,
                title=updated[CONF_MEMBER_NAME],
                data=updated,
            )

        defaults = dict(subentry.data)
        defaults.setdefault(CONF_MEMBER_NAME, subentry.title)
        schema = vol.Schema(_member_schema(defaults))
        return self.async_show_form(step_id="reconfigure", data_schema=schema)


class Scale4ProOptionsFlow(OptionsFlow):
    """Options flow: local BLE/GATT settings + optional Xiaomi Cloud QR auth."""

    def __init__(self) -> None:
        self._qr_lp_url: str | None = None
        self._qr_image_url: str | None = None
        self._qr_login_url: str | None = None
        self._qr_creds: CloudCredentials | None = None
        self._qr_poll_task: asyncio.Task[CloudCredentials | None] | None = None
        self._qr_expired_notice: bool = False
        self._cloud_region: str = "cn"

    async def _poll_qr_background(
        self, session: Any, lp_url: str
    ) -> CloudCredentials | None:
        """Keep the Xiaomi lp long-poll active from second 0 to avoid 70036 errors."""
        for _ in range(QR_POLL_ATTEMPTS):
            try:
                creds = await poll_qr_login(session, lp_url, timeout=QR_POLL_TIMEOUT)
            except CloudAuthError:
                return None
            if creds is not None:
                self._qr_creds = creds
                return creds
        return None

    async def _async_start_qr_session(self) -> None:
        """Generate a fresh QR code and start long-polling it in the background."""
        session = async_get_clientsession(self.hass)
        qr_info = await start_qr_login(session)
        self._qr_creds = None
        self._qr_expired_notice = False
        self._qr_image_url = str(qr_info.get("qr") or "")
        self._qr_login_url = str(qr_info.get("login_url") or "")
        self._qr_lp_url = str(qr_info.get("lp") or "")
        self._qr_poll_task = self.hass.async_create_task(
            self._poll_qr_background(session, self._qr_lp_url)
        )

    @callback
    def _async_show_qr_form(self, errors: dict[str, str]) -> FlowResult:
        """Render the QR code + login link (a progress step cannot show an image)."""
        return self.async_show_form(
            step_id="cloud_qr",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "qr_url": self._qr_image_url or "",
                "login_url": self._qr_login_url or "",
            },
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show options menu: local BLE settings or optional Xiaomi Cloud sync."""
        current = {**self.config_entry.data, **self.config_entry.options}
        menu_options = ["settings"]
        if current.get(CONF_CLOUD_ENABLED):
            menu_options.extend(
                [
                    "cloud_fetch",
                    "cloud_bind",
                    "cloud_sync_menu",
                    "cloud_auth",
                    "cloud_disable",
                ]
            )
        else:
            menu_options.append("cloud_auth")
        return self.async_show_menu(step_id="init", menu_options=menu_options)

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Update BLE Bindkey, BLE Token, and active GATT toggle."""
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            bindkey = _validate_bindkey(user_input[CONF_BINDKEY])
            ble_token = _validate_ble_token(user_input.get(CONF_BLE_TOKEN, ""))
            if not bindkey:
                errors[CONF_BINDKEY] = "invalid_bindkey"
            elif ble_token is None:
                errors[CONF_BLE_TOKEN] = "invalid_ble_token"
            else:
                new_opts = dict(self.config_entry.options)
                new_opts[CONF_BINDKEY] = bindkey
                new_opts[CONF_BLE_TOKEN] = ble_token
                new_opts[CONF_ENABLE_GATT] = bool(
                    user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                )
                return self.async_create_entry(title="", data=new_opts)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_BINDKEY, default=current.get(CONF_BINDKEY, "")
                ): str,
                vol.Optional(
                    CONF_BLE_TOKEN, default=current.get(CONF_BLE_TOKEN, "")
                ): str,
                vol.Optional(
                    CONF_ENABLE_GATT,
                    default=current.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT),
                ): bool,
            }
        )
        return self.async_show_form(
            step_id="settings", data_schema=schema, errors=errors
        )

    async def async_step_cloud_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1: choose Xiaomi Cloud region before generating QR login."""
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            self._cloud_region = user_input.get(CONF_CLOUD_REGION, "cn")
            try:
                await self._async_start_qr_session()
            except CloudAuthError:
                errors["base"] = "cloud_auth_failed"
            else:
                return await self.async_step_cloud_qr()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_CLOUD_REGION,
                    default=current.get(CONF_CLOUD_REGION, self._cloud_region),
                ): vol.In(["cn", "sg", "de", "us", "ru", "i2"]),
            }
        )
        return self.async_show_form(
            step_id="cloud_auth", data_schema=schema, errors=errors
        )

    async def async_step_cloud_qr(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2: display the QR code + login link and wait for the phone scan.

        A progress step renders only a spinner, so the QR has to be shown on a
        regular form.  Submitting the form (after scanning) switches to
        ``cloud_qr_wait``, which spins until the long-poll confirms the login.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._qr_creds is not None:
                return await self.async_step_cloud_finish()
            return await self.async_step_cloud_qr_wait()
        if self._qr_expired_notice:
            self._qr_expired_notice = False
            errors["base"] = "cloud_qr_expired"
        return self._async_show_qr_form(errors)

    async def async_step_cloud_qr_wait(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: spinner while the phone confirmation is in flight."""
        if self._qr_creds is not None:
            return self.async_show_progress_done(next_step_id="cloud_finish")

        task = self._qr_poll_task
        if task is not None and not task.done():
            return self.async_show_progress(
                step_id="cloud_qr_wait",
                progress_action="wait_qr",
                progress_task=task,
            )

        # The polling budget ran out without a confirmation: hand out a fresh QR
        # instead of aborting the flow.
        try:
            await self._async_start_qr_session()
        except CloudAuthError:
            return self.async_abort(reason="cloud_qr_timeout")
        self._qr_expired_notice = True
        return self.async_show_progress_done(next_step_id="cloud_qr")

    async def async_step_cloud_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: persist Xiaomi Cloud credentials after QR confirmation."""
        creds = self._qr_creds
        if creds is None:
            return self.async_abort(reason="cloud_qr_timeout")

        session = async_get_clientsession(self.hass)
        creds.region = self._cloud_region
        mac = str(self.config_entry.data.get(CONF_MAC, ""))
        did = ""
        try:
            client = XiaomiScaleCloudClient(session, creds)
            did = await client.find_scale_did(mac) or ""
        except CloudAuthError:
            did = ""

        new_opts = dict(self.config_entry.options)
        new_opts[CONF_CLOUD_ENABLED] = True
        new_opts[CONF_CLOUD_USER_ID] = creds.user_id
        new_opts[CONF_CLOUD_SERVICE_TOKEN] = creds.service_token
        new_opts[CONF_CLOUD_SSECURITY] = creds.ssecurity
        new_opts[CONF_CLOUD_DID] = did
        new_opts[CONF_CLOUD_REGION] = self._cloud_region
        return self.async_create_entry(title="", data=new_opts)

    async def async_step_cloud_fetch(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Fetch live Mi Home cloud user slots and display current quota."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        if user_input is not None:
            return await self.async_step_cloud_bind()

        errors: dict[str, str] = {}
        slots_text = "-"
        used = 0
        try:
            mi_users: list[CloudMember] = await coordinator.async_fetch_cloud_slots()
            used = len(mi_users)
            slots_text = (
                "\n".join(
                    f"- #{u.account_code}: {u.name} ({u.account_id}, {int(u.height)} cm)"
                    for u in mi_users
                )
                or "-"
            )
        except Exception:  # noqa: BLE001
            errors["base"] = "cloud_sync_failed"

        return self.async_show_form(
            step_id="cloud_fetch",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "used": str(used),
                "max_mi": str(6),
                "slots": slots_text,
            },
        )

    async def async_step_cloud_bind(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Bind each HAOS household member to a Mi Home cloud slot (1-to-1)."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        try:
            mi_users = await coordinator.async_fetch_cloud_slots()
        except Exception:  # noqa: BLE001
            mi_users = list(coordinator._cached_cloud_members)
            errors["base"] = "cloud_sync_failed"

        mi_choices: dict[str, str] = {"": "/"}
        for u in mi_users:
            mi_choices[u.account_id] = f"{u.name} (#{u.account_code})"

        current_bindings = coordinator.get_cloud_bindings()
        key_to_member = {
            f"{m.name} (ID {m.profile_id}, #{m.member_id[:4]})": m
            for m in coordinator.members
        }
        if user_input is not None:
            new_bindings: dict[str, str] = {}
            seen_mi: set[str] = set()
            conflict = False
            for field_key, m in key_to_member.items():
                chosen_mi = str(user_input.get(field_key, "") or "")
                if not chosen_mi:
                    continue
                if chosen_mi in seen_mi:
                    conflict = True
                    break
                seen_mi.add(chosen_mi)
                new_bindings[m.member_id] = chosen_mi
            if conflict:
                errors["base"] = "cloud_bind_conflict"
            else:
                new_opts = dict(self.config_entry.options)
                new_opts[CONF_CLOUD_BINDINGS] = new_bindings
                return self.async_create_entry(title="", data=new_opts)

        schema_dict: dict[Any, Any] = {}
        for field_key, m in key_to_member.items():
            cur = current_bindings.get(m.member_id, "")
            default_val = cur if cur in mi_choices else ""
            schema_dict[vol.Optional(field_key, default=default_val)] = vol.In(
                mi_choices
            )

        return self.async_show_form(
            step_id="cloud_bind",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
            description_placeholders={
                "ha_count": str(len(coordinator.members)),
                "mi_count": str(len(mi_users)),
            },
        )

    async def async_step_cloud_sync_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Choose sync direction: Mi Home -> HAOS or HAOS -> Mi Home."""
        return self.async_show_menu(
            step_id="cloud_sync_menu",
            menu_options=["cloud_sync_mi_to_ha", "cloud_sync_ha_to_mi"],
        )

    async def async_step_cloud_sync_mi_to_ha(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Sync selected paired rows from Mi Home Cloud -> HAOS."""
        return await self._async_step_cloud_sync_direction("mi_to_ha", user_input)

    async def async_step_cloud_sync_ha_to_mi(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Sync selected paired rows from HAOS -> Mi Home Cloud."""
        return await self._async_step_cloud_sync_direction("ha_to_mi", user_input)

    async def _async_step_cloud_sync_direction(
        self, direction: str, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Render paired sync table (HAOS | MiHome | Sync | Overwrite) and execute."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        try:
            mi_users = await coordinator.async_fetch_cloud_slots()
        except Exception:  # noqa: BLE001
            mi_users = list(coordinator._cached_cloud_members)
            errors["base"] = "cloud_sync_failed"

        pairs = build_sync_pairs(
            coordinator.members, mi_users, coordinator.get_cloud_bindings()
        )
        step_id = (
            "cloud_sync_mi_to_ha"
            if direction == "mi_to_ha"
            else "cloud_sync_ha_to_mi"
        )

        if user_input is not None and not errors:
            sync_keys = list(user_input.get("sync_pairs") or [])
            overwrite_keys = list(user_input.get("overwrite_pairs") or [])
            try:
                await coordinator.async_cloud_sync_pairs(
                    direction=direction,
                    selected_keys=sync_keys,
                    overwrite_keys=overwrite_keys,
                )
                return self.async_create_entry(
                    title="", data=dict(self.config_entry.options)
                )
            except CloudSlotLimitError:
                errors["base"] = "cloud_slot_limit"
            except CloudAuthError:
                errors["base"] = "cloud_slot_stale"
            except ValueError:
                errors["base"] = "cloud_no_selection"
            except Exception:  # noqa: BLE001
                errors["base"] = "cloud_sync_failed"

        # Filter rows relevant to this direction
        relevant = [
            p
            for p in pairs
            if (direction == "mi_to_ha" and p.mi_account_id is not None)
            or (direction == "ha_to_mi" and p.ha_member_id is not None)
        ]
        options = [
            SelectOptionDict(value=p.pair_key, label=p.label) for p in relevant
        ]
        default_sync = [
            p.pair_key
            for p in relevant
            if p.ha_member_id is not None and p.mi_account_id is not None
        ]
        selector = SelectSelector(
            SelectSelectorConfig(
                options=options,
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        schema = vol.Schema(
            {
                vol.Required("sync_pairs", default=default_sync): selector,
                vol.Optional("overwrite_pairs", default=[]): selector,
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "ha_used": str(len(coordinator.members)),
                "ha_max": str(MAX_MEMBERS),
                "mi_used": str(len(mi_users)),
                "mi_max": str(6),
            },
        )

    async def async_step_cloud_disable(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Disable Xiaomi Cloud sync and return to 100% local BLE."""
        new_opts = dict(self.config_entry.options)
        for key in (
            CONF_CLOUD_ENABLED,
            CONF_CLOUD_USER_ID,
            CONF_CLOUD_SERVICE_TOKEN,
            CONF_CLOUD_SSECURITY,
            CONF_CLOUD_DID,
        ):
            new_opts.pop(key, None)
        return self.async_create_entry(title="", data=new_opts)
