"""Config and options flow for Xiaomi Body Composition Scale 4 Pro."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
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
    DateSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .cloud import CloudCredentials, XiaomiScaleCloudClient
from .const import (
    CONF_BIRTHDATE,
    CONF_BINDKEY,
    CONF_BLE_TOKEN,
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
    CONF_PIN_ENABLED,
    CONF_PIN_HASH,
    CONF_PIN_SALT,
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
    MAX_SCALE_SLOTS,
    MODEL_NAME,
    SEX_FEMALE,
    SEX_MALE,
    SUBENTRY_TYPE_MEMBER,
)
from .config_flow_cloud import CloudOptionsMixin, CloudQrMixin, _mask_secret
from .identifier import parse_birthdate
from .parser import is_scale_4pro_packet
from .security import is_valid_pin_format, new_pin_record
from .texts import (
    credential_method_labels,
    device_title,
    language_of,
    manual_mac_label,
    sex_labels,
    slot_options,
)

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
BINDKEY_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
BLE_TOKEN_RE = re.compile(r"^[0-9A-Fa-f]{24}$")

MANUAL_MAC_OPTION = "__manual__"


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


CREDENTIAL_METHOD_MANUAL = "manual"
CREDENTIAL_METHOD_CLOUD = "cloud"


def _credential_method_selector(language: str) -> SelectSelector:
    """Selector for manual credential entry vs Xiaomi Cloud QR fetch."""
    labels = credential_method_labels(language)
    return SelectSelector(
        SelectSelectorConfig(
            mode=SelectSelectorMode.DROPDOWN,
            options=[
                SelectOptionDict(
                    value=CREDENTIAL_METHOD_MANUAL, label=labels[CREDENTIAL_METHOD_MANUAL]
                ),
                SelectOptionDict(
                    value=CREDENTIAL_METHOD_CLOUD, label=labels[CREDENTIAL_METHOD_CLOUD]
                ),
            ],
        )
    )


def _is_discovered_scale_4pro(info: BluetoothServiceInfoBleak) -> bool:
    raw = info.service_data.get(FE95_SERVICE_UUID)
    if raw and is_scale_4pro_packet(raw):
        return True
    name = (info.name or "").lower()
    return "scale 4 pro" in name or "s401" in name


def _number_box(min_value: float, max_value: float, step: float = 1.0):
    """Plain numeric text-box selector (never a slider)."""
    return NumberSelector(
        NumberSelectorConfig(
            min=min_value,
            max=max_value,
            step=step,
            mode=NumberSelectorMode.BOX,
        )
    )


def _default_birthdate(defaults: dict[str, Any]):
    """Birthdate default for the form, or a default-age Jan 1 when unset."""
    parsed = parse_birthdate(defaults.get(CONF_BIRTHDATE))
    if parsed is not None:
        return parsed
    return date(max(1900, date.today().year - DEFAULT_AGE), 1, 1)


def _occupied_slots(
    entry: Any, exclude_id: str | None = None
) -> dict[int, str]:
    """Map occupied scale profile slots to their member display names."""
    occupied: dict[int, str] = {}
    for subentry_id, subentry in getattr(entry, "subentries", {}).items():
        if subentry_id == exclude_id:
            continue
        if subentry.subentry_type != SUBENTRY_TYPE_MEMBER:
            continue
        try:
            slot = int(subentry.data.get(CONF_PROFILE_ID, 0) or 0)
        except (TypeError, ValueError):
            continue
        if slot:
            occupied[slot] = str(
                subentry.title or subentry.data.get(CONF_MEMBER_NAME) or ""
            )
    return occupied


def _member_schema(
    defaults: dict[str, Any],
    language: str = "en",
    occupied: dict[int, str] | None = None,
    current_slot: int = 0,
    current_name: str | None = None,
) -> dict[Any, Any]:
    labels = sex_labels(language)
    return {
        vol.Required(
            CONF_MEMBER_NAME,
            default=defaults.get(CONF_MEMBER_NAME, ""),
        ): str,
        vol.Required(
            CONF_HEIGHT, default=defaults.get(CONF_HEIGHT, DEFAULT_HEIGHT)
        ): _number_box(50, 300),
        vol.Required(
            CONF_BIRTHDATE, default=_default_birthdate(defaults)
        ): DateSelector(),
        vol.Required(CONF_SEX, default=defaults.get(CONF_SEX, DEFAULT_SEX)): SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=SEX_MALE, label=labels[SEX_MALE]),
                    SelectOptionDict(value=SEX_FEMALE, label=labels[SEX_FEMALE]),
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            CONF_PROFILE_ID,
            default=str(defaults.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
        ): SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=opt["value"], label=opt["label"])
                    for opt in slot_options(
                        language,
                        occupied or {},
                        current_slot=current_slot,
                        current_name=current_name,
                        max_slots=MAX_SCALE_SLOTS,
                    )
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            CONF_REF_WEIGHT, default=defaults.get(CONF_REF_WEIGHT) or 0
        ): _number_box(0, 250, step=0.1),
        vol.Optional(
            CONF_REF_IMPEDANCE, default=defaults.get(CONF_REF_IMPEDANCE) or 0
        ): _number_box(0, 2000),
    }


def _make_member_dict(
    user_input: dict[str, Any], member_id: str | None = None
) -> dict[str, Any]:
    ref_w = float(user_input.get(CONF_REF_WEIGHT, 0) or 0)
    ref_imp = float(user_input.get(CONF_REF_IMPEDANCE, 0) or 0)
    name = str(user_input.get(CONF_MEMBER_NAME, "")).strip() or "Member"
    birthdate = parse_birthdate(user_input.get(CONF_BIRTHDATE))
    if birthdate is not None and birthdate > date.today():
        # The HA date selector has no max-date config in this version;
        # clamp future selections to today instead of storing them.
        birthdate = date.today()
    if birthdate is None:
        # Forms always supply a birthdate; fall back to the default-age
        # birthday so programmatic callers without one still produce a
        # complete profile instead of storing an age.
        birthdate = date(max(1900, date.today().year - DEFAULT_AGE), 1, 1)
    return {
        CONF_MEMBER_ID: member_id or uuid.uuid4().hex[:8],
        CONF_MEMBER_NAME: name,
        CONF_HEIGHT: int(user_input[CONF_HEIGHT]),
        CONF_BIRTHDATE: birthdate.isoformat(),
        CONF_SEX: str(user_input[CONF_SEX]),
        CONF_PROFILE_ID: int(user_input.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
        CONF_REF_WEIGHT: ref_w if ref_w > 0 else None,
        CONF_REF_IMPEDANCE: ref_imp if ref_imp > 0 else None,
    }


class Scale4ProConfigFlow(CloudQrMixin, ConfigFlow, domain=DOMAIN):
    """Handle OOBE discovery and manual/cloud-QR setup (defaults to pure Guest mode)."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_mac: str | None = None
        self._setup_mac: str | None = None
        self._qr_lp_url: str | None = None
        self._qr_image_url: str | None = None
        self._qr_login_url: str | None = None
        self._qr_creds: CloudCredentials | None = None
        self._qr_poll_task: asyncio.Task[CloudCredentials | None] | None = None
        self._qr_expired_notice: bool = False
        self._cloud_region: str = "cn"
        self._fetched_setup_credentials: dict[str, Any] = {}
        self._setup_cloud_creds: CloudCredentials | None = None
        self._setup_cloud_members: list[Any] = []

    async def _async_enter_cloud_setup(self, mac: str) -> FlowResult:
        """Start the Xiaomi Cloud QR path for a chosen scale MAC."""
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()
        self._setup_mac = mac
        self._discovered_mac = mac
        return await self.async_step_cloud_auth()

    async def async_step_cloud_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Setup-flow finish: fetch BLE keys (and cloud slots) after QR login."""
        creds = self._qr_creds
        if creds is None:
            return self.async_abort(reason="cloud_qr_timeout")

        creds.region = self._cloud_region
        mac = self._setup_mac or self._discovered_mac or ""
        session = async_get_clientsession(self.hass)
        client = XiaomiScaleCloudClient(session, creds)

        fetched: dict[str, Any] = {}
        try:
            raw = await client.fetch_scale_credentials(mac)
        except Exception:  # noqa: BLE001 - fall back to manual entry on the next step
            raw = {}
        token = _validate_ble_token(str(raw.get("token") or ""))
        if token:
            fetched["token"] = token
        beaconkey = _validate_bindkey(str(raw.get("beaconkey") or ""))
        if beaconkey:
            fetched["beaconkey"] = beaconkey
        if raw.get("did"):
            fetched["did"] = str(raw["did"])
            creds.did = fetched["did"]

        members: list[Any] = []
        try:
            members = await client.get_user_list()
        except Exception:  # noqa: BLE001 - slot import is best-effort
            members = []

        self._fetched_setup_credentials = fetched
        self._setup_cloud_creds = creds
        self._setup_cloud_members = list(members or [])
        return self.async_show_progress_done(next_step_id="setup_credentials")

    async def async_step_setup_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm cloud-fetched (or manually corrected) BLE credentials."""
        errors: dict[str, str] = {}
        fetched = self._fetched_setup_credentials

        if user_input is not None:
            bindkey = _validate_bindkey(str(user_input.get(CONF_BINDKEY, "")))
            ble_token = _validate_ble_token(str(user_input.get(CONF_BLE_TOKEN, "")))
            if not bindkey:
                errors[CONF_BINDKEY] = "invalid_bindkey"
            elif ble_token is None:
                errors[CONF_BLE_TOKEN] = "invalid_ble_token"
            else:
                mac = self._setup_mac or self._discovered_mac or ""
                import_subentries: list[dict[str, Any]] = []
                if user_input.get("import_cloud_members"):
                    used_slots: set[int] = set()
                    for cm in self._setup_cloud_members:
                        slot = int(getattr(cm, "account_code", 0) or 0)
                        if slot in used_slots or not (1 <= slot <= MAX_SCALE_SLOTS):
                            slot = 0
                        used_slots.add(slot)
                        birth_ms = int(getattr(cm, "birth_ms", 0) or 0)
                        member_input: dict[str, Any] = {
                            CONF_MEMBER_NAME: str(getattr(cm, "name", "") or "Member"),
                            CONF_HEIGHT: float(getattr(cm, "height", 0) or DEFAULT_HEIGHT),
                            CONF_SEX: str(
                                getattr(cm, "sex", DEFAULT_SEX) or DEFAULT_SEX
                            ),
                            CONF_PROFILE_ID: slot,
                        }
                        if birth_ms:
                            member_input[CONF_BIRTHDATE] = datetime.fromtimestamp(
                                birth_ms / 1000, tz=timezone.utc
                            ).date().isoformat()
                        else:
                            cloud_age = int(
                                getattr(cm, "age", 0) or DEFAULT_AGE
                            )
                            member_input[CONF_BIRTHDATE] = date(
                                max(1900, date.today().year - cloud_age), 1, 1
                            ).isoformat()
                        member_dict = _make_member_dict(member_input)
                        import_subentries.append(
                            {
                                "data": member_dict,
                                "subentry_type": SUBENTRY_TYPE_MEMBER,
                                "title": member_dict[CONF_MEMBER_NAME],
                                "unique_id": None,
                            }
                        )
                data: dict[str, Any] = {
                    CONF_MAC: mac,
                    CONF_BINDKEY: bindkey,
                    CONF_BLE_TOKEN: ble_token,
                    CONF_ENABLE_GATT: bool(
                        user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                    ),
                }
                creds = self._setup_cloud_creds
                if creds is not None:
                    data.update(
                        {
                            CONF_CLOUD_ENABLED: True,
                            CONF_CLOUD_USER_ID: creds.user_id,
                            CONF_CLOUD_SERVICE_TOKEN: creds.service_token,
                            CONF_CLOUD_SSECURITY: creds.ssecurity,
                            CONF_CLOUD_DID: creds.did,
                            CONF_CLOUD_REGION: creds.region,
                        }
                    )
                # Imported members become real subentries at creation; their
                # cloud bindings can be set afterwards under Configure ->
                # Bind Cloud Users (subentry ids are minted by HA here).
                suffix = mac[-5:].replace(":", "")
                return self.async_create_entry(
                    title=f"{device_title(language_of(self.hass))} {suffix}",
                    data=data,
                    subentries=import_subentries or None,
                )

        schema: dict[Any, Any] = {
            vol.Required(
                CONF_BINDKEY, default=str(fetched.get("beaconkey") or "")
            ): str,
            vol.Optional(
                CONF_BLE_TOKEN, default=str(fetched.get("token") or "")
            ): str,
            vol.Optional(
                CONF_ENABLE_GATT, default=DEFAULT_ENABLE_GATT
            ): bool,
        }
        if self._setup_cloud_members:
            schema[vol.Optional("import_cloud_members", default=True)] = bool
        member_names = ", ".join(
            str(getattr(cm, "name", "") or "") for cm in self._setup_cloud_members
        )
        return self.async_show_form(
            step_id="setup_credentials",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "token_hint": _mask_secret(fetched.get("token")),
                "beaconkey_hint": _mask_secret(fetched.get("beaconkey")),
                "cloud_members": member_names or "-",
            },
        )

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
            "name": f"{device_title(language_of(self.hass))} {mac[-5:].replace(':', '')}"
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm discovered scale: only BLE credentials required (0 members by default)."""
        assert self._discovered_mac is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input.get("credential_method") == CREDENTIAL_METHOD_CLOUD:
                return await self._async_enter_cloud_setup(self._discovered_mac)
            bindkey = _validate_bindkey(str(user_input.get(CONF_BINDKEY, "")))
            ble_token = _validate_ble_token(user_input.get(CONF_BLE_TOKEN, ""))
            if not bindkey:
                errors[CONF_BINDKEY] = "invalid_bindkey"
            elif ble_token is None:
                errors[CONF_BLE_TOKEN] = "invalid_ble_token"
            else:
                suffix = self._discovered_mac[-5:].replace(":", "")
                return self.async_create_entry(
                    title=f"{device_title(language_of(self.hass))} {suffix}",
                    data={
                        CONF_MAC: self._discovered_mac,
                        CONF_BINDKEY: bindkey,
                        CONF_BLE_TOKEN: ble_token,
                        CONF_ENABLE_GATT: bool(
                            user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Optional(
                    "credential_method", default=CREDENTIAL_METHOD_MANUAL
                ): _credential_method_selector(language_of(self.hass)),
                vol.Optional(CONF_BINDKEY, default=""): str,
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
            if user_input.get("credential_method") == CREDENTIAL_METHOD_CLOUD:
                return await self._async_enter_cloud_setup(mac)
            await self.async_set_unique_id(mac)
            self._abort_if_unique_id_configured()
            self._discovered_mac = mac
            return await self.async_step_bluetooth_confirm()

        if discovered:
            choices = {
                **discovered,
                MANUAL_MAC_OPTION: manual_mac_label(language_of(self.hass)),
            }
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_MAC): vol.In(choices),
                        vol.Optional(
                            "credential_method", default=CREDENTIAL_METHOD_MANUAL
                        ): _credential_method_selector(language_of(self.hass)),
                    }
                ),
            )

        return await self.async_step_manual()

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manual MAC + BLE credentials setup (0 members by default)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            mac = _normalize_mac(user_input[CONF_MAC])
            if MAC_RE.match(mac) and user_input.get("credential_method") == CREDENTIAL_METHOD_CLOUD:
                return await self._async_enter_cloud_setup(mac)
            bindkey = _validate_bindkey(str(user_input.get(CONF_BINDKEY, "")))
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
                    title=f"{device_title(language_of(self.hass))} {suffix}",
                    data={
                        CONF_MAC: mac,
                        CONF_BINDKEY: bindkey,
                        CONF_BLE_TOKEN: ble_token,
                        CONF_ENABLE_GATT: bool(
                            user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_MAC): str,
                vol.Optional(
                    "credential_method", default=CREDENTIAL_METHOD_MANUAL
                ): _credential_method_selector(language_of(self.hass)),
                vol.Optional(CONF_BINDKEY, default=""): str,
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

        occupied = _occupied_slots(entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                chosen_slot = int(user_input.get(CONF_PROFILE_ID, 0) or 0)
            except (TypeError, ValueError):
                chosen_slot = 0
            if chosen_slot and chosen_slot in occupied:
                errors[CONF_PROFILE_ID] = "profile_id_taken"
            else:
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
                },
                language=language_of(self.hass),
                occupied=occupied,
            )
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Reconfigure an existing household member subentry."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()

        occupied = _occupied_slots(entry, exclude_id=subentry.subentry_id)
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                chosen_slot = int(user_input.get(CONF_PROFILE_ID, 0) or 0)
            except (TypeError, ValueError):
                chosen_slot = 0
            if chosen_slot and chosen_slot in occupied:
                errors[CONF_PROFILE_ID] = "profile_id_taken"
            else:
                updated = _make_member_dict(
                    user_input, member_id=subentry.subentry_id
                )
                return self.async_update_reload_and_abort(
                    entry,
                    subentry,
                    title=updated[CONF_MEMBER_NAME],
                    data=updated,
                )

        defaults = dict(subentry.data)
        defaults.setdefault(CONF_MEMBER_NAME, subentry.title)
        try:
            current_slot = int(defaults.get(CONF_PROFILE_ID, 0) or 0)
        except (TypeError, ValueError):
            current_slot = 0
        schema = vol.Schema(
            _member_schema(
                defaults,
                language=language_of(self.hass),
                occupied=occupied,
                current_slot=current_slot,
                current_name=str(defaults.get(CONF_MEMBER_NAME) or subentry.title),
            )
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )


class Scale4ProOptionsFlow(CloudOptionsMixin, OptionsFlow):
    """Options flow: local BLE/GATT settings + optional Xiaomi Cloud QR auth."""

    def __init__(self) -> None:
        self._qr_lp_url: str | None = None
        self._qr_image_url: str | None = None
        self._qr_login_url: str | None = None
        self._qr_creds: CloudCredentials | None = None
        self._qr_poll_task: asyncio.Task[CloudCredentials | None] | None = None
        self._qr_expired_notice: bool = False
        self._cloud_region: str = "cn"

    def _async_save_options(
        self,
        updates: dict[str, Any] | None = None,
        removals: tuple[str, ...] = (),
    ) -> FlowResult:
        """Merge removals/updates into current options and finish the flow."""
        new_opts = dict(self.config_entry.options)
        for key in removals:
            new_opts.pop(key, None)
        if updates:
            new_opts.update(updates)
        return self.async_create_entry(title="", data=new_opts)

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
                return self._async_save_options(
                    {
                        CONF_BINDKEY: bindkey,
                        CONF_BLE_TOKEN: ble_token,
                        CONF_ENABLE_GATT: bool(
                            user_input.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT)
                        ),
                    }
                )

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

    async def async_step_pin_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Enable/disable PIN gating and set or clear the PIN digest.

        Disabling clears the stored digest; enabling without typing a new
        PIN keeps the existing digest when one is already stored.
        """
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            enabled = bool(user_input.get(CONF_PIN_ENABLED, False))
            pin_text = str(user_input.get("pin", "") or "").strip()
            updates: dict[str, Any] = {}
            if enabled and pin_text:
                if not is_valid_pin_format(pin_text):
                    errors["pin"] = "pin_invalid"
                else:
                    record = new_pin_record(pin_text)
                    updates[CONF_PIN_SALT] = record["pin_salt"]
                    updates[CONF_PIN_HASH] = record["pin_hash"]
            if enabled and not pin_text and not errors:
                if not current.get(CONF_PIN_HASH):
                    errors["pin"] = "pin_required"
            if not errors:
                updates[CONF_PIN_ENABLED] = enabled
                if not enabled:
                    updates[CONF_PIN_SALT] = ""
                    updates[CONF_PIN_HASH] = ""
                return self._async_save_options(updates)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PIN_ENABLED,
                    default=bool(current.get(CONF_PIN_ENABLED, False)),
                ): bool,
                vol.Optional("pin", default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="pin_settings", data_schema=schema, errors=errors
        )
