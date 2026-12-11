"""Minimal Home Assistant / bleak stubs so integration modules import on plain Python.

The integration modules only need a handful of names at import time.  These stubs
let the real coordinator and config-flow code run without Home Assistant installed,
so behaviour (not just helpers) can be unit-tested.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
import sys
import types
import uuid


def _module(name: str, **attrs) -> types.ModuleType:
    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        sys.modules[name] = module
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


class _Store:
    """Stand-in for ``homeassistant.helpers.storage.Store``."""

    def __init__(self, hass, version, key, *args, **kwargs):
        self.hass = hass
        self.key = key

    async def async_load(self):
        return None

    async def async_save(self, data):
        return None


class _DeviceRegistry:
    def async_get_device(self, **kwargs):
        return None

    def async_update_device(self, *args, **kwargs):
        return None


class _FlowBase:
    """Accepts ``class X(ConfigFlow, domain=...)`` style subclassing."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()


class _OptionsFlowBase(_FlowBase):
    def __init__(self, *args, **kwargs):
        pass


class _RepairsFlowBase(_FlowBase):
    """Minimal repairs flow: records UI calls as plain dicts."""

    def __init__(self, *args, **kwargs):
        self.hass = None

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, title=None, data=None, **kwargs):
        return {"type": "create_entry", "title": title, "data": data, **kwargs}


class _UpdateEntityBase:
    """Placeholder for homeassistant.components.update.UpdateEntity."""

    _attr_installed_version = None
    _attr_latest_version = None
    _attr_unique_id = None

    @property
    def unique_id(self):
        return self._attr_unique_id

    @unique_id.setter
    def unique_id(self, value):
        self._attr_unique_id = value

    @property
    def installed_version(self):
        return self._attr_installed_version

    @installed_version.setter
    def installed_version(self, value):
        self._attr_installed_version = value

    @property
    def latest_version(self):
        return self._attr_latest_version

    @latest_version.setter
    def latest_version(self, value):
        self._attr_latest_version = value

    async def async_added_to_hass(self) -> None:
        return None

    def async_on_remove(self, func) -> None:
        return None

    def async_write_ha_state(self) -> None:
        return None


def _record_issue_create(hass, domain, issue_id, **kwargs) -> None:
    created = getattr(hass, "issues_created", None)
    if created is None:
        created = hass.issues_created = []
    created.append({"domain": domain, "issue_id": issue_id, **kwargs})


def _record_issue_delete(hass, domain, issue_id) -> None:
    deleted = getattr(hass, "issues_deleted", None)
    if deleted is None:
        deleted = hass.issues_deleted = []
    deleted.append({"domain": domain, "issue_id": issue_id})


class _CallableStub:
    """Stand-in for HA selectors: callable validators returning the value."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        for key, value in kwargs.items():
            setattr(self, key, value)

    def __call__(self, value, *args, **kwargs):
        return value


def _install_ha() -> None:
    def _callback(func):
        return func

    _module("homeassistant")
    _module("homeassistant.components")
    _module(
        "homeassistant.components.bluetooth",
        BluetoothCallbackMatcher=lambda **kw: kw,
        BluetoothChange=object,
        BluetoothScanningMode=SimpleNamespace(ACTIVE="active"),
        BluetoothServiceInfoBleak=object,
        async_ble_device_from_address=lambda *a, **k: None,
        async_discovered_service_info=lambda *a, **k: [],
        async_register_callback=lambda *a, **k: (lambda: None),
    )
    def _config_subentry(**kw):
        kw.setdefault("subentry_id", uuid.uuid4().hex[:8])
        return SimpleNamespace(**kw)

    _module(
        "homeassistant.config_entries",
        ConfigEntry=object,
        ConfigSubentry=_config_subentry,
        ConfigFlow=_FlowBase,
        ConfigSubentryFlow=_FlowBase,
        OptionsFlow=_OptionsFlowBase,
        OptionsFlowWithConfigEntry=_OptionsFlowBase,
        SubentryFlowResult=dict,
    )
    _module("homeassistant.core", HomeAssistant=object, callback=_callback)
    _module(
        "homeassistant.const",
        EVENT_HOMEASSISTANT_STARTED="homeassistant_started",
        EntityCategory=SimpleNamespace(DIAGNOSTIC="diagnostic", CONFIG="config"),
        Platform=SimpleNamespace(
            SENSOR="sensor",
            BINARY_SENSOR="binary_sensor",
            SELECT="select",
            SWITCH="switch",
            BUTTON="button",
            UPDATE="update",
        ),
    )
    _module("homeassistant.data_entry_flow", FlowResult=dict)
    _module("homeassistant.helpers")
    _module(
        "homeassistant.helpers.device_registry",
        async_get=lambda hass: _DeviceRegistry(),
        CONNECTION_BLUETOOTH="bluetooth",
        DeviceEntryType=SimpleNamespace(SERVICE="service"),
        DeviceInfo=lambda **kw: kw,
    )
    _module("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: None)
    _module(
        "homeassistant.helpers.selector",
        DateSelector=_CallableStub,
        DateSelectorConfig=lambda **kw: SimpleNamespace(**kw),
        NumberSelector=_CallableStub,
        NumberSelectorConfig=lambda **kw: SimpleNamespace(**kw),
        NumberSelectorMode=SimpleNamespace(BOX="box", SLIDER="slider"),
        SelectOptionDict=lambda **kw: SimpleNamespace(**kw),
        SelectSelector=_CallableStub,
        SelectSelectorConfig=lambda **kw: SimpleNamespace(**kw),
        SelectSelectorMode=SimpleNamespace(LIST="list", DROPDOWN="dropdown"),
        TextSelector=_CallableStub,
        TextSelectorConfig=lambda **kw: SimpleNamespace(**kw),
        TextSelectorType=SimpleNamespace(PASSWORD="password", TEXT="text"),
    )
    _module("homeassistant.helpers.storage", Store=_Store)
    _module(
        "homeassistant.helpers.entity_platform",
        AddConfigEntryEntitiesCallback=object,
    )
    _module(
        "homeassistant.helpers.issue_registry",
        IssueSeverity=SimpleNamespace(WARNING="warning", ERROR="error", CRITICAL="critical"),
        async_create_issue=_record_issue_create,
        async_delete_issue=_record_issue_delete,
    )
    _module("homeassistant.components.repairs", RepairsFlow=_RepairsFlowBase)
    _module(
        "homeassistant.components.update",
        UpdateEntity=_UpdateEntityBase,
        UpdateDeviceClass=SimpleNamespace(FIRMWARE="firmware"),
    )
    _module(
        "homeassistant.components.websocket_api",
        websocket_command=lambda *a, **kw: (lambda func: func),
        async_response=lambda func: func,
        async_register_command=lambda hass, handler: None,
        ActiveConnection=object,
    )


def install() -> None:
    """Install every stub module (idempotent)."""
    if "homeassistant" not in sys.modules:
        _install_ha()
    if "bleak_retry_connector" not in sys.modules:
        _module("bleak_retry_connector", establish_connection=lambda *a, **k: None)


class FakeBus:
    """Records fired Home Assistant events."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def async_fire(self, event_type: str, data: dict) -> None:
        self.events.append((event_type, data))

    @property
    def event_names(self) -> list[str]:
        return [name for name, _ in self.events]


class FakeConfigEntries:
    """Records reloads/subentry updates without touching real storage."""

    def __init__(self) -> None:
        self.scheduled_reloads: list[str] = []

    def async_schedule_reload(self, entry_id: str) -> None:
        self.scheduled_reloads.append(entry_id)

    def async_add_subentry(self, entry, subentry) -> None:
        entry.subentries[subentry.subentry_id] = subentry

    def async_remove_subentry(self, entry, subentry_id) -> bool:
        return entry.subentries.pop(subentry_id, None) is not None

    def async_update_subentry(self, entry, subentry, **kwargs) -> bool:
        for key, value in kwargs.items():
            if value is not None:
                setattr(subentry, key, value)
        return True

    def async_update_entry(self, entry, **kwargs) -> None:
        for key, value in kwargs.items():
            setattr(entry, key, value)


class FakeHass:
    """Just enough ``HomeAssistant`` for the coordinator and options flow."""

    def __init__(self) -> None:
        self.data: dict = {}
        self.bus = FakeBus()
        self.config_entries = FakeConfigEntries()
        self.config = SimpleNamespace(config_dir=".", language="en")
        self.tasks: list[asyncio.Task] = []
        self.issues_created: list[dict] = []
        self.issues_deleted: list[dict] = []

    def async_create_task(self, target, name=None):
        task = asyncio.get_running_loop().create_task(target)
        self.tasks.append(task)
        return task

    async def async_drain(self) -> None:
        """Let every pending task finish (or fail) before the loop closes."""
        while self.tasks:
            task = self.tasks.pop()
            if not task.done():
                task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
